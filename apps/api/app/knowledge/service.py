"""Knowledge upload validation, worker ingestion orchestration, and atomic version swap."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Protocol

from app.auth.repository import AuditEventInput
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.jobs import JobQueueRepository, JobRecord
from app.errors import ProblemError
from app.knowledge.chunker import chunk_document_blocks
from app.knowledge.parsers import DocumentParseError, DocumentParser, ParsedDocument
from app.knowledge.parsers.csv import CsvDocumentParser
from app.knowledge.parsers.docx import DocxDocumentParser
from app.knowledge.parsers.pdf import PdfDocumentParser
from app.knowledge.parsers.txt import TxtDocumentParser
from app.knowledge.repository import (
    DocumentChunkRecord,
    DocumentVersionRecord,
    KnowledgeDocumentRecord,
    KnowledgeRepository,
)
from app.knowledge.sanitizer import (
    detect_extension_and_verify_signature,
    sanitize_filename,
)
from app.knowledge.storage import FileStorageBackend, FileStorageError

ALLOWED_KNOWLEDGE_KINDS = frozenset({"faq", "policy", "catalog", "manual"})
JOB_TYPE_INGEST_DOCUMENT = "knowledge.ingest_version"

_DEFAULT_PARSERS: dict[str, DocumentParser] = {
    "txt": TxtDocumentParser(),
    "pdf": PdfDocumentParser(),
    "docx": DocxDocumentParser(),
    "csv": CsvDocumentParser(),
}


class ChunkPostProcessor(Protocol):
    """Optional extension point (used in CNV-020 to attach embeddings & tsvector cleanly)."""

    async def on_chunks_indexed(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        chunks: list[DocumentChunkRecord],
    ) -> None:
        """Process freshly activated document chunks."""


class KnowledgeIngestionService:
    """Coordinated upload validation, queuing, worker execution, versioning, and deletion."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: FileStorageBackend,
        parsers: dict[str, DocumentParser] | None = None,
        post_processor: ChunkPostProcessor | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._parsers = dict(parsers or _DEFAULT_PARSERS)
        self._audit = AuditService(settings=settings)
        self._post_processor = post_processor

    @property
    def allowed_extensions(self) -> frozenset[str]:
        """Supported file extensions from active parser registry."""
        return frozenset(self._parsers.keys())

    async def upload_document(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        auth: AuthenticatedSession,
        filename: str | None,
        raw_bytes: bytes,
        title: str,
        kind: str,
        language: str,
        branch_id: uuid.UUID | None,
        document_id: uuid.UUID | None,
        request_id: str,
        client_ip: str | None,
    ) -> tuple[KnowledgeDocumentRecord, DocumentVersionRecord, JobRecord]:
        """Validate upload, persist private blob, create inactive version & queued job."""
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        cleaned_kind = kind.strip().lower()
        if cleaned_kind not in ALLOWED_KNOWLEDGE_KINDS:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail=f"Knowledge kind must be one of {sorted(ALLOWED_KNOWLEDGE_KINDS)}.",
                problem_type="validation",
            )
        cleaned_title = title.strip()
        if len(cleaned_title) < 2 or len(cleaned_title) > 200:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="Document title must be between 2 and 200 characters.",
                problem_type="validation",
            )

        safe_name = sanitize_filename(filename)
        ext, verified_mime = detect_extension_and_verify_signature(
            filename=safe_name,
            raw_bytes=raw_bytes,
            max_file_bytes=self._settings.max_kb_file_bytes,
            allowed_extensions=self.allowed_extensions,
        )

        blob = self._storage.put_bytes(org_id=org_id, extension=ext, data=raw_bytes)
        now = datetime.now(UTC)
        try:
            try:
                file_rec, doc_rec, ver_rec = await repo.create_file_and_document_version(
                    org_id=org_id,
                    document_id=document_id,
                    title=cleaned_title,
                    kind=cleaned_kind,
                    language=language.strip() or "en",
                    branch_id=branch_id,
                    storage_key=blob.storage_key,
                    original_filename=safe_name,
                    content_type=verified_mime,
                    size_bytes=blob.size_bytes,
                    sha256=blob.sha256,
                    created_by=auth.user.id,
                    now=now,
                )
            except LookupError as exc:
                raise ProblemError(
                    status=404,
                    title="Knowledge document not found",
                    detail="Target document does not exist in active organization.",
                    problem_type="not-found",
                ) from exc

            job_rec = await jobs.enqueue_job(
                org_id=org_id,
                job_type=JOB_TYPE_INGEST_DOCUMENT,
                resource_type="document_version",
                resource_id=ver_rec.id,
                payload={
                    "document_id": str(doc_rec.id),
                    "version_id": str(ver_rec.id),
                    "extension": ext,
                    "file_object_id": str(file_rec.id),
                },
                max_attempts=3,
                now=now,
            )
            await self._audit.record(
                RepositoryAuditAdapter(repo),
                AuditEventInput(
                    org_id=org_id,
                    actor_user_id=auth.user.id,
                    action="kb.document.uploaded",
                    target_type="knowledge_document",
                    target_id=str(doc_rec.id),
                    result="success",
                    request_id=request_id,
                    ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                    diff_summary={
                        "kind": cleaned_kind,
                        "version": ver_rec.version_number,
                        "content_type": verified_mime,
                    },
                ),
            )
            await repo.commit()
        except Exception:
            # Never leave orphan stored blobs on failed upload transactions.
            self._storage.delete_object(org_id=org_id, storage_key=blob.storage_key)
            raise

        if self._settings.kb_process_inline:
            await self.run_inline_job(
                repo=repo,
                jobs=jobs,
                org_id=org_id,
                job_id=job_rec.id,
                worker_id="inline-api",
            )
            refreshed_doc = await repo.get_document(org_id, doc_rec.id)
            refreshed_ver = await repo.get_version(org_id, ver_rec.id)
            refreshed_job = await jobs.get_job(org_id, job_rec.id)
            if refreshed_doc is not None:
                doc_rec = refreshed_doc
            if refreshed_ver is not None:
                ver_rec = refreshed_ver
            if refreshed_job is not None:
                job_rec = refreshed_job

        return doc_rec, ver_rec, job_rec

    async def reindex_document(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        auth: AuthenticatedSession,
        document_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> JobRecord:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        doc = await repo.get_document(org_id, document_id)
        if doc is None:
            raise ProblemError(
                status=404,
                title="Knowledge document not found",
                detail="Knowledge document not found in active organization.",
                problem_type="not-found",
            )
        versions = await repo.list_versions(org_id, document_id)
        if not versions:
            raise ProblemError(
                status=404,
                title="Version not found",
                detail="Document has no versions to reindex.",
                problem_type="not-found",
            )
        target_ver = (
            next((v for v in versions if v.id == doc.active_version_id), None) or versions[0]
        )
        file_obj = await repo.get_file_object(org_id, target_ver.file_object_id)
        if file_obj is None:
            raise ProblemError(
                status=404,
                title="Stored file not found",
                detail="Source file for document version is missing.",
                problem_type="not-found",
            )
        ext = file_obj.storage_key.rsplit(".", 1)[-1].lower()
        now = datetime.now(UTC)
        job_rec = await jobs.enqueue_job(
            org_id=org_id,
            job_type=JOB_TYPE_INGEST_DOCUMENT,
            resource_type="document_version",
            resource_id=target_ver.id,
            payload={
                "document_id": str(doc.id),
                "version_id": str(target_ver.id),
                "extension": ext,
                "file_object_id": str(file_obj.id),
            },
            max_attempts=3,
            now=now,
        )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="kb.document.reindex_requested",
                target_type="knowledge_document",
                target_id=str(doc.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"version_id": str(target_ver.id)},
            ),
        )
        await repo.commit()
        if self._settings.kb_process_inline:
            await self.run_inline_job(
                repo=repo,
                jobs=jobs,
                org_id=org_id,
                job_id=job_rec.id,
                worker_id="inline-reindex",
            )
            refreshed = await jobs.get_job(org_id, job_rec.id)
            if refreshed is not None:
                job_rec = refreshed
        return job_rec

    async def delete_document(
        self,
        *,
        repo: KnowledgeRepository,
        auth: AuthenticatedSession,
        document_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        keys = await repo.list_file_keys_for_document(org_id, document_id)
        deleted = await repo.delete_document(org_id, document_id)
        if not deleted:
            raise ProblemError(
                status=404,
                title="Knowledge document not found",
                detail="Knowledge document not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="kb.document.deleted",
                target_type="knowledge_document",
                target_id=str(document_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={},
            ),
        )
        await repo.commit()
        for key in keys:
            try:
                self._storage.delete_object(org_id=org_id, storage_key=key)
            except FileStorageError:
                pass

    async def run_inline_job(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        worker_id: str = "inline-api",
    ) -> bool:
        """Process ONLY the caller's single job within org_id (never drains other tenants)."""
        claimed = await jobs.claim_job_by_id(
            org_id=org_id,
            job_id=job_id,
            worker_id=worker_id,
            now=datetime.now(UTC),
        )
        if claimed is None:
            return False
        await repo.commit()
        await self._process_claimed_job(repo=repo, jobs=jobs, job=claimed)
        return True

    async def run_worker_once(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        worker_id: str = "kb-worker",
        limit: int = 10,
    ) -> int:
        """Claim pending ingestion jobs using SKIP LOCKED and execute cleanly under RLS."""
        now = datetime.now(UTC)
        claimed = await jobs.claim_next_jobs(
            job_type=JOB_TYPE_INGEST_DOCUMENT,
            worker_id=worker_id,
            limit=limit,
            stale_seconds=self._settings.kb_lock_stale_seconds,
            now=now,
        )
        if claimed:
            await repo.commit()
        processed = 0
        for job in claimed:
            await self._process_claimed_job(repo=repo, jobs=jobs, job=job)
            processed += 1
        return processed

    async def _record_job_failure(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        job: JobRecord,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        reason: str,
        retryable: bool,
    ) -> None:
        now = datetime.now(UTC)
        will_retry = retryable and job.attempts < job.max_attempts
        if will_retry:
            await repo.mark_version_pending_retry(
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                retry_reason=reason,
                now=now,
            )
        else:
            await repo.mark_version_failed(
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                failure_reason=reason,
                warning_flags=[],
                now=now,
            )
        await jobs.mark_failed_or_retry(
            org_id=org_id,
            job_id=job.id,
            error_message=reason,
            retryable=retryable,
            now=now,
        )
        await repo.commit()

    async def _process_claimed_job(
        self,
        *,
        repo: KnowledgeRepository,
        jobs: JobQueueRepository,
        job: JobRecord,
    ) -> None:
        now = datetime.now(UTC)
        org_id = job.org_id
        version_id = uuid.UUID(str(job.payload.get("version_id", job.resource_id)))
        document_id = uuid.UUID(str(job.payload["document_id"]))
        extension = str(job.payload.get("extension", "txt")).lower()

        ver = await repo.get_version(org_id, version_id)
        doc = await repo.get_document(org_id, document_id)
        if ver is None or doc is None:
            await jobs.mark_failed_or_retry(
                org_id=org_id,
                job_id=job.id,
                error_message="Target document version no longer exists.",
                retryable=False,
                now=now,
            )
            await repo.commit()
            return

        file_obj = await repo.get_file_object(org_id, ver.file_object_id)
        if file_obj is None:
            await self._record_job_failure(
                repo=repo,
                jobs=jobs,
                job=job,
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                reason="Stored file missing.",
                retryable=False,
            )
            return

        parser = self._parsers.get(extension)
        if parser is None:
            await self._record_job_failure(
                repo=repo,
                jobs=jobs,
                job=job,
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                reason=f"No parser registered for '.{extension}'.",
                retryable=False,
            )
            return

        await repo.mark_version_processing(org_id=org_id, version_id=version_id, now=now)
        try:
            raw_bytes = self._storage.read_bytes(org_id=org_id, storage_key=file_obj.storage_key)
            parsed: ParsedDocument = await asyncio.wait_for(
                asyncio.to_thread(
                    parser.parse,
                    raw_bytes=raw_bytes,
                    max_pages=self._settings.max_kb_pdf_pages,
                ),
                timeout=self._settings.kb_parser_timeout_seconds,
            )
            drafts = chunk_document_blocks(
                blocks=parsed.blocks,
                org_id=org_id,
                document_id=document_id,
                version=ver.version_number,
                kind=doc.kind,
                language=doc.language,
                branch_id=doc.branch_id,
            )
            if not drafts:
                raise DocumentParseError("Document produced zero searchable chunks.")

            done_at = datetime.now(UTC)
            activated_chunks = await repo.activate_version_with_chunks(
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                page_count=parsed.page_count,
                warning_flags=list(parsed.warning_flags),
                chunks=drafts,
                now=done_at,
            )
            if self._post_processor is not None:
                await self._post_processor.on_chunks_indexed(
                    org_id=org_id,
                    document_id=document_id,
                    version_id=version_id,
                    chunks=activated_chunks,
                )
            await jobs.mark_succeeded(org_id=org_id, job_id=job.id, now=done_at)
            await repo.commit()
        except TimeoutError:
            await repo.rollback()
            await self._record_job_failure(
                repo=repo,
                jobs=jobs,
                job=job,
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                reason="Document parsing exceeded CPU/time cap.",
                retryable=False,
            )
        except (DocumentParseError, FileStorageError) as exc:
            await repo.rollback()
            await self._record_job_failure(
                repo=repo,
                jobs=jobs,
                job=job,
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                reason=str(exc) or "Document parsing failed.",
                retryable=False,
            )
        except Exception:
            await repo.rollback()
            await self._record_job_failure(
                repo=repo,
                jobs=jobs,
                job=job,
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                reason="Unexpected transient ingestion failure.",
                retryable=True,
            )
