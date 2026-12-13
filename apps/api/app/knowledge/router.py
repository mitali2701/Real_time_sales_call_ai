"""FastAPI router for knowledge document uploads, versioning, reindexing, and deletion."""

from __future__ import annotations

import uuid
from datetime import datetime
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.jobs import JobOut, JobQueueRepository, get_job_repository, job_to_out
from app.core.permissions import require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError
from app.knowledge.repository import (
    DocumentVersionRecord,
    KnowledgeDocumentRecord,
    KnowledgeRepository,
    SqlKnowledgeRepository,
)
from app.knowledge.retrieval import (
    EmbeddingError,
    HybridRetrievalService,
    IngestionEmbeddingPostProcessor,
    KnowledgeSearchHitOut,
    KnowledgeSearchIn,
    KnowledgeSearchOut,
    RetrievalRepository,
    build_embedding_adapter,
    get_retrieval_repository,
)
from app.knowledge.service import KnowledgeIngestionService
from app.knowledge.storage import (
    FileStorageBackend,
    LocalFileStorageBackend,
    resolve_local_storage_root,
)
from app.orgs.setup import SetupRepository, get_setup_repository

knowledge_router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class _StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeVersionOut(_StrictSchema):
    """Single immutable version metadata."""

    id: uuid.UUID
    version_number: int
    status: str
    is_active: bool
    failure_reason: str | None
    warning_flags: list[str]
    page_count: int | None
    chunk_count: int
    created_at: datetime
    activated_at: datetime | None


class KnowledgeDocumentOut(_StrictSchema):
    """Tenant knowledge document summary."""

    id: uuid.UUID
    org_id: uuid.UUID
    title: str
    kind: str
    language: str
    branch_id: uuid.UUID | None
    active_version_id: uuid.UUID | None
    status: str
    failure_reason: str | None
    warning_flags: list[str]
    created_at: datetime
    updated_at: datetime


class KnowledgeDocumentDetailOut(_StrictSchema):
    """Knowledge document with version history."""

    document: KnowledgeDocumentOut
    versions: list[KnowledgeVersionOut]


class KnowledgeUploadOut(_StrictSchema):
    """Response returned upon document upload + ingestion job enqueue."""

    document: KnowledgeDocumentOut
    version: KnowledgeVersionOut
    job: JobOut
    warnings: list[str]


def _doc_to_out(rec: KnowledgeDocumentRecord) -> KnowledgeDocumentOut:
    return KnowledgeDocumentOut(
        id=rec.id,
        org_id=rec.org_id,
        title=rec.title,
        kind=rec.kind,
        language=rec.language,
        branch_id=rec.branch_id,
        active_version_id=rec.active_version_id,
        status=rec.status,
        failure_reason=rec.failure_reason,
        warning_flags=list(rec.warning_flags),
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _ver_to_out(rec: DocumentVersionRecord) -> KnowledgeVersionOut:
    return KnowledgeVersionOut(
        id=rec.id,
        version_number=rec.version_number,
        status=rec.status,
        is_active=rec.is_active,
        failure_reason=rec.failure_reason,
        warning_flags=list(rec.warning_flags),
        page_count=rec.page_count,
        chunk_count=rec.chunk_count,
        created_at=rec.created_at,
        activated_at=rec.activated_at,
    )


def get_knowledge_repository(
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeRepository:
    """Provide SQL-backed KnowledgeRepository scoped to current session."""
    return SqlKnowledgeRepository(session)


@lru_cache(maxsize=4)
def _cached_local_storage(storage_url: str) -> LocalFileStorageBackend:
    return LocalFileStorageBackend(resolve_local_storage_root(storage_url))


def get_file_storage_backend(
    settings: Settings = Depends(get_app_settings),
) -> FileStorageBackend:
    """Provide private FileStorageBackend rooted at configured STORAGE_URL."""
    return _cached_local_storage(settings.storage_url)


def get_knowledge_service(
    settings: Settings = Depends(get_app_settings),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    retrieval_repo: RetrievalRepository = Depends(get_retrieval_repository),
) -> KnowledgeIngestionService:
    """Construct KnowledgeIngestionService wired with CNV-020 embedding post-processor."""
    adapter = build_embedding_adapter(settings)
    post_processor = IngestionEmbeddingPostProcessor(adapter=adapter, retrieval_repo=retrieval_repo)
    return KnowledgeIngestionService(
        settings=settings,
        storage=storage,
        post_processor=post_processor,
    )


@knowledge_router.get(
    "/documents",
    response_model=list[KnowledgeDocumentOut],
    responses={401: {"description": "Authentication required"}},
)
async def list_knowledge_documents(
    auth: AuthenticatedSession = Depends(require_permission("kb:read")),
    repo: KnowledgeRepository = Depends(get_knowledge_repository),
) -> list[KnowledgeDocumentOut]:
    """List knowledge documents owned by active organization."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    docs = await repo.list_documents(auth.active_org_id)
    return [_doc_to_out(d) for d in docs]


@knowledge_router.post(
    "/documents",
    response_model=KnowledgeUploadOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "Empty or invalid filename"},
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        413: {"description": "File exceeds size cap"},
        415: {"description": "Unsupported or invalid file signature"},
        422: {"description": "Validation failed"},
        429: {"description": "Upload rate limit exceeded"},
    },
)
async def upload_knowledge_document(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "faq",
    language: Annotated[str, Form()] = "en",
    document_id: Annotated[uuid.UUID | None, Form()] = None,
    branch_id: Annotated[uuid.UUID | None, Form()] = None,
    auth: AuthenticatedSession = Depends(require_permission("kb:write")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("upload", scope="org_or_ip")),
    repo: KnowledgeRepository = Depends(get_knowledge_repository),
    setup_repo: SetupRepository = Depends(get_setup_repository),
    jobs: JobQueueRepository = Depends(get_job_repository),
    service: KnowledgeIngestionService = Depends(get_knowledge_service),
    settings: Settings = Depends(get_app_settings),
) -> KnowledgeUploadOut:
    """Validate and store a knowledge document upload cleanly and queue indexing."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if branch_id is not None and auth.active_org_id is not None:
        branches = await setup_repo.list_branches(auth.active_org_id)
        if not any(b.id == branch_id for b in branches):
            raise ProblemError(
                status=422,
                title="Invalid branch",
                detail="Referenced branch does not exist in active organization.",
                problem_type="validation",
            )
    raw_bytes = await file.read(settings.max_kb_file_bytes + 1)
    resolved_title = title.strip() or (file.filename or "Document").rsplit(".", 1)[0]
    doc_rec, ver_rec, job_rec = await service.upload_document(
        repo=repo,
        jobs=jobs,
        auth=auth,
        filename=file.filename,
        raw_bytes=raw_bytes,
        title=resolved_title,
        kind=kind,
        language=language,
        branch_id=branch_id,
        document_id=document_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    warnings = list(ver_rec.warning_flags)
    return KnowledgeUploadOut(
        document=_doc_to_out(doc_rec),
        version=_ver_to_out(ver_rec),
        job=job_to_out(job_rec),
        warnings=warnings,
    )


@knowledge_router.get(
    "/documents/{document_id}",
    response_model=KnowledgeDocumentDetailOut,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def get_knowledge_document(
    document_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("kb:read")),
    repo: KnowledgeRepository = Depends(get_knowledge_repository),
) -> KnowledgeDocumentDetailOut:
    """Inspect a knowledge document and its version history within active org."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    doc = await repo.get_document(auth.active_org_id, document_id)
    if doc is None:
        raise ProblemError(
            status=404,
            title="Knowledge document not found",
            detail="Knowledge document not found in active organization.",
            problem_type="not-found",
        )
    versions = await repo.list_versions(auth.active_org_id, document_id)
    return KnowledgeDocumentDetailOut(
        document=_doc_to_out(doc),
        versions=[_ver_to_out(v) for v in versions],
    )


@knowledge_router.post(
    "/documents/{document_id}/reindex",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def reindex_knowledge_document(
    document_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("kb:write")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("upload", scope="org_or_ip")),
    repo: KnowledgeRepository = Depends(get_knowledge_repository),
    jobs: JobQueueRepository = Depends(get_job_repository),
    service: KnowledgeIngestionService = Depends(get_knowledge_service),
    settings: Settings = Depends(get_app_settings),
) -> JobOut:
    """Enqueue a background reindex job for a knowledge document."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    job = await service.reindex_document(
        repo=repo,
        jobs=jobs,
        auth=auth,
        document_id=document_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return job_to_out(job)


@knowledge_router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def delete_knowledge_document(
    document_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("kb:write")),
    repo: KnowledgeRepository = Depends(get_knowledge_repository),
    service: KnowledgeIngestionService = Depends(get_knowledge_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Delete a knowledge document, all versions, chunks, and private blobs."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.delete_document(
        repo=repo,
        auth=auth,
        document_id=document_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@knowledge_router.post(
    "/search",
    response_model=KnowledgeSearchOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        422: {"description": "Validation failed"},
        429: {"description": "AI/Search rate limit exceeded"},
        503: {"description": "Embedding provider unavailable"},
    },
)
async def search_knowledge_base(
    payload: KnowledgeSearchIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("kb:read")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("ai", scope="org_or_ip")),
    repo: RetrievalRepository = Depends(get_retrieval_repository),
    settings: Settings = Depends(get_app_settings),
) -> KnowledgeSearchOut:
    """Run hybrid vector + FTS RRF search scoped strictly to active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    service = HybridRetrievalService(settings=settings, adapter=build_embedding_adapter(settings))
    try:
        res = await service.search(
            repo=repo,
            auth=auth,
            query=payload.query,
            kind=payload.kind,
            branch_id=payload.branch_id,
            language=payload.language,
            top_k=payload.top_k,
            request_id=get_request_id(request),
            client_ip=_resolved_ip(request, settings),
        )
    except EmbeddingError as exc:
        raise ProblemError(
            status=503,
            title="Embedding service unavailable",
            detail=str(exc) or "Embedding backend is unavailable or returned invalid vectors.",
            problem_type="service-unavailable",
        ) from exc
    return KnowledgeSearchOut(
        query=res.query,
        abstained=res.abstained,
        message=res.message,
        hits=[
            KnowledgeSearchHitOut(
                chunk_id=h.chunk_id,
                document_id=h.document_id,
                document_title=h.document_title,
                version_number=h.version_number,
                kind=h.kind,
                section=h.section,
                page_number=h.page_number,
                language=h.language,
                branch_id=h.branch_id,
                content=h.content,
                rrf_score=h.rrf_score,
                vector_score=h.vector_score,
                keyword_score=h.keyword_score,
                signal_score=h.signal_score,
                untrusted_data=h.untrusted_data,
            )
            for h in res.hits
        ],
        vector_candidates=res.vector_candidates,
        keyword_candidates=res.keyword_candidates,
        threshold_applied=res.threshold_applied,
    )
