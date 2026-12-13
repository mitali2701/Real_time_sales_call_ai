"""Tenant-scoped persistence for customers, conversations, consent history, & retention."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from fastapi import Depends
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import (
    ConsentRecord,
    Conversation,
    Customer,
    CustomerInteraction,
    DocumentVersion,
    FileObject,
    Lead,
    Organization,
    RetentionPolicy,
    SupportTicket,
    Tagging,
)
from app.core.tenancy import TenantScopedRepository
from app.deps import get_db_session

ConsentType = Literal[
    "recording", "transcription", "ai_analysis", "cloud_processing", "follow_up"
]
LawfulBasis = Literal[
    "customer_affirmative", "contractual_notice", "uploader_attestation", "withdrawal"
]
ConversationChannel = Literal["upload", "live", "phone", "web"]


@dataclass(frozen=True, slots=True)
class CustomerRecord:
    """Domain projection of a tenant-scoped customer."""

    id: uuid.UUID
    org_id: uuid.UUID
    full_name: str
    email: str
    phone: str
    source: str
    owner_user_id: uuid.UUID | None
    preferences: dict[str, Any]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ConversationRecord:
    """Domain projection of a tenant-scoped conversation."""

    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    owner_user_id: uuid.UUID | None
    channel: str
    title: str
    language: str
    duration_seconds: int | None
    status: str
    audio_file_object_id: uuid.UUID | None
    handoff_required: bool
    handoff_reason: str
    handoff_assignee_id: uuid.UUID | None
    started_at: datetime
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ConsentRecordItem:
    """Immutable append-only consent grant or withdrawal row."""

    id: uuid.UUID
    org_id: uuid.UUID
    conversation_id: uuid.UUID
    customer_id: uuid.UUID | None
    consent_type: str
    granted: bool
    notice_version: str
    notice_text: str
    lawful_basis: str
    captured_by: uuid.UUID | None
    captured_at: datetime
    withdrawn_at: datetime | None


@dataclass(frozen=True, slots=True)
class RetentionBounds:
    """Active retention window settings for an organization."""

    transcript_days: int
    audit_days: int
    audio_retention_enabled: bool
    audio_days: int
    consent_notice: str


def _to_customer(row: Customer) -> CustomerRecord:
    return CustomerRecord(
        id=row.id,
        org_id=row.org_id,
        full_name=row.full_name,
        email=row.email,
        phone=row.phone,
        source=row.source,
        owner_user_id=row.owner_user_id,
        preferences=dict(row.preferences),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_conversation(row: Conversation) -> ConversationRecord:
    return ConversationRecord(
        id=row.id,
        org_id=row.org_id,
        customer_id=row.customer_id,
        branch_id=row.branch_id,
        owner_user_id=row.owner_user_id,
        channel=row.channel,
        title=row.title,
        language=row.language,
        duration_seconds=row.duration_seconds,
        status=row.status,
        audio_file_object_id=row.audio_file_object_id,
        handoff_required=bool(row.handoff_required),
        handoff_reason=row.handoff_reason,
        handoff_assignee_id=row.handoff_assignee_id,
        started_at=row.started_at,
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_consent(row: ConsentRecord) -> ConsentRecordItem:
    return ConsentRecordItem(
        id=row.id,
        org_id=row.org_id,
        conversation_id=row.conversation_id,
        customer_id=row.customer_id,
        consent_type=row.consent_type,
        granted=bool(row.granted),
        notice_version=row.notice_version,
        notice_text=row.notice_text,
        lawful_basis=row.lawful_basis,
        captured_by=row.captured_by,
        captured_at=row.captured_at,
        withdrawn_at=row.withdrawn_at,
    )


class ConsentRepository(Protocol):
    """Protocol for tenant-scoped customer, conversation, consent & deletion operations."""

    async def get_retention_bounds(self, org_id: uuid.UUID) -> RetentionBounds:
        """Read retention policy and consent notice text for org_id."""

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        now: datetime,
    ) -> CustomerRecord:
        """Persist a new tenant-scoped customer."""

    async def get_customer(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerRecord | None:
        """Fetch customer strictly within org_id."""

    async def create_conversation(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        owner_user_id: uuid.UUID | None,
        channel: str,
        title: str,
        language: str,
        expires_at: datetime | None,
        now: datetime,
    ) -> ConversationRecord:
        """Create a new tenant-scoped conversation."""

    async def get_conversation(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> ConversationRecord | None:
        """Fetch conversation strictly within org_id."""

    async def list_conversations(
        self,
        *,
        org_id: uuid.UUID,
        owner_user_id: uuid.UUID | None,
        status_filter: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ConversationRecord]:
        """List conversations within org_id, optionally filtered by owner, status, and title."""

    async def flag_handoff(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ConversationRecord | None:
        """Mark a conversation as requiring human handoff."""

    async def update_conversation_audio(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        audio_file_object_id: uuid.UUID | None,
        duration_seconds: int | None,
        status: str,
        now: datetime,
    ) -> ConversationRecord | None:
        """Attach or clear audio file reference and update status."""

    async def append_consent_record(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        consent_type: ConsentType,
        granted: bool,
        notice_version: str,
        notice_text: str,
        lawful_basis: LawfulBasis,
        captured_by: uuid.UUID | None,
        now: datetime,
        withdrawn_at: datetime | None,
    ) -> ConsentRecordItem:
        """Insert a new immutable consent grant or withdrawal record."""

    async def list_consent_history(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConsentRecordItem]:
        """Return chronological append-only consent records for a conversation."""

    async def delete_conversation_cascade(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> tuple[bool, list[str]]:
        """Delete conversation & cascading derived records; return deleted flag and blob keys."""

    async def delete_customer_cascade(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> tuple[bool, int, list[str]]:
        """Cascade-delete customer, linked conversations/derived rows, return blob storage keys."""

    async def purge_expired_data(
        self,
        *,
        org_id: uuid.UUID,
        now: datetime,
    ) -> tuple[int, int, list[str]]:
        """Delete expired conversations and expired audio file refs per RetentionPolicy."""

    async def commit(self) -> None:
        """Commit pending conversation, consent, deletion, and audit writes."""


class SqlConsentRepository:
    """PostgreSQL TenantScopedRepository-backed consent, conversation, and deletion store."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_retention_bounds(self, org_id: uuid.UUID) -> RetentionBounds:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(RetentionPolicy).where(RetentionPolicy.org_id == org_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return RetentionBounds(
                transcript_days=365,
                audit_days=730,
                audio_retention_enabled=False,
                audio_days=30,
                consent_notice=(
                    "This call may be transcribed to assist our team during your conversation. "
                    "No audio is retained unless explicitly enabled."
                ),
            )
        return RetentionBounds(
            transcript_days=int(row.transcript_days),
            audit_days=int(row.audit_days),
            audio_retention_enabled=bool(row.audio_retention_enabled),
            audio_days=int(row.audio_days),
            consent_notice=row.consent_notice,
        )

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        now: datetime,
    ) -> CustomerRecord:
        scoped = TenantScopedRepository[Customer](self._session, org_id)
        row = Customer(
            org_id=org_id,
            full_name=full_name,
            email=email,
            phone=phone,
            source=source,
            owner_user_id=owner_user_id,
            preferences={},
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_customer(row)

    async def get_customer(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerRecord | None:
        scoped = TenantScopedRepository[Customer](self._session, org_id)
        row = await scoped.get_scoped_by_id(Customer, customer_id)
        return _to_customer(row) if row is not None else None

    async def create_conversation(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        owner_user_id: uuid.UUID | None,
        channel: str,
        title: str,
        language: str,
        expires_at: datetime | None,
        now: datetime,
    ) -> ConversationRecord:
        scoped = TenantScopedRepository[Conversation](self._session, org_id)
        row = Conversation(
            org_id=org_id,
            customer_id=customer_id,
            branch_id=branch_id,
            owner_user_id=owner_user_id,
            channel=channel,
            title=title,
            language=language,
            status="created",
            started_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_conversation(row)

    async def get_conversation(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> ConversationRecord | None:
        scoped = TenantScopedRepository[Conversation](self._session, org_id)
        row = await scoped.get_scoped_by_id(Conversation, conversation_id)
        return _to_conversation(row) if row is not None else None

    async def list_conversations(
        self,
        *,
        org_id: uuid.UUID,
        owner_user_id: uuid.UUID | None,
        status_filter: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ConversationRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = select(Conversation).where(Conversation.org_id == org_id)
        if owner_user_id is not None:
            stmt = stmt.where(Conversation.owner_user_id == owner_user_id)
        if status_filter is not None and status_filter.strip():
            stmt = stmt.where(Conversation.status == status_filter.strip())
        if search is not None and search.strip():
            escaped = (
                search.strip()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            stmt = stmt.where(Conversation.title.ilike(f"%{escaped}%", escape="\\"))
        stmt = stmt.order_by(Conversation.created_at.desc()).offset(max(0, offset)).limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_conversation(r) for r in rows]

    async def flag_handoff(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ConversationRecord | None:
        await set_tenant_context(self._session, org_id)
        scoped = TenantScopedRepository[Conversation](self._session, org_id)
        row = await scoped.get_scoped_by_id(Conversation, conversation_id)
        if row is None:
            return None
        row.handoff_required = True
        row.handoff_reason = reason.strip()[:500]
        row.updated_at = now
        await self._session.flush()
        return _to_conversation(row)

    async def update_conversation_audio(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        audio_file_object_id: uuid.UUID | None,
        duration_seconds: int | None,
        status: str,
        now: datetime,
    ) -> ConversationRecord | None:
        scoped = TenantScopedRepository[Conversation](self._session, org_id)
        row = await scoped.get_scoped_by_id(Conversation, conversation_id)
        if row is None:
            return None
        row.audio_file_object_id = audio_file_object_id
        if duration_seconds is not None:
            row.duration_seconds = duration_seconds
        row.status = status
        row.updated_at = now
        await self._session.flush()
        return _to_conversation(row)

    async def append_consent_record(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        consent_type: ConsentType,
        granted: bool,
        notice_version: str,
        notice_text: str,
        lawful_basis: LawfulBasis,
        captured_by: uuid.UUID | None,
        now: datetime,
        withdrawn_at: datetime | None,
    ) -> ConsentRecordItem:
        scoped = TenantScopedRepository[ConsentRecord](self._session, org_id)
        row = ConsentRecord(
            org_id=org_id,
            conversation_id=conversation_id,
            customer_id=customer_id,
            consent_type=consent_type,
            granted=granted,
            notice_version=notice_version,
            notice_text=notice_text,
            lawful_basis=lawful_basis,
            captured_by=captured_by,
            captured_at=now,
            withdrawn_at=withdrawn_at,
        )
        await scoped.add_scoped(row)
        return _to_consent(row)

    async def list_consent_history(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConsentRecordItem]:
        scoped = TenantScopedRepository[ConsentRecord](self._session, org_id)
        rows = await scoped.list_scoped(
            ConsentRecord,
            ConsentRecord.conversation_id == conversation_id,
            order_by=ConsentRecord.captured_at.asc(),
            limit=200,
        )
        return [_to_consent(r) for r in rows]

    async def _collect_and_delete_file_objects(
        self, org_id: uuid.UUID, file_ids: list[uuid.UUID]
    ) -> list[str]:
        if not file_ids:
            return []
        await set_tenant_context(self._session, org_id)
        file_rows = (
            await self._session.execute(
                select(FileObject).where(
                    FileObject.org_id == org_id,
                    FileObject.id.in_(file_ids),
                )
            )
        ).scalars().all()
        keys = [f.storage_key for f in file_rows]
        if file_rows:
            target_ids = [f.id for f in file_rows]
            # Detach audio_file_object_id before deletion for defense-in-depth with composite FKs
            await self._session.execute(
                update(Conversation)
                .where(
                    Conversation.org_id == org_id,
                    Conversation.audio_file_object_id.in_(target_ids),
                )
                .values(audio_file_object_id=None)
            )
            await self._session.execute(
                delete(FileObject).where(
                    FileObject.org_id == org_id,
                    FileObject.id.in_(target_ids),
                )
            )
        return keys

    async def _detach_conversation_references(
        self, org_id: uuid.UUID, conv_ids: list[uuid.UUID]
    ) -> None:
        if not conv_ids:
            return
        await self._session.execute(
            update(Lead)
            .where(Lead.org_id == org_id, Lead.created_from_conversation.in_(conv_ids))
            .values(created_from_conversation=None)
        )
        await self._session.execute(
            update(CustomerInteraction)
            .where(
                CustomerInteraction.org_id == org_id,
                CustomerInteraction.conversation_id.in_(conv_ids),
            )
            .values(conversation_id=None)
        )
        await self._session.execute(
            update(SupportTicket)
            .where(
                SupportTicket.org_id == org_id,
                SupportTicket.conversation_id.in_(conv_ids),
            )
            .values(conversation_id=None)
        )
        await self._session.execute(
            delete(Tagging).where(
                Tagging.org_id == org_id,
                Tagging.entity_type == "conversation",
                Tagging.entity_id.in_(conv_ids),
            )
        )

    async def delete_conversation_cascade(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> tuple[bool, list[str]]:
        await set_tenant_context(self._session, org_id)
        conv = (
            await self._session.execute(
                select(Conversation).where(
                    Conversation.org_id == org_id,
                    Conversation.id == conversation_id,
                )
            )
        ).scalar_one_or_none()
        if conv is None:
            return False, []
        file_ids = [conv.audio_file_object_id] if conv.audio_file_object_id is not None else []
        await self._detach_conversation_references(org_id, [conversation_id])
        await self._session.execute(
            delete(Conversation).where(
                Conversation.org_id == org_id,
                Conversation.id == conversation_id,
            )
        )
        keys = await self._collect_and_delete_file_objects(org_id, file_ids)
        await self._session.flush()
        return True, keys

    async def delete_customer_cascade(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> tuple[bool, int, list[str]]:
        await set_tenant_context(self._session, org_id)
        cust = (
            await self._session.execute(
                select(Customer).where(
                    Customer.org_id == org_id,
                    Customer.id == customer_id,
                )
            )
        ).scalar_one_or_none()
        if cust is None:
            return False, 0, []
        convs = (
            await self._session.execute(
                select(Conversation).where(
                    Conversation.org_id == org_id,
                    Conversation.customer_id == customer_id,
                )
            )
        ).scalars().all()
        conv_ids = [c.id for c in convs]
        file_ids = [c.audio_file_object_id for c in convs if c.audio_file_object_id is not None]
        await self._detach_conversation_references(org_id, conv_ids)
        # Detach support tickets referencing the customer and delete polymorphic customer tags
        await self._session.execute(
            update(SupportTicket)
            .where(SupportTicket.org_id == org_id, SupportTicket.customer_id == customer_id)
            .values(customer_id=None)
        )
        await self._session.execute(
            delete(Tagging).where(
                Tagging.org_id == org_id,
                Tagging.entity_type == "customer",
                Tagging.entity_id == customer_id,
            )
        )
        await self._session.execute(
            delete(Customer).where(
                Customer.org_id == org_id,
                Customer.id == customer_id,
            )
        )
        keys = await self._collect_and_delete_file_objects(org_id, file_ids)
        await self._session.flush()
        return True, len(convs), keys

    async def purge_expired_data(
        self,
        *,
        org_id: uuid.UUID,
        now: datetime,
    ) -> tuple[int, int, list[str]]:
        await set_tenant_context(self._session, org_id)
        bounds = await self.get_retention_bounds(org_id)
        transcript_cutoff = now - timedelta(days=bounds.transcript_days)
        audio_cutoff = now - timedelta(days=bounds.audio_days)

        expired_convs = (
            await self._session.execute(
                select(Conversation).where(
                    Conversation.org_id == org_id,
                    (
                        (Conversation.expires_at.is_not(None) & (Conversation.expires_at <= now))
                        | (Conversation.created_at <= transcript_cutoff)
                    ),
                )
            )
        ).scalars().all()
        conv_ids = [c.id for c in expired_convs]
        file_ids = [
            c.audio_file_object_id for c in expired_convs if c.audio_file_object_id is not None
        ]

        if conv_ids:
            await self._detach_conversation_references(org_id, conv_ids)
            await self._session.execute(
                delete(Conversation).where(
                    Conversation.org_id == org_id,
                    Conversation.id.in_(conv_ids),
                )
            )

        # Purge ONLY expired audio/temporary file objects; NEVER purge Knowledge Base files.
        kb_file_ids_subq = select(DocumentVersion.file_object_id).where(
            DocumentVersion.org_id == org_id
        )
        expired_audio_files = (
            await self._session.execute(
                select(FileObject).where(
                    FileObject.org_id == org_id,
                    FileObject.id.notin_(kb_file_ids_subq),
                    (
                        (FileObject.expires_at.is_not(None) & (FileObject.expires_at <= now))
                        | (
                            FileObject.content_type.like("audio/%")
                            & (FileObject.created_at <= audio_cutoff)
                        )
                    ),
                )
            )
        ).scalars().all()
        audio_ids = list({*file_ids, *(f.id for f in expired_audio_files)})
        keys = await self._collect_and_delete_file_objects(org_id, audio_ids)
        await self._session.flush()
        return len(conv_ids), len(audio_ids), keys

    async def commit(self) -> None:
        """Commit active transaction for HTTP request durability."""
        await self._session.commit()


def get_consent_repository(
    session: AsyncSession = Depends(get_db_session),
) -> ConsentRepository:
    """Provide SQL-backed ConsentRepository scoped to active DB session."""
    return SqlConsentRepository(session)


async def list_active_organization_ids(session: AsyncSession) -> list[uuid.UUID]:
    """List active organization IDs for scheduled daily retention purges."""
    rows = (
        await session.execute(select(Organization.id).where(Organization.status == "active"))
    ).scalars().all()
    return list(rows)
