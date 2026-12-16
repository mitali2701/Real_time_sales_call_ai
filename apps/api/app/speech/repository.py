"""Tenant-scoped persistence for temporary audio FileObjects and ConversationSegments."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import Conversation, ConversationSegment, FileObject
from app.core.tenancy import TenantScopedRepository
from app.deps import get_db_session
from app.knowledge.repository import FileObjectRecord
from app.speech.transcriber import TranscribedSegment


@dataclass(frozen=True, slots=True)
class ConversationSegmentRecord:
    """Domain projection of a persisted tenant-scoped transcript segment."""

    id: uuid.UUID
    org_id: uuid.UUID
    conversation_id: uuid.UUID
    segment_index: int
    speaker_label: str
    speaker_role: str
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None
    words: list[dict[str, Any]]
    created_at: datetime


def _to_segment_record(row: ConversationSegment) -> ConversationSegmentRecord:
    return ConversationSegmentRecord(
        id=row.id,
        org_id=row.org_id,
        conversation_id=row.conversation_id,
        segment_index=int(row.segment_index),
        speaker_label=row.speaker_label,
        speaker_role=row.speaker_role,
        start_ms=int(row.start_ms),
        end_ms=int(row.end_ms),
        text=row.text,
        confidence=float(row.confidence) if row.confidence is not None else None,
        words=list(row.words_json),
        created_at=row.created_at,
    )


class SpeechRepository(Protocol):
    """Protocol for tenant-scoped audio temp storage metadata and transcript segments."""

    async def create_temp_audio_file(
        self,
        *,
        org_id: uuid.UUID,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID | None,
        expires_at: datetime,
        now: datetime,
    ) -> FileObjectRecord:
        """Persist temp audio FileObject with TTL expiry (never stores raw client path)."""

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        """Fetch FileObject strictly within org_id."""

    async def delete_file_object(self, org_id: uuid.UUID, file_object_id: uuid.UUID) -> str | None:
        """Delete FileObject row and return its storage_key if present."""

    async def list_expired_temp_audio_files(
        self, *, org_id: uuid.UUID, now: datetime
    ) -> list[FileObjectRecord]:
        """List expired audio FileObjects eligible for TTL sweeping."""

    async def replace_segments(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        segments: list[TranscribedSegment],
        append: bool,
        now: datetime,
    ) -> list[ConversationSegmentRecord]:
        """Persist transcript segments (replacing or appending for chunked live uploads)."""

    async def list_segments(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConversationSegmentRecord]:
        """List ordered transcript segments strictly within org_id."""

    async def commit(self) -> None:
        """Commit pending audio metadata, segment, and job writes."""


class SqlSpeechRepository:
    """PostgreSQL TenantScopedRepository-backed audio metadata & segment store."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_temp_audio_file(
        self,
        *,
        org_id: uuid.UUID,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID | None,
        expires_at: datetime,
        now: datetime,
    ) -> FileObjectRecord:
        scoped = TenantScopedRepository[FileObject](self._session, org_id)
        row = FileObject(
            org_id=org_id,
            storage_key=storage_key,
            original_filename="audio_upload",
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
            created_by=created_by,
            expires_at=expires_at,
            created_at=now,
        )
        await scoped.add_scoped(row)
        return FileObjectRecord(
            id=row.id,
            org_id=row.org_id,
            storage_key=row.storage_key,
            original_filename=row.original_filename,
            content_type=row.content_type,
            size_bytes=int(row.size_bytes),
            sha256=row.sha256,
            created_by=row.created_by,
            created_at=row.created_at,
            expires_at=row.expires_at,
        )

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        scoped = TenantScopedRepository[FileObject](self._session, org_id)
        row = await scoped.get_scoped_by_id(FileObject, file_object_id)
        if row is None:
            return None
        return FileObjectRecord(
            id=row.id,
            org_id=row.org_id,
            storage_key=row.storage_key,
            original_filename=row.original_filename,
            content_type=row.content_type,
            size_bytes=int(row.size_bytes),
            sha256=row.sha256,
            created_by=row.created_by,
            created_at=row.created_at,
            expires_at=row.expires_at,
        )

    async def delete_file_object(self, org_id: uuid.UUID, file_object_id: uuid.UUID) -> str | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(FileObject).where(
                    FileObject.org_id == org_id,
                    FileObject.id == file_object_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        key = row.storage_key
        # Detach any conversations referencing this file_object before DELETE:
        # PostgreSQL composite FK (org_id, audio_file_object_id) ON DELETE SET NULL
        # would otherwise attempt to NULL conversations.org_id (NOT NULL).
        await self._session.execute(
            update(Conversation)
            .where(
                Conversation.org_id == org_id,
                Conversation.audio_file_object_id == file_object_id,
            )
            .values(audio_file_object_id=None)
        )
        await self._session.execute(
            delete(FileObject).where(
                FileObject.org_id == org_id,
                FileObject.id == file_object_id,
            )
        )
        await self._session.flush()
        return key

    async def list_expired_temp_audio_files(
        self, *, org_id: uuid.UUID, now: datetime
    ) -> list[FileObjectRecord]:
        await set_tenant_context(self._session, org_id)
        rows = (
            await self._session.execute(
                select(FileObject).where(
                    FileObject.org_id == org_id,
                    FileObject.expires_at.is_not(None),
                    FileObject.expires_at <= now,
                )
            )
        ).scalars().all()
        return [
            FileObjectRecord(
                id=r.id,
                org_id=r.org_id,
                storage_key=r.storage_key,
                original_filename=r.original_filename,
                content_type=r.content_type,
                size_bytes=int(r.size_bytes),
                sha256=r.sha256,
                created_by=r.created_by,
                created_at=r.created_at,
                expires_at=r.expires_at,
            )
            for r in rows
        ]

    async def replace_segments(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        segments: list[TranscribedSegment],
        append: bool,
        now: datetime,
    ) -> list[ConversationSegmentRecord]:
        await set_tenant_context(self._session, org_id)
        base_index = 0
        if not append:
            await self._session.execute(
                delete(ConversationSegment).where(
                    ConversationSegment.org_id == org_id,
                    ConversationSegment.conversation_id == conversation_id,
                )
            )
        else:
            existing = await self.list_segments(org_id, conversation_id)
            base_index = len(existing)

        scoped = TenantScopedRepository[ConversationSegment](self._session, org_id)
        created: list[ConversationSegmentRecord] = []
        for offset, seg in enumerate(segments):
            row = ConversationSegment(
                org_id=org_id,
                conversation_id=conversation_id,
                segment_index=base_index + offset,
                speaker_label=seg.speaker_label,
                speaker_role=seg.speaker_role,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                text=seg.text,
                confidence=Decimal(str(round(seg.confidence, 3))),
                words_json=[
                    {
                        "word": w.word,
                        "start_ms": w.start_ms,
                        "end_ms": w.end_ms,
                        "probability": w.probability,
                    }
                    for w in seg.words
                ],
                created_at=now,
            )
            await scoped.add_scoped(row)
            created.append(_to_segment_record(row))
        return created

    async def list_segments(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConversationSegmentRecord]:
        scoped = TenantScopedRepository[ConversationSegment](self._session, org_id)
        rows = await scoped.list_scoped(
            ConversationSegment,
            ConversationSegment.conversation_id == conversation_id,
            order_by=ConversationSegment.segment_index.asc(),
            limit=500,
        )
        return [_to_segment_record(r) for r in rows]

    async def commit(self) -> None:
        """Commit active transaction for HTTP request durability."""
        await self._session.commit()


def get_speech_repository(
    session: AsyncSession = Depends(get_db_session),
) -> SpeechRepository:
    """Provide SQL-backed SpeechRepository scoped to active DB session."""
    return SqlSpeechRepository(session)
