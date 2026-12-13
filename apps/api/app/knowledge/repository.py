"""Repository layer for tenant-isolated knowledge documents, versions, chunks, and files."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import delete, desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.core.models import (
    BackgroundJob,
    DocumentChunk,
    DocumentVersion,
    FileObject,
    KnowledgeDocument,
)
from app.core.tenancy import TenantScopedRepository
from app.knowledge.chunker import ChunkDraft


@dataclass(frozen=True, slots=True)
class FileObjectRecord:
    """Domain projection of a stored file object."""

    id: uuid.UUID
    org_id: uuid.UUID
    storage_key: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    created_by: uuid.UUID | None
    created_at: datetime
    expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class KnowledgeDocumentRecord:
    """Domain projection of a tenant knowledge document root."""

    id: uuid.UUID
    org_id: uuid.UUID
    title: str
    kind: str
    language: str
    branch_id: uuid.UUID | None
    active_version_id: uuid.UUID | None
    status: str
    failure_reason: str | None
    warning_flags: tuple[str, ...]
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DocumentVersionRecord:
    """Domain projection of a single knowledge document version."""

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    file_object_id: uuid.UUID
    status: str
    is_active: bool
    failure_reason: str | None
    warning_flags: tuple[str, ...]
    page_count: int | None
    chunk_count: int
    created_at: datetime
    activated_at: datetime | None


@dataclass(frozen=True, slots=True)
class DocumentChunkRecord:
    """Domain projection of a persisted knowledge chunk."""

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    chunk_index: int
    kind: str
    section: str | None
    page_number: int | None
    language: str
    branch_id: uuid.UUID | None
    content: str
    token_count: int
    is_active: bool
    chunk_metadata: dict[str, Any]


def _to_file_rec(row: FileObject) -> FileObjectRecord:
    return FileObjectRecord(
        id=row.id,
        org_id=row.org_id,
        storage_key=row.storage_key,
        original_filename=row.original_filename,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def _to_doc_rec(row: KnowledgeDocument) -> KnowledgeDocumentRecord:
    return KnowledgeDocumentRecord(
        id=row.id,
        org_id=row.org_id,
        title=row.title,
        kind=row.kind,
        language=row.language,
        branch_id=row.branch_id,
        active_version_id=row.active_version_id,
        status=row.status,
        failure_reason=row.failure_reason,
        warning_flags=tuple(row.warning_flags),
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_ver_rec(row: DocumentVersion) -> DocumentVersionRecord:
    return DocumentVersionRecord(
        id=row.id,
        org_id=row.org_id,
        document_id=row.document_id,
        version_number=row.version_number,
        file_object_id=row.file_object_id,
        status=row.status,
        is_active=row.is_active,
        failure_reason=row.failure_reason,
        warning_flags=tuple(row.warning_flags),
        page_count=row.page_count,
        chunk_count=row.chunk_count,
        created_at=row.created_at,
        activated_at=row.activated_at,
    )


def _to_chunk_rec(row: DocumentChunk) -> DocumentChunkRecord:
    return DocumentChunkRecord(
        id=row.id,
        org_id=row.org_id,
        document_id=row.document_id,
        version_id=row.version_id,
        version_number=row.version_number,
        chunk_index=row.chunk_index,
        kind=row.kind,
        section=row.section,
        page_number=row.page_number,
        language=row.language,
        branch_id=row.branch_id,
        content=row.content,
        token_count=row.token_count,
        is_active=row.is_active,
        chunk_metadata=dict(row.chunk_metadata),
    )


class KnowledgeRepository(Protocol):
    """Protocol for tenant-scoped document, version, file, and chunk persistence."""

    async def create_file_and_document_version(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID | None,
        title: str,
        kind: str,
        language: str,
        branch_id: uuid.UUID | None,
        storage_key: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> tuple[FileObjectRecord, KnowledgeDocumentRecord, DocumentVersionRecord]:
        """Persist file_object + document (if new) + inactive pending document_version."""

    async def list_documents(self, org_id: uuid.UUID) -> list[KnowledgeDocumentRecord]:
        """List documents owned by org_id newest first."""

    async def get_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> KnowledgeDocumentRecord | None:
        """Fetch one document strictly scoped to org_id."""

    async def list_versions(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[DocumentVersionRecord]:
        """List versions for a document newest first."""

    async def get_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> DocumentVersionRecord | None:
        """Fetch a single document_version scoped to org_id."""

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        """Fetch stored file_object metadata scoped to org_id."""

    async def list_file_keys_for_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[str]:
        """List all storage_key paths referenced by versions of a document."""

    async def mark_version_processing(
        self, *, org_id: uuid.UUID, version_id: uuid.UUID, now: datetime
    ) -> None:
        """Set version state to processing without activating or modifying old active version."""

    async def activate_version_with_chunks(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        page_count: int | None,
        warning_flags: list[str],
        chunks: list[ChunkDraft],
        now: datetime,
    ) -> list[DocumentChunkRecord]:
        """Insert chunks cleanly and atomically swap active version & chunk flags."""

    async def mark_version_pending_retry(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        retry_reason: str,
        now: datetime,
    ) -> None:
        """Reset version to pending while retry backoff is active without false failure state."""

    async def mark_version_failed(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        failure_reason: str,
        warning_flags: list[str],
        now: datetime,
    ) -> None:
        """Record failure on target version while preserving prior active version if one exists."""

    async def list_chunks_for_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[DocumentChunkRecord]:
        """List ordered chunks for a document version."""

    async def delete_document(self, org_id: uuid.UUID, document_id: uuid.UUID) -> bool:
        """Transactionally delete document, versions, chunks, and orphaned file objects."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Write append-only audit log event."""

    async def commit(self) -> None:
        """Commit active DB transaction."""

    async def rollback(self) -> None:
        """Roll back active DB transaction safely on failure."""


class SqlKnowledgeRepository:
    """PostgreSQL + FORCE RLS repository for knowledge ingestion."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._auth_audit = SqlAuthRepository(session)

    async def create_file_and_document_version(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID | None,
        title: str,
        kind: str,
        language: str,
        branch_id: uuid.UUID | None,
        storage_key: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> tuple[FileObjectRecord, KnowledgeDocumentRecord, DocumentVersionRecord]:
        files_repo = TenantScopedRepository[FileObject](self._session, org_id)
        docs_repo = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        vers_repo = TenantScopedRepository[DocumentVersion](self._session, org_id)

        file_row = FileObject(
            org_id=org_id,
            storage_key=storage_key,
            original_filename=original_filename,
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
            created_by=created_by,
            created_at=now,
        )
        await files_repo.add_scoped(file_row)

        if document_id is not None:
            await docs_repo.ensure_rls_context()
            doc_row = (
                await self._session.execute(
                    docs_repo.scope_query(
                        KnowledgeDocument,
                        select(KnowledgeDocument).where(KnowledgeDocument.id == document_id),
                    ).with_for_update()
                )
            ).scalar_one_or_none()
            if doc_row is None:
                raise LookupError("Knowledge document not found.")
            existing_vers = (
                await self._session.execute(
                    vers_repo.scope_query(
                        DocumentVersion,
                        select(DocumentVersion.version_number).where(
                            DocumentVersion.document_id == doc_row.id
                        ),
                    )
                )
            ).scalars().all()
            next_version = (max(existing_vers) if existing_vers else 0) + 1
            if doc_row.active_version_id is None:
                doc_row.status = "pending"
                doc_row.failure_reason = None
            doc_row.updated_at = now
        else:
            doc_row = KnowledgeDocument(
                org_id=org_id,
                title=title,
                kind=kind,
                language=language,
                branch_id=branch_id,
                active_version_id=None,
                status="pending",
                warning_flags=[],
                created_by=created_by,
                created_at=now,
                updated_at=now,
            )
            await docs_repo.add_scoped(doc_row)
            next_version = 1

        ver_row = DocumentVersion(
            org_id=org_id,
            document_id=doc_row.id,
            version_number=next_version,
            file_object_id=file_row.id,
            status="pending",
            is_active=False,
            warning_flags=[],
            chunk_count=0,
            created_at=now,
        )
        await vers_repo.add_scoped(ver_row)
        await self._session.flush()
        return _to_file_rec(file_row), _to_doc_rec(doc_row), _to_ver_rec(ver_row)

    async def list_documents(self, org_id: uuid.UUID) -> list[KnowledgeDocumentRecord]:
        scoped = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            KnowledgeDocument,
            select(KnowledgeDocument).order_by(desc(KnowledgeDocument.created_at)),
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_doc_rec(r) for r in rows]

    async def get_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> KnowledgeDocumentRecord | None:
        scoped = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        row = await scoped.get_scoped_by_id(KnowledgeDocument, document_id)
        return _to_doc_rec(row) if row is not None else None

    async def list_versions(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[DocumentVersionRecord]:
        scoped = TenantScopedRepository[DocumentVersion](self._session, org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            DocumentVersion,
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(desc(DocumentVersion.version_number)),
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_ver_rec(r) for r in rows]

    async def get_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> DocumentVersionRecord | None:
        scoped = TenantScopedRepository[DocumentVersion](self._session, org_id)
        row = await scoped.get_scoped_by_id(DocumentVersion, version_id)
        return _to_ver_rec(row) if row is not None else None

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        scoped = TenantScopedRepository[FileObject](self._session, org_id)
        row = await scoped.get_scoped_by_id(FileObject, file_object_id)
        return _to_file_rec(row) if row is not None else None

    async def list_file_keys_for_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[str]:
        scoped = TenantScopedRepository[FileObject](self._session, org_id)
        await scoped.ensure_rls_context()
        stmt = (
            select(FileObject.storage_key)
            .join(DocumentVersion, DocumentVersion.file_object_id == FileObject.id)
            .where(
                FileObject.org_id == org_id,
                DocumentVersion.org_id == org_id,
                DocumentVersion.document_id == document_id,
            )
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def mark_version_processing(
        self, *, org_id: uuid.UUID, version_id: uuid.UUID, now: datetime
    ) -> None:
        scoped = TenantScopedRepository[DocumentVersion](self._session, org_id)
        ver = await scoped.get_scoped_by_id(DocumentVersion, version_id)
        if ver is not None:
            ver.status = "processing"
            ver.failure_reason = None
            doc = await TenantScopedRepository[KnowledgeDocument](
                self._session, org_id
            ).get_scoped_by_id(KnowledgeDocument, ver.document_id)
            if doc is not None and doc.active_version_id is None:
                doc.status = "processing"
                doc.updated_at = now
            await self._session.flush()

    async def activate_version_with_chunks(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        page_count: int | None,
        warning_flags: list[str],
        chunks: list[ChunkDraft],
        now: datetime,
    ) -> list[DocumentChunkRecord]:
        docs_repo = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        vers_repo = TenantScopedRepository[DocumentVersion](self._session, org_id)
        chunks_repo = TenantScopedRepository[DocumentChunk](self._session, org_id)
        await chunks_repo.ensure_rls_context()

        # Replace any partial/prior chunks for this version safely before activating.
        existing_for_ver = (
            await self._session.execute(
                chunks_repo.scope_query(
                    DocumentChunk,
                    select(DocumentChunk).where(DocumentChunk.version_id == version_id),
                )
            )
        ).scalars().all()
        for old_chunk in existing_for_ver:
            await self._session.delete(old_chunk)
        await self._session.flush()

        # Deactivate prior active versions/chunks atomically in this transaction.
        await self._session.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.org_id == org_id,
                DocumentChunk.document_id == document_id,
                DocumentChunk.is_active.is_(True),
            )
            .values(is_active=False)
        )
        await self._session.execute(
            update(DocumentVersion)
            .where(
                DocumentVersion.org_id == org_id,
                DocumentVersion.document_id == document_id,
                DocumentVersion.is_active.is_(True),
            )
            .values(is_active=False)
        )

        ver = await vers_repo.get_scoped_by_id(DocumentVersion, version_id)
        if ver is None:
            raise LookupError("Target document_version missing.")

        inserted_rows: list[DocumentChunk] = []
        for draft in chunks:
            c_row = DocumentChunk(
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                version_number=draft.version,
                chunk_index=draft.chunk_index,
                kind=draft.kind,
                section=draft.section,
                page_number=draft.page_number,
                language=draft.language,
                branch_id=draft.branch_id,
                valid_from=draft.valid_from,
                valid_until=draft.valid_until,
                content=draft.content,
                token_count=draft.token_count,
                is_active=True,
                chunk_metadata=draft.chunk_metadata,
                created_at=now,
            )
            self._session.add(c_row)
            inserted_rows.append(c_row)

        ver.status = "indexed"
        ver.is_active = True
        ver.failure_reason = None
        ver.warning_flags = list(warning_flags)
        ver.page_count = page_count
        ver.chunk_count = len(inserted_rows)
        ver.activated_at = now

        doc = await docs_repo.get_scoped_by_id(KnowledgeDocument, document_id)
        if doc is not None:
            doc.active_version_id = version_id
            doc.status = "indexed"
            doc.failure_reason = None
            doc.warning_flags = list(warning_flags)
            doc.updated_at = now

        await self._session.flush()
        return [_to_chunk_rec(c) for c in inserted_rows]

    async def mark_version_pending_retry(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        retry_reason: str,
        now: datetime,
    ) -> None:
        docs_repo = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        vers_repo = TenantScopedRepository[DocumentVersion](self._session, org_id)
        ver = await vers_repo.get_scoped_by_id(DocumentVersion, version_id)
        if ver is not None:
            ver.status = "pending"
            ver.is_active = False
            ver.failure_reason = retry_reason[:500]
        doc = await docs_repo.get_scoped_by_id(KnowledgeDocument, document_id)
        if doc is not None:
            if doc.active_version_id is None:
                doc.status = "pending"
            doc.failure_reason = retry_reason[:500]
            doc.updated_at = now
        await self._session.flush()

    async def mark_version_failed(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        failure_reason: str,
        warning_flags: list[str],
        now: datetime,
    ) -> None:
        docs_repo = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        vers_repo = TenantScopedRepository[DocumentVersion](self._session, org_id)
        ver = await vers_repo.get_scoped_by_id(DocumentVersion, version_id)
        if ver is not None:
            ver.status = "failed"
            ver.is_active = False
            ver.failure_reason = failure_reason[:500]
            ver.warning_flags = list(warning_flags)
        doc = await docs_repo.get_scoped_by_id(KnowledgeDocument, document_id)
        if doc is not None:
            # Preserve prior known-good active version cleanly!
            if doc.active_version_id is None:
                doc.status = "failed"
            doc.failure_reason = failure_reason[:500]
            doc.warning_flags = list(warning_flags)
            doc.updated_at = now
        await self._session.flush()

    async def list_chunks_for_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[DocumentChunkRecord]:
        scoped = TenantScopedRepository[DocumentChunk](self._session, org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            DocumentChunk,
            select(DocumentChunk)
            .where(DocumentChunk.version_id == version_id)
            .order_by(DocumentChunk.chunk_index),
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_chunk_rec(r) for r in rows]

    async def delete_document(self, org_id: uuid.UUID, document_id: uuid.UUID) -> bool:
        docs_repo = TenantScopedRepository[KnowledgeDocument](self._session, org_id)
        doc = await docs_repo.get_scoped_by_id(KnowledgeDocument, document_id)
        if doc is None:
            return False
        ver_rows = (
            await self._session.execute(
                select(DocumentVersion.id, DocumentVersion.file_object_id).where(
                    DocumentVersion.org_id == org_id,
                    DocumentVersion.document_id == document_id,
                )
            )
        ).all()
        version_ids = [r[0] for r in ver_rows]
        file_ids = [r[1] for r in ver_rows]
        if version_ids:
            await self._session.execute(
                delete(BackgroundJob).where(
                    BackgroundJob.org_id == org_id,
                    BackgroundJob.resource_type == "document_version",
                    BackgroundJob.resource_id.in_(version_ids),
                    BackgroundJob.state == "queued",
                )
            )
        await self._session.delete(doc)
        await self._session.flush()
        for f_id in set(file_ids):
            f_row = await TenantScopedRepository[FileObject](
                self._session, org_id
            ).get_scoped_by_id(FileObject, f_id)
            if f_row is not None:
                await self._session.delete(f_row)
        await self._session.flush()
        return True

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._auth_audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
