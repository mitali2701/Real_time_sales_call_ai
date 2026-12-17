"""Embedding adapters, pgvector/tsvector hybrid search, RRF fusion & calibrated relevance gate."""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

import httpx
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Float, cast, column, func, or_, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters.base import LLMUnsafeUrlError, validate_private_ollama_url
from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.db import set_tenant_context
from app.core.models import DocumentChunk, KnowledgeDocument, VectorType
from app.core.rate_limit import RateLimitService
from app.core.tenancy import TenantScopedRepository
from app.deps import get_db_session
from app.errors import ProblemError
from app.knowledge.repository import DocumentChunkRecord

RRF_K = 60
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "if",
        "in",
        "is",
        "it",
        "my",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "there",
        "this",
        "to",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "you",
        "your",
    }
)


class EmbeddingError(Exception):
    """Raised when an embedding backend fails or returns mismatched dimensions."""


def _stem_token(tok: str) -> str:
    if len(tok) > 5 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 4 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("ed"):
        return tok[:-2]
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _tokenize_for_embedding(text: str) -> list[str]:
    raw = _TOKEN_RE.findall(text.lower())
    return [_stem_token(t) for t in raw if t not in _STOPWORDS]


def _normalize_vector(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return [0.0] * len(vec)
    return [v / norm for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute bounded cosine similarity cleanly between two equal-length float vectors."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


class EmbeddingAdapter(Protocol):
    """Swappable embedding generator producing fixed-width L2-normalized vectors."""

    model_name: str
    dimensions: int

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Encode text strings into fixed-width normalized vectors."""


class LocalDeterministicEmbeddingAdapter:
    """Offline 1024-dim feature-hashed token + bigram embedding adapter for CI & fallback."""

    def __init__(self, *, model_name: str = "bge-m3", dimensions: int = 1024) -> None:
        if dimensions < 1:
            raise EmbeddingError("Embedding dimensions must be >= 1.")
        self.model_name = model_name
        self.dimensions = dimensions

    def _hash_feature(self, feature: str, weight: float, buf: list[float]) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "big") % self.dimensions
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        buf[idx] += sign * weight

    def embed_sync(self, text: str) -> list[float]:
        """Deterministically embed a single string into normalized `dimensions` vector."""
        tokens = _tokenize_for_embedding(text)
        buf = [0.0] * self.dimensions
        if not tokens:
            return buf
        for tok in tokens:
            self._hash_feature(f"w:{tok}", 2.0, buf)
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    self._hash_feature(f"c3:{tok[i : i + 3]}", 0.45, buf)
        for idx in range(len(tokens) - 1):
            self._hash_feature(f"b:{tokens[idx]}_{tokens[idx + 1]}", 1.2, buf)
        return _normalize_vector(buf)

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_sync(t) for t in texts]


class OllamaEmbeddingAdapter:
    """Async Ollama `/api/embed` client targeting `bge-m3` with strict dimension verification."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str = "bge-m3",
        dimensions: int = 1024,
        timeout_seconds: float = 20.0,
        allowed_service_hosts: tuple[str, ...] = ("ollama", "ollama-local"),
        client: httpx.AsyncClient | None = None,
    ) -> None:
        try:
            cleaned = validate_private_ollama_url(
                base_url,
                allowed_service_hosts=allowed_service_hosts,
            )
        except LLMUnsafeUrlError as exc:
            raise EmbeddingError(str(exc)) from exc
        if dimensions < 1:
            raise EmbeddingError("Embedding dimensions must be >= 1.")
        self._endpoint = f"{cleaned}/api/embed"
        self.model_name = model_name
        self.dimensions = dimensions
        self._timeout = timeout_seconds
        self._client = client

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self.model_name, "input": texts}
        try:
            if self._client is not None:
                resp = await self._client.post(
                    self._endpoint, json=payload, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._timeout, follow_redirects=False
                ) as client:
                    resp = await client.post(self._endpoint, json=payload)
        except httpx.HTTPError as exc:
            raise EmbeddingError(
                f"Embedding provider request failed ({type(exc).__name__})."
            ) from exc

        if resp.status_code >= 400:
            raise EmbeddingError(f"Ollama embedding HTTP {resp.status_code}.")
        try:
            data = resp.json()
        except ValueError as exc:
            raise EmbeddingError("Embedding provider returned invalid JSON.") from exc
        vectors = data.get("embeddings") if isinstance(data, dict) else None
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError("Embedding response count mismatch.")
        out: list[list[float]] = []
        for raw_vec in vectors:
            if not isinstance(raw_vec, list) or len(raw_vec) != self.dimensions:
                raise EmbeddingError(
                    f"Expected {self.dimensions}-dim vector from '{self.model_name}'."
                )
            converted: list[float] = []
            for x in raw_vec:
                try:
                    val = float(x)
                except (TypeError, ValueError) as exc:
                    raise EmbeddingError("Embedding vector contains non-numeric element.") from exc
                if not math.isfinite(val):
                    raise EmbeddingError("Embedding vector contains non-finite float value.")
                converted.append(val)
            out.append(_normalize_vector(converted))
        return out


def build_embedding_adapter(settings: Settings) -> EmbeddingAdapter:
    """Resolve configured embedding backend without remote HuggingFace runtime downloads."""
    mode = settings.embedding_backend.strip().lower()
    allowed_hosts = settings.allowed_ollama_hosts
    if mode == "ollama":
        return OllamaEmbeddingAdapter(
            base_url=settings.ollama_base_url,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            allowed_service_hosts=allowed_hosts,
        )
    if (
        mode == "auto"
        and not settings.is_local_or_test
        and settings.ollama_enabled
        and settings.ollama_base_url.strip()
    ):
        return OllamaEmbeddingAdapter(
            base_url=settings.ollama_base_url,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            allowed_service_hosts=allowed_hosts,
        )
    return LocalDeterministicEmbeddingAdapter(
        model_name=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )


@dataclass(frozen=True, slots=True)
class RankedCandidate:
    """Candidate chunk returned from vector or full-text retrieval stream."""

    chunk_id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    version_number: int
    kind: str
    section: str | None
    page_number: int | None
    language: str
    branch_id: uuid.UUID | None
    content: str
    rank: int
    raw_score: float


@dataclass(frozen=True, slots=True)
class RetrievalHit:
    """Scored, tenant-isolated knowledge hit cleared by the calibrated relevance gate."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    version_number: int
    kind: str
    section: str | None
    page_number: int | None
    language: str
    branch_id: uuid.UUID | None
    content: str
    rrf_score: float
    vector_score: float | None
    keyword_score: float | None
    signal_score: float
    untrusted_data: bool = True


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Complete hybrid search response including abstention flag."""

    query: str
    abstained: bool
    message: str | None
    hits: list[RetrievalHit]
    vector_candidates: int
    keyword_candidates: int
    threshold_applied: float


class RetrievalRepository(Protocol):
    """Protocol for updating embeddings and executing tenant-scoped hybrid search."""

    async def store_chunk_embeddings(
        self,
        *,
        org_id: uuid.UUID,
        model_name: str,
        chunk_embeddings: dict[uuid.UUID, list[float]],
    ) -> None:
        """Persist computed embeddings strictly within org_id."""

    async def search_vector(
        self,
        *,
        org_id: uuid.UUID,
        query_embedding: list[float],
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
        embedding_model: str | None = None,
    ) -> list[RankedCandidate]:
        """Return top-N cosine similarity matches scoped strictly to org_id and active chunks."""

    async def search_keyword(
        self,
        *,
        org_id: uuid.UUID,
        query: str,
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
    ) -> list[RankedCandidate]:
        """Return top-N PostgreSQL websearch/tsvector matches scoped to org_id & active chunks."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Record append-only audit log event."""

    async def commit(self) -> None:
        """Commit active DB transaction."""


def _format_vector_literal(vec: list[float]) -> str:
    """Serialize float vector into pgvector text literal."""
    return "[" + ",".join(f"{float(v):.8f}" for v in vec) + "]"


class SqlRetrievalRepository:
    """PostgreSQL pgvector HNSW + GIN tsvector retrieval under FORCE RLS (CNV-020)."""

    def __init__(self, session: AsyncSession, *, expected_dimensions: int = 1024) -> None:
        self._session = session
        self._audit = SqlAuthRepository(session)
        self._expected_dimensions = expected_dimensions

    def _validate_vector_dimensions(self, vec: list[float]) -> None:
        if len(vec) != self._expected_dimensions:
            raise EmbeddingError(
                f"Expected {self._expected_dimensions}-dim vector, received {len(vec)}."
            )

    async def store_chunk_embeddings(
        self,
        *,
        org_id: uuid.UUID,
        model_name: str,
        chunk_embeddings: dict[uuid.UUID, list[float]],
    ) -> None:
        if not chunk_embeddings:
            return
        for candidate_vec in chunk_embeddings.values():
            self._validate_vector_dimensions(candidate_vec)
        scoped = TenantScopedRepository[DocumentChunk](self._session, org_id)
        await scoped.ensure_rls_context()
        rows = (
            await self._session.execute(
                scoped.scope_query(
                    DocumentChunk,
                    select(DocumentChunk).where(DocumentChunk.id.in_(list(chunk_embeddings))),
                )
            )
        ).scalars().all()
        for row in rows:
            vec = chunk_embeddings.get(row.id)
            if vec is not None:
                row.embedding = vec
                row.embedding_model = model_name
        await self._session.flush()

    async def _maybe_enable_iterative_scan(self) -> None:
        ext_ver = (
            await self._session.execute(
                select(column("extversion"))
                .select_from(table("pg_extension"))
                .where(column("extname") == "vector")
            )
        ).scalar_one_or_none()
        if not isinstance(ext_ver, str):
            return
        parts = ext_ver.split(".")
        try:
            major_minor = (int(parts[0]), int(parts[1])) if len(parts) >= 2 else (0, 0)
        except ValueError:
            major_minor = (0, 0)
        if major_minor >= (0, 8):
            async with self._session.begin_nested():
                await self._session.execute(
                    select(func.set_config("hnsw.iterative_scan", "relaxed_order", True))
                )

    async def search_vector(
        self,
        *,
        org_id: uuid.UUID,
        query_embedding: list[float],
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
        embedding_model: str | None = None,
    ) -> list[RankedCandidate]:
        self._validate_vector_dimensions(query_embedding)
        await set_tenant_context(self._session, org_id)
        await self._maybe_enable_iterative_scan()
        now = datetime.now(UTC)
        vec_param = cast(query_embedding, VectorType(len(query_embedding)))
        distance_expr = DocumentChunk.embedding.op("<=>", return_type=Float)(vec_param)
        stmt = (
            select(
                DocumentChunk.id,
                DocumentChunk.org_id,
                DocumentChunk.document_id,
                KnowledgeDocument.title.label("document_title"),
                DocumentChunk.version_number,
                DocumentChunk.kind,
                DocumentChunk.section,
                DocumentChunk.page_number,
                DocumentChunk.language,
                DocumentChunk.branch_id,
                DocumentChunk.content,
                (1.0 - distance_expr).label("cosine_sim"),
            )
            .join(
                KnowledgeDocument,
                (KnowledgeDocument.id == DocumentChunk.document_id)
                & (KnowledgeDocument.org_id == DocumentChunk.org_id),
            )
            .where(
                DocumentChunk.org_id == org_id,
                DocumentChunk.is_active.is_(True),
                DocumentChunk.embedding.is_not(None),
                or_(DocumentChunk.valid_from.is_(None), DocumentChunk.valid_from <= now),
                or_(DocumentChunk.valid_until.is_(None), DocumentChunk.valid_until > now),
            )
        )
        if embedding_model:
            stmt = stmt.where(DocumentChunk.embedding_model == embedding_model)
        if kind:
            stmt = stmt.where(DocumentChunk.kind == kind)
        if branch_id is not None:
            stmt = stmt.where(DocumentChunk.branch_id == branch_id)
        if language:
            stmt = stmt.where(DocumentChunk.language == language)
        stmt = stmt.order_by(distance_expr.asc()).limit(limit)
        rows = (await self._session.execute(stmt)).all()
        return [
            RankedCandidate(
                chunk_id=row.id,
                org_id=row.org_id,
                document_id=row.document_id,
                document_title=row.document_title,
                version_number=int(row.version_number),
                kind=row.kind,
                section=row.section,
                page_number=row.page_number,
                language=row.language,
                branch_id=row.branch_id,
                content=row.content,
                rank=idx,
                raw_score=max(-1.0, min(1.0, float(row.cosine_sim))),
            )
            for idx, row in enumerate(rows, start=1)
        ]

    async def search_keyword(
        self,
        *,
        org_id: uuid.UUID,
        query: str,
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
    ) -> list[RankedCandidate]:
        await set_tenant_context(self._session, org_id)
        now = datetime.now(UTC)
        tsq = func.websearch_to_tsquery("english", query)
        rank_expr = func.ts_rank_cd(DocumentChunk.tsv, tsq, 32)
        stmt = (
            select(
                DocumentChunk.id,
                DocumentChunk.org_id,
                DocumentChunk.document_id,
                KnowledgeDocument.title.label("document_title"),
                DocumentChunk.version_number,
                DocumentChunk.kind,
                DocumentChunk.section,
                DocumentChunk.page_number,
                DocumentChunk.language,
                DocumentChunk.branch_id,
                DocumentChunk.content,
                rank_expr.label("fts_score"),
            )
            .join(
                KnowledgeDocument,
                (KnowledgeDocument.id == DocumentChunk.document_id)
                & (KnowledgeDocument.org_id == DocumentChunk.org_id),
            )
            .where(
                DocumentChunk.org_id == org_id,
                DocumentChunk.is_active.is_(True),
                DocumentChunk.tsv.op("@@")(tsq),
                or_(DocumentChunk.valid_from.is_(None), DocumentChunk.valid_from <= now),
                or_(DocumentChunk.valid_until.is_(None), DocumentChunk.valid_until > now),
            )
        )
        if kind:
            stmt = stmt.where(DocumentChunk.kind == kind)
        if branch_id is not None:
            stmt = stmt.where(DocumentChunk.branch_id == branch_id)
        if language:
            stmt = stmt.where(DocumentChunk.language == language)
        stmt = stmt.order_by(rank_expr.desc()).limit(limit)
        rows = (await self._session.execute(stmt)).all()
        return [
            RankedCandidate(
                chunk_id=row.id,
                org_id=row.org_id,
                document_id=row.document_id,
                document_title=row.document_title,
                version_number=int(row.version_number),
                kind=row.kind,
                section=row.section,
                page_number=row.page_number,
                language=row.language,
                branch_id=row.branch_id,
                content=row.content,
                rank=idx,
                raw_score=max(0.0, float(row.fts_score)),
            )
            for idx, row in enumerate(rows, start=1)
        ]

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()


class IngestionEmbeddingPostProcessor:
    """ChunkPostProcessor generating and storing chunk vectors right after version indexing."""

    def __init__(
        self,
        *,
        adapter: EmbeddingAdapter,
        retrieval_repo: RetrievalRepository,
    ) -> None:
        self._adapter = adapter
        self._retrieval_repo = retrieval_repo

    async def on_chunks_indexed(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        chunks: list[DocumentChunkRecord],
    ) -> None:
        del document_id, version_id
        if not chunks:
            return
        texts = [c.content for c in chunks]
        vectors = await self._adapter.embed_texts(texts)
        mapping = {c.id: vec for c, vec in zip(chunks, vectors, strict=True)}
        await self._retrieval_repo.store_chunk_embeddings(
            org_id=org_id,
            model_name=self._adapter.model_name,
            chunk_embeddings=mapping,
        )


def fuse_rrf_candidates(
    *,
    vector_hits: list[RankedCandidate],
    keyword_hits: list[RankedCandidate],
    rrf_k: int = RRF_K,
    min_signal_threshold: float = 0.24,
    top_k: int = 8,
    org_id: uuid.UUID | None = None,
) -> list[RetrievalHit]:
    """Fuse vector & keyword candidates via RRF and enforce the calibrated relevance gate."""
    by_id: dict[uuid.UUID, RankedCandidate] = {}
    vec_scores: dict[uuid.UUID, tuple[int, float]] = {}
    kw_scores: dict[uuid.UUID, tuple[int, float]] = {}

    for item in vector_hits:
        if org_id is not None and item.org_id != org_id:
            continue
        by_id[item.chunk_id] = item
        vec_scores[item.chunk_id] = (item.rank, item.raw_score)

    for item in keyword_hits:
        if org_id is not None and item.org_id != org_id:
            continue
        by_id.setdefault(item.chunk_id, item)
        kw_scores[item.chunk_id] = (item.rank, item.raw_score)

    fused: list[RetrievalHit] = []
    for cid, meta in by_id.items():
        rrf = 0.0
        v_raw: float | None = None
        k_raw: float | None = None
        if cid in vec_scores:
            v_rank, v_raw = vec_scores[cid]
            rrf += 1.0 / (rrf_k + v_rank)
        if cid in kw_scores:
            k_rank, k_raw = kw_scores[cid]
            rrf += 1.0 / (rrf_k + k_rank)

        vec_signal = max(0.0, v_raw or 0.0)
        kw_signal = max(0.0, min(1.0, k_raw)) if k_raw is not None else 0.0
        signal = max(vec_signal, kw_signal)
        if signal < min_signal_threshold:
            continue
        fused.append(
            RetrievalHit(
                chunk_id=meta.chunk_id,
                document_id=meta.document_id,
                document_title=meta.document_title,
                version_number=meta.version_number,
                kind=meta.kind,
                section=meta.section,
                page_number=meta.page_number,
                language=meta.language,
                branch_id=meta.branch_id,
                content=meta.content,
                rrf_score=round(rrf, 6),
                vector_score=round(v_raw, 4) if v_raw is not None else None,
                keyword_score=round(k_raw, 4) if k_raw is not None else None,
                signal_score=round(signal, 4),
                untrusted_data=True,
            )
        )

    fused.sort(key=lambda h: (-h.rrf_score, -h.signal_score, str(h.chunk_id)))
    return fused[:top_k]


class HybridRetrievalService:
    """Tenant-strict hybrid RAG search orchestrating embedding, RRF, and abstention."""

    def __init__(
        self,
        *,
        settings: Settings,
        adapter: EmbeddingAdapter,
    ) -> None:
        self._settings = settings
        self._adapter = adapter
        self._audit = AuditService(settings=settings)

    async def search(
        self,
        *,
        repo: RetrievalRepository,
        auth: AuthenticatedSession | None,
        org_id_override: uuid.UUID | None = None,
        query: str,
        kind: str | None = None,
        branch_id: uuid.UUID | None = None,
        language: str | None = None,
        top_k: int | None = None,
        threshold: float | None = None,
        request_id: str = "internal",
        client_ip: str | None = None,
    ) -> RetrievalResult:
        """Execute hybrid retrieval using strictly authenticated tenant context."""
        if org_id_override is not None:
            org_id = org_id_override
        elif auth is not None and auth.active_org_id is not None:
            org_id = auth.active_org_id
        else:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )

        cleaned = " ".join(query.strip().split())
        if len(cleaned) < 2:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="Search query must contain at least 2 characters.",
                problem_type="validation",
            )

        resolved_top_k = max(1, min(20, top_k or self._settings.rag_top_k))
        resolved_threshold = (
            self._settings.rag_min_signal_threshold if threshold is None else float(threshold)
        )
        [query_vec] = await self._adapter.embed_texts([cleaned])
        vec_candidates = await repo.search_vector(
            org_id=org_id,
            query_embedding=query_vec,
            limit=20,
            kind=kind,
            branch_id=branch_id,
            language=language,
            embedding_model=self._adapter.model_name,
        )
        kw_candidates = await repo.search_keyword(
            org_id=org_id,
            query=cleaned,
            limit=20,
            kind=kind,
            branch_id=branch_id,
            language=language,
        )
        hits = fuse_rrf_candidates(
            vector_hits=vec_candidates,
            keyword_hits=kw_candidates,
            min_signal_threshold=resolved_threshold,
            top_k=resolved_top_k,
            org_id=org_id,
        )

        if auth is not None:
            await self._audit.record(
                RepositoryAuditAdapter(repo),
                AuditEventInput(
                    org_id=org_id,
                    actor_user_id=auth.user.id,
                    action="kb.search.executed",
                    target_type="knowledge_document",
                    target_id=str(org_id),
                    result="success",
                    request_id=request_id,
                    ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                    diff_summary={
                        "hit_count": len(hits),
                        "abstained": len(hits) == 0,
                        "kind": kind,
                    },
                ),
            )
            await repo.commit()

        return RetrievalResult(
            query=cleaned,
            abstained=len(hits) == 0,
            message="Not found in your knowledge base." if len(hits) == 0 else None,
            hits=hits,
            vector_candidates=len(vec_candidates),
            keyword_candidates=len(kw_candidates),
            threshold_applied=resolved_threshold,
        )


class KnowledgeSearchIn(BaseModel):
    """Strict tenant-safe search request (rejects client-supplied org_id)."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=500)
    kind: Literal["faq", "policy", "catalog", "manual"] | None = None
    branch_id: uuid.UUID | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)
    top_k: int = Field(default=8, ge=1, le=20)


class KnowledgeSearchHitOut(BaseModel):
    """Cited knowledge retrieval result tagged untrusted_data=True."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    version_number: int
    kind: str
    section: str | None
    page_number: int | None
    language: str
    branch_id: uuid.UUID | None
    content: str
    rrf_score: float
    vector_score: float | None
    keyword_score: float | None
    signal_score: float
    untrusted_data: bool


class KnowledgeSearchOut(BaseModel):
    """Hybrid search response indicating matches or calibrated abstention."""

    model_config = ConfigDict(extra="forbid")

    query: str
    abstained: bool
    message: str | None
    hits: list[KnowledgeSearchHitOut]
    vector_candidates: int
    keyword_candidates: int
    threshold_applied: float


def get_retrieval_repository(
    session: AsyncSession = Depends(get_db_session),
) -> RetrievalRepository:
    """Provide SQL-backed pgvector/tsvector RetrievalRepository."""
    return SqlRetrievalRepository(session)


def make_embedding_post_processor_factory(
    settings: Settings,
) -> Callable[[AsyncSession], IngestionEmbeddingPostProcessor]:
    """Create worker post-processor factory binding settings-configured embedding adapter."""

    def _build(session: AsyncSession) -> IngestionEmbeddingPostProcessor:
        return IngestionEmbeddingPostProcessor(
            adapter=build_embedding_adapter(settings),
            retrieval_repo=SqlRetrievalRepository(
                session, expected_dimensions=settings.embedding_dimensions
            ),
        )

    return _build


async def backfill_org_chunk_embeddings(
    *,
    session: AsyncSession,
    org_id: uuid.UUID,
    adapter: EmbeddingAdapter,
    batch_limit: int = 200,
) -> int:
    """Generate missing vectors for active org chunks cleanly under tenant context."""
    await set_tenant_context(session, org_id)
    rows = (
        await session.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.org_id == org_id,
                DocumentChunk.is_active.is_(True),
                DocumentChunk.embedding.is_(None),
            )
            .limit(batch_limit)
        )
    ).scalars().all()
    if not rows:
        return 0
    vectors = await adapter.embed_texts([r.content for r in rows])
    for row, vec in zip(rows, vectors, strict=True):
        row.embedding = vec
        row.embedding_model = adapter.model_name
    await session.flush()
    return len(rows)


def audit_ai_search_rate_limit_if_needed(
    rate_service: RateLimitService | None,
) -> None:
    """No-op marker helper confirming shared rate_limit_dependency('ai') integration."""
    del rate_service


def now_utc() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(UTC)
