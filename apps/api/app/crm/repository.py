"""Tenant-scoped CRM repositories for customers, leads, tasks, timeline, and tags (CNV-033)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import (
    Customer,
    CustomerInteraction,
    FollowUpTask,
    Lead,
    Tag,
    Tagging,
)
from app.deps import get_db_session

_PHONE_DIGIT_RE = re.compile(r"\D+")


def normalize_phone_digits(phone: str) -> str:
    """Normalize phone strings to digits for duplicate customer detection."""
    return _PHONE_DIGIT_RE.sub("", phone.strip())


def escape_like(value: str) -> str:
    """Escape SQL LIKE/ILIKE wildcard characters."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass(frozen=True, slots=True)
class CrmCustomerRecord:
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
class CrmLeadRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID
    title: str
    stage: str
    score: int
    source: str
    assigned_to: uuid.UUID | None
    interested_product_ids: list[str]
    created_from_conversation: uuid.UUID | None
    idempotency_key: str | None
    notes: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CrmInteractionRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID
    lead_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    ticket_id: uuid.UUID | None
    task_id: uuid.UUID | None
    interaction_type: str
    summary: str
    actor_user_id: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CrmTaskRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    title: str
    description: str
    status: str
    due_at: datetime | None
    assigned_to: uuid.UUID | None
    customer_id: uuid.UUID | None
    lead_id: uuid.UUID | None
    ticket_id: uuid.UUID | None
    created_by: uuid.UUID | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CrmTagRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    color: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CrmTaggingRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    tag_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    created_at: datetime


class DuplicateCustomerError(Exception):
    """Raised when an organization already has a customer with matching email or phone."""

    def __init__(self, existing: CrmCustomerRecord) -> None:
        super().__init__(f"Customer already exists with id={existing.id}")
        self.existing = existing


class CrmRepository(Protocol):
    """Persistence contract for CRM operations."""

    async def list_customers(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None = None,
        owner_user_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmCustomerRecord]: ...

    async def get_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> CrmCustomerRecord | None: ...

    async def get_customers_by_ids(
        self,
        *,
        org_id: uuid.UUID,
        customer_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, CrmCustomerRecord]: ...

    async def find_duplicate_customer(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        phone: str,
        exclude_customer_id: uuid.UUID | None = None,
    ) -> CrmCustomerRecord | None: ...

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        preferences: dict[str, Any],
    ) -> CrmCustomerRecord: ...

    async def update_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmCustomerRecord | None: ...

    async def list_leads(
        self,
        *,
        org_id: uuid.UUID,
        stage: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmLeadRecord]: ...

    async def get_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
    ) -> CrmLeadRecord | None: ...

    async def get_lead_by_idempotency_key(
        self,
        *,
        org_id: uuid.UUID,
        idempotency_key: str,
    ) -> CrmLeadRecord | None: ...

    async def create_lead(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        title: str,
        stage: str,
        score: int,
        source: str,
        assigned_to: uuid.UUID | None,
        interested_product_ids: list[str],
        created_from_conversation: uuid.UUID | None,
        idempotency_key: str | None,
        notes: str,
    ) -> CrmLeadRecord: ...

    async def update_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmLeadRecord | None: ...

    async def list_tasks(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmTaskRecord]: ...

    async def get_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> CrmTaskRecord | None: ...

    async def create_task(
        self,
        *,
        org_id: uuid.UUID,
        title: str,
        description: str,
        due_at: datetime | None,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        lead_id: uuid.UUID | None,
        ticket_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> CrmTaskRecord: ...

    async def update_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmTaskRecord | None: ...

    async def append_interaction(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        interaction_type: str,
        summary: str,
        actor_user_id: uuid.UUID | None,
        lead_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        ticket_id: uuid.UUID | None = None,
        task_id: uuid.UUID | None = None,
    ) -> CrmInteractionRecord: ...

    async def list_interactions(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        limit: int = 100,
    ) -> list[CrmInteractionRecord]: ...

    async def list_tags(self, *, org_id: uuid.UUID) -> list[CrmTagRecord]: ...

    async def create_tag(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        color: str,
    ) -> CrmTagRecord: ...

    async def attach_tag(
        self,
        *,
        org_id: uuid.UUID,
        tag_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> CrmTaggingRecord: ...

    async def list_entity_tags(
        self,
        *,
        org_id: uuid.UUID,
        entity_type: str,
        entity_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[CrmTagRecord]]: ...

    async def commit(self) -> None: ...


def _to_customer(row: Customer) -> CrmCustomerRecord:
    return CrmCustomerRecord(
        id=row.id,
        org_id=row.org_id,
        full_name=row.full_name,
        email=row.email,
        phone=row.phone,
        source=row.source,
        owner_user_id=row.owner_user_id,
        preferences=dict(row.preferences or {}),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_lead(row: Lead) -> CrmLeadRecord:
    return CrmLeadRecord(
        id=row.id,
        org_id=row.org_id,
        customer_id=row.customer_id,
        title=row.title,
        stage=row.stage,
        score=row.score,
        source=row.source,
        assigned_to=row.assigned_to,
        interested_product_ids=list(row.interested_product_ids or []),
        created_from_conversation=row.created_from_conversation,
        idempotency_key=row.idempotency_key,
        notes=row.notes,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_interaction(row: CustomerInteraction) -> CrmInteractionRecord:
    return CrmInteractionRecord(
        id=row.id,
        org_id=row.org_id,
        customer_id=row.customer_id,
        lead_id=row.lead_id,
        conversation_id=row.conversation_id,
        ticket_id=row.ticket_id,
        task_id=row.task_id,
        interaction_type=row.interaction_type,
        summary=row.summary,
        actor_user_id=row.actor_user_id,
        created_at=row.created_at,
    )


def _to_task(row: FollowUpTask) -> CrmTaskRecord:
    return CrmTaskRecord(
        id=row.id,
        org_id=row.org_id,
        title=row.title,
        description=row.description,
        status=row.status,
        due_at=row.due_at,
        assigned_to=row.assigned_to,
        customer_id=row.customer_id,
        lead_id=row.lead_id,
        ticket_id=row.ticket_id,
        created_by=row.created_by,
        completed_at=row.completed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_tag(row: Tag) -> CrmTagRecord:
    return CrmTagRecord(
        id=row.id,
        org_id=row.org_id,
        name=row.name,
        color=row.color,
        created_at=row.created_at,
    )


class SqlCrmRepository:
    """PostgreSQL-backed tenant-isolated CRM repository."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bind_tenant_context(self, org_id: uuid.UUID) -> None:
        """Bind transaction-local app.org_id before issuing tenant SQL statements."""
        await set_tenant_context(self.session, org_id)

    async def list_customers(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None = None,
        owner_user_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmCustomerRecord]:
        await self.bind_tenant_context(org_id)
        stmt = select(Customer).where(Customer.org_id == org_id)
        if owner_user_id is not None:
            stmt = stmt.where(Customer.owner_user_id == owner_user_id)
        if q and q.strip():
            pattern = f"%{escape_like(q.strip())}%"
            stmt = stmt.where(
                or_(
                    Customer.full_name.ilike(pattern, escape="\\"),
                    Customer.email.ilike(pattern, escape="\\"),
                    Customer.phone.ilike(pattern, escape="\\"),
                )
            )
        stmt = stmt.order_by(Customer.created_at.desc()).limit(limit).offset(offset)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [_to_customer(r) for r in rows]

    async def get_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> CrmCustomerRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(Customer).where(and_(Customer.org_id == org_id, Customer.id == customer_id))
            )
        ).scalar_one_or_none()
        return _to_customer(row) if row is not None else None

    async def get_customers_by_ids(
        self,
        *,
        org_id: uuid.UUID,
        customer_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, CrmCustomerRecord]:
        if not customer_ids:
            return {}
        await self.bind_tenant_context(org_id)
        rows = (
            await self.session.execute(
                select(Customer).where(
                    and_(Customer.org_id == org_id, Customer.id.in_(list(set(customer_ids))))
                )
            )
        ).scalars().all()
        return {r.id: _to_customer(r) for r in rows}

    async def find_duplicate_customer(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        phone: str,
        exclude_customer_id: uuid.UUID | None = None,
    ) -> CrmCustomerRecord | None:
        await self.bind_tenant_context(org_id)
        norm_email = email.strip().lower()
        norm_phone = normalize_phone_digits(phone)
        if not norm_email and not norm_phone:
            return None
        predicates: list[Any] = []
        if norm_email:
            predicates.append(func.lower(func.btrim(Customer.email)) == norm_email)
        if norm_phone:
            predicates.append(
                func.regexp_replace(Customer.phone, r"\D+", "", "g") == norm_phone
            )
        stmt = select(Customer).where(Customer.org_id == org_id, or_(*predicates))
        if exclude_customer_id is not None:
            stmt = stmt.where(Customer.id != exclude_customer_id)
        row = (await self.session.execute(stmt.limit(1))).scalar_one_or_none()
        return _to_customer(row) if row is not None else None

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        preferences: dict[str, Any],
    ) -> CrmCustomerRecord:
        await self.bind_tenant_context(org_id)
        dup = await self.find_duplicate_customer(org_id=org_id, email=email, phone=phone)
        if dup is not None:
            raise DuplicateCustomerError(dup)
        now = datetime.now(UTC)
        row = Customer(
            id=uuid.uuid4(),
            org_id=org_id,
            full_name=full_name,
            email=email.strip().lower(),
            phone=phone.strip(),
            source=source,
            owner_user_id=owner_user_id,
            preferences=dict(preferences),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return _to_customer(row)

    async def update_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmCustomerRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(Customer).where(and_(Customer.org_id == org_id, Customer.id == customer_id))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        next_email = fields.get("email", row.email)
        next_phone = fields.get("phone", row.phone)
        dup = await self.find_duplicate_customer(
            org_id=org_id,
            email=next_email,
            phone=next_phone,
            exclude_customer_id=customer_id,
        )
        if dup is not None:
            raise DuplicateCustomerError(dup)
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = datetime.now(UTC)
        await self.session.flush()
        return _to_customer(row)

    async def list_leads(
        self,
        *,
        org_id: uuid.UUID,
        stage: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmLeadRecord]:
        await self.bind_tenant_context(org_id)
        stmt = select(Lead).where(Lead.org_id == org_id)
        if stage is not None:
            stmt = stmt.where(Lead.stage == stage)
        if assigned_to is not None:
            stmt = stmt.where(Lead.assigned_to == assigned_to)
        if customer_id is not None:
            stmt = stmt.where(Lead.customer_id == customer_id)
        stmt = stmt.order_by(Lead.updated_at.desc()).limit(limit).offset(offset)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [_to_lead(r) for r in rows]

    async def get_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
    ) -> CrmLeadRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(Lead).where(and_(Lead.org_id == org_id, Lead.id == lead_id))
            )
        ).scalar_one_or_none()
        return _to_lead(row) if row is not None else None

    async def get_lead_by_idempotency_key(
        self,
        *,
        org_id: uuid.UUID,
        idempotency_key: str,
    ) -> CrmLeadRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(Lead).where(
                    and_(Lead.org_id == org_id, Lead.idempotency_key == idempotency_key)
                )
            )
        ).scalar_one_or_none()
        return _to_lead(row) if row is not None else None

    async def create_lead(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        title: str,
        stage: str,
        score: int,
        source: str,
        assigned_to: uuid.UUID | None,
        interested_product_ids: list[str],
        created_from_conversation: uuid.UUID | None,
        idempotency_key: str | None,
        notes: str,
    ) -> CrmLeadRecord:
        await self.bind_tenant_context(org_id)
        if idempotency_key:
            existing = await self.get_lead_by_idempotency_key(
                org_id=org_id, idempotency_key=idempotency_key
            )
            if existing is not None:
                return existing
        now = datetime.now(UTC)
        row = Lead(
            id=uuid.uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            title=title,
            stage=stage,
            score=score,
            source=source,
            assigned_to=assigned_to,
            interested_product_ids=list(interested_product_ids),
            created_from_conversation=created_from_conversation,
            idempotency_key=idempotency_key,
            notes=notes,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
        except IntegrityError:
            if idempotency_key:
                existing = await self.get_lead_by_idempotency_key(
                    org_id=org_id, idempotency_key=idempotency_key
                )
                if existing is not None:
                    return existing
            raise
        return _to_lead(row)

    async def update_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmLeadRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(Lead).where(and_(Lead.org_id == org_id, Lead.id == lead_id))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = datetime.now(UTC)
        await self.session.flush()
        return _to_lead(row)

    async def list_tasks(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmTaskRecord]:
        await self.bind_tenant_context(org_id)
        stmt = select(FollowUpTask).where(FollowUpTask.org_id == org_id)
        if status is not None:
            stmt = stmt.where(FollowUpTask.status == status)
        if assigned_to is not None:
            stmt = stmt.where(FollowUpTask.assigned_to == assigned_to)
        if customer_id is not None:
            stmt = stmt.where(FollowUpTask.customer_id == customer_id)
        if lead_id is not None:
            stmt = stmt.where(FollowUpTask.lead_id == lead_id)
        stmt = stmt.order_by(FollowUpTask.due_at.asc().nulls_last(), FollowUpTask.created_at.desc())
        stmt = stmt.limit(limit).offset(offset)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [_to_task(r) for r in rows]

    async def get_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> CrmTaskRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(FollowUpTask).where(
                    and_(FollowUpTask.org_id == org_id, FollowUpTask.id == task_id)
                )
            )
        ).scalar_one_or_none()
        return _to_task(row) if row is not None else None

    async def create_task(
        self,
        *,
        org_id: uuid.UUID,
        title: str,
        description: str,
        due_at: datetime | None,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        lead_id: uuid.UUID | None,
        ticket_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> CrmTaskRecord:
        await self.bind_tenant_context(org_id)
        now = datetime.now(UTC)
        row = FollowUpTask(
            id=uuid.uuid4(),
            org_id=org_id,
            title=title,
            description=description,
            status="open",
            due_at=due_at,
            assigned_to=assigned_to,
            customer_id=customer_id,
            lead_id=lead_id,
            ticket_id=ticket_id,
            created_by=created_by,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return _to_task(row)

    async def update_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmTaskRecord | None:
        await self.bind_tenant_context(org_id)
        row = (
            await self.session.execute(
                select(FollowUpTask).where(
                    and_(FollowUpTask.org_id == org_id, FollowUpTask.id == task_id)
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        if fields.get("status") == "completed" and row.completed_at is None:
            row.completed_at = datetime.now(UTC)
        elif fields.get("status") in {"open", "in_progress"}:
            row.completed_at = None
        row.updated_at = datetime.now(UTC)
        await self.session.flush()
        return _to_task(row)

    async def append_interaction(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        interaction_type: str,
        summary: str,
        actor_user_id: uuid.UUID | None,
        lead_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        ticket_id: uuid.UUID | None = None,
        task_id: uuid.UUID | None = None,
    ) -> CrmInteractionRecord:
        await self.bind_tenant_context(org_id)
        row = CustomerInteraction(
            id=uuid.uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            lead_id=lead_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
            task_id=task_id,
            interaction_type=interaction_type,
            summary=summary[:500],
            actor_user_id=actor_user_id,
            created_at=datetime.now(UTC),
        )
        self.session.add(row)
        await self.session.flush()
        return _to_interaction(row)

    async def list_interactions(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        limit: int = 100,
    ) -> list[CrmInteractionRecord]:
        await self.bind_tenant_context(org_id)
        rows = (
            (
                await self.session.execute(
                    select(CustomerInteraction)
                    .where(
                        and_(
                            CustomerInteraction.org_id == org_id,
                            CustomerInteraction.customer_id == customer_id,
                        )
                    )
                    .order_by(CustomerInteraction.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [_to_interaction(r) for r in rows]

    async def list_tags(self, *, org_id: uuid.UUID) -> list[CrmTagRecord]:
        await self.bind_tenant_context(org_id)
        rows = (
            (
                await self.session.execute(
                    select(Tag).where(Tag.org_id == org_id).order_by(Tag.name.asc())
                )
            )
            .scalars()
            .all()
        )
        return [_to_tag(r) for r in rows]

    async def create_tag(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        color: str,
    ) -> CrmTagRecord:
        await self.bind_tenant_context(org_id)
        existing = (
            await self.session.execute(
                select(Tag).where(and_(Tag.org_id == org_id, Tag.name == name))
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _to_tag(existing)
        row = Tag(
            id=uuid.uuid4(),
            org_id=org_id,
            name=name,
            color=color,
            created_at=datetime.now(UTC),
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
        except IntegrityError:
            concurrent = (
                await self.session.execute(
                    select(Tag).where(and_(Tag.org_id == org_id, Tag.name == name))
                )
            ).scalar_one_or_none()
            if concurrent is not None:
                return _to_tag(concurrent)
            raise
        return _to_tag(row)

    async def attach_tag(
        self,
        *,
        org_id: uuid.UUID,
        tag_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> CrmTaggingRecord:
        await self.bind_tenant_context(org_id)
        existing = (
            await self.session.execute(
                select(Tagging).where(
                    and_(
                        Tagging.org_id == org_id,
                        Tagging.tag_id == tag_id,
                        Tagging.entity_type == entity_type,
                        Tagging.entity_id == entity_id,
                    )
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return CrmTaggingRecord(
                id=existing.id,
                org_id=existing.org_id,
                tag_id=existing.tag_id,
                entity_type=existing.entity_type,
                entity_id=existing.entity_id,
                created_at=existing.created_at,
            )
        row = Tagging(
            id=uuid.uuid4(),
            org_id=org_id,
            tag_id=tag_id,
            entity_type=entity_type,
            entity_id=entity_id,
            created_at=datetime.now(UTC),
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
        except IntegrityError:
            concurrent = (
                await self.session.execute(
                    select(Tagging).where(
                        and_(
                            Tagging.org_id == org_id,
                            Tagging.tag_id == tag_id,
                            Tagging.entity_type == entity_type,
                            Tagging.entity_id == entity_id,
                        )
                    )
                )
            ).scalar_one_or_none()
            if concurrent is not None:
                return CrmTaggingRecord(
                    id=concurrent.id,
                    org_id=concurrent.org_id,
                    tag_id=concurrent.tag_id,
                    entity_type=concurrent.entity_type,
                    entity_id=concurrent.entity_id,
                    created_at=concurrent.created_at,
                )
            raise
        return CrmTaggingRecord(
            id=row.id,
            org_id=row.org_id,
            tag_id=row.tag_id,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            created_at=row.created_at,
        )

    async def list_entity_tags(
        self,
        *,
        org_id: uuid.UUID,
        entity_type: str,
        entity_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[CrmTagRecord]]:
        await self.bind_tenant_context(org_id)
        if not entity_ids:
            return {}
        rows = (
            await self.session.execute(
                select(Tagging.entity_id, Tag)
                .join(Tag, and_(Tag.org_id == Tagging.org_id, Tag.id == Tagging.tag_id))
                .where(
                    and_(
                        Tagging.org_id == org_id,
                        Tagging.entity_type == entity_type,
                        Tagging.entity_id.in_(entity_ids),
                    )
                )
            )
        ).all()
        result: dict[uuid.UUID, list[CrmTagRecord]] = {}
        for eid, tag_row in rows:
            result.setdefault(eid, []).append(_to_tag(tag_row))
        return result

    async def commit(self) -> None:
        """Persist buffered CRM and audit writes in the active SQLAlchemy session."""
        await self.session.commit()


@dataclass
class InMemoryCrmRepository:
    """In-memory CRM repository for offline API and unit tests."""

    customers: dict[uuid.UUID, CrmCustomerRecord] = field(default_factory=dict)
    leads: dict[uuid.UUID, CrmLeadRecord] = field(default_factory=dict)
    interactions: list[CrmInteractionRecord] = field(default_factory=list)
    tasks: dict[uuid.UUID, CrmTaskRecord] = field(default_factory=dict)
    tags: dict[uuid.UUID, CrmTagRecord] = field(default_factory=dict)
    taggings: list[CrmTaggingRecord] = field(default_factory=list)

    async def list_customers(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None = None,
        owner_user_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmCustomerRecord]:
        items = [c for c in self.customers.values() if c.org_id == org_id]
        if owner_user_id is not None:
            items = [c for c in items if c.owner_user_id == owner_user_id]
        if q and q.strip():
            needle = q.strip().lower()
            items = [
                c
                for c in items
                if needle in c.full_name.lower()
                or needle in c.email.lower()
                or needle in c.phone.lower()
            ]
        items.sort(key=lambda c: c.created_at, reverse=True)
        return items[offset : offset + limit]

    async def get_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> CrmCustomerRecord | None:
        item = self.customers.get(customer_id)
        return item if item is not None and item.org_id == org_id else None

    async def get_customers_by_ids(
        self,
        *,
        org_id: uuid.UUID,
        customer_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, CrmCustomerRecord]:
        out: dict[uuid.UUID, CrmCustomerRecord] = {}
        for cid in customer_ids:
            item = self.customers.get(cid)
            if item is not None and item.org_id == org_id:
                out[cid] = item
        return out

    async def find_duplicate_customer(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        phone: str,
        exclude_customer_id: uuid.UUID | None = None,
    ) -> CrmCustomerRecord | None:
        norm_email = email.strip().lower()
        norm_phone = normalize_phone_digits(phone)
        if not norm_email and not norm_phone:
            return None
        for item in self.customers.values():
            if item.org_id != org_id or item.id == exclude_customer_id:
                continue
            if norm_email and item.email.strip().lower() == norm_email:
                return item
            if norm_phone and normalize_phone_digits(item.phone) == norm_phone:
                return item
        return None

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        preferences: dict[str, Any],
    ) -> CrmCustomerRecord:
        dup = await self.find_duplicate_customer(org_id=org_id, email=email, phone=phone)
        if dup is not None:
            raise DuplicateCustomerError(dup)
        now = datetime.now(UTC)
        rec = CrmCustomerRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            full_name=full_name,
            email=email.strip().lower(),
            phone=phone.strip(),
            source=source,
            owner_user_id=owner_user_id,
            preferences=dict(preferences),
            created_at=now,
            updated_at=now,
        )
        self.customers[rec.id] = rec
        return rec

    async def update_customer(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmCustomerRecord | None:
        existing = await self.get_customer(org_id=org_id, customer_id=customer_id)
        if existing is None:
            return None
        next_email = fields.get("email", existing.email)
        next_phone = fields.get("phone", existing.phone)
        dup = await self.find_duplicate_customer(
            org_id=org_id,
            email=next_email,
            phone=next_phone,
            exclude_customer_id=customer_id,
        )
        if dup is not None:
            raise DuplicateCustomerError(dup)
        updated = replace(existing, **fields, updated_at=datetime.now(UTC))
        self.customers[customer_id] = updated
        return updated

    async def list_leads(
        self,
        *,
        org_id: uuid.UUID,
        stage: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmLeadRecord]:
        items = [lead for lead in self.leads.values() if lead.org_id == org_id]
        if stage is not None:
            items = [lead for lead in items if lead.stage == stage]
        if assigned_to is not None:
            items = [lead for lead in items if lead.assigned_to == assigned_to]
        if customer_id is not None:
            items = [lead for lead in items if lead.customer_id == customer_id]
        items.sort(key=lambda lead: lead.updated_at, reverse=True)
        return items[offset : offset + limit]

    async def get_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
    ) -> CrmLeadRecord | None:
        item = self.leads.get(lead_id)
        return item if item is not None and item.org_id == org_id else None

    async def get_lead_by_idempotency_key(
        self,
        *,
        org_id: uuid.UUID,
        idempotency_key: str,
    ) -> CrmLeadRecord | None:
        for item in self.leads.values():
            if item.org_id == org_id and item.idempotency_key == idempotency_key:
                return item
        return None

    async def create_lead(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        title: str,
        stage: str,
        score: int,
        source: str,
        assigned_to: uuid.UUID | None,
        interested_product_ids: list[str],
        created_from_conversation: uuid.UUID | None,
        idempotency_key: str | None,
        notes: str,
    ) -> CrmLeadRecord:
        if idempotency_key:
            existing = await self.get_lead_by_idempotency_key(
                org_id=org_id, idempotency_key=idempotency_key
            )
            if existing is not None:
                return existing
        now = datetime.now(UTC)
        rec = CrmLeadRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            title=title,
            stage=stage,
            score=score,
            source=source,
            assigned_to=assigned_to,
            interested_product_ids=list(interested_product_ids),
            created_from_conversation=created_from_conversation,
            idempotency_key=idempotency_key,
            notes=notes,
            created_at=now,
            updated_at=now,
        )
        self.leads[rec.id] = rec
        return rec

    async def update_lead(
        self,
        *,
        org_id: uuid.UUID,
        lead_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmLeadRecord | None:
        existing = await self.get_lead(org_id=org_id, lead_id=lead_id)
        if existing is None:
            return None
        updated = replace(existing, **fields, updated_at=datetime.now(UTC))
        self.leads[lead_id] = updated
        return updated

    async def list_tasks(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CrmTaskRecord]:
        items = [t for t in self.tasks.values() if t.org_id == org_id]
        if status is not None:
            items = [t for t in items if t.status == status]
        if assigned_to is not None:
            items = [t for t in items if t.assigned_to == assigned_to]
        if customer_id is not None:
            items = [t for t in items if t.customer_id == customer_id]
        if lead_id is not None:
            items = [t for t in items if t.lead_id == lead_id]
        items.sort(key=lambda t: (t.due_at or datetime.max.replace(tzinfo=UTC), t.created_at))
        return items[offset : offset + limit]

    async def get_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> CrmTaskRecord | None:
        item = self.tasks.get(task_id)
        return item if item is not None and item.org_id == org_id else None

    async def create_task(
        self,
        *,
        org_id: uuid.UUID,
        title: str,
        description: str,
        due_at: datetime | None,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        lead_id: uuid.UUID | None,
        ticket_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> CrmTaskRecord:
        now = datetime.now(UTC)
        rec = CrmTaskRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            title=title,
            description=description,
            status="open",
            due_at=due_at,
            assigned_to=assigned_to,
            customer_id=customer_id,
            lead_id=lead_id,
            ticket_id=ticket_id,
            created_by=created_by,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        self.tasks[rec.id] = rec
        return rec

    async def update_task(
        self,
        *,
        org_id: uuid.UUID,
        task_id: uuid.UUID,
        fields: dict[str, Any],
    ) -> CrmTaskRecord | None:
        existing = await self.get_task(org_id=org_id, task_id=task_id)
        if existing is None:
            return None
        next_completed = existing.completed_at
        if fields.get("status") == "completed" and next_completed is None:
            next_completed = datetime.now(UTC)
        elif fields.get("status") in {"open", "in_progress"}:
            next_completed = None
        updated = replace(
            existing,
            **fields,
            completed_at=next_completed,
            updated_at=datetime.now(UTC),
        )
        self.tasks[task_id] = updated
        return updated

    async def append_interaction(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        interaction_type: str,
        summary: str,
        actor_user_id: uuid.UUID | None,
        lead_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        ticket_id: uuid.UUID | None = None,
        task_id: uuid.UUID | None = None,
    ) -> CrmInteractionRecord:
        rec = CrmInteractionRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            lead_id=lead_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
            task_id=task_id,
            interaction_type=interaction_type,
            summary=summary[:500],
            actor_user_id=actor_user_id,
            created_at=datetime.now(UTC),
        )
        self.interactions.append(rec)
        return rec

    async def list_interactions(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID,
        limit: int = 100,
    ) -> list[CrmInteractionRecord]:
        items = [
            i for i in self.interactions if i.org_id == org_id and i.customer_id == customer_id
        ]
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items[:limit]

    async def list_tags(self, *, org_id: uuid.UUID) -> list[CrmTagRecord]:
        items = [t for t in self.tags.values() if t.org_id == org_id]
        items.sort(key=lambda t: t.name.lower())
        return items

    async def create_tag(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        color: str,
    ) -> CrmTagRecord:
        for t in self.tags.values():
            if t.org_id == org_id and t.name == name:
                return t
        rec = CrmTagRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            name=name,
            color=color,
            created_at=datetime.now(UTC),
        )
        self.tags[rec.id] = rec
        return rec

    async def attach_tag(
        self,
        *,
        org_id: uuid.UUID,
        tag_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> CrmTaggingRecord:
        for tg in self.taggings:
            if (
                tg.org_id == org_id
                and tg.tag_id == tag_id
                and tg.entity_type == entity_type
                and tg.entity_id == entity_id
            ):
                return tg
        rec = CrmTaggingRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            tag_id=tag_id,
            entity_type=entity_type,
            entity_id=entity_id,
            created_at=datetime.now(UTC),
        )
        self.taggings.append(rec)
        return rec

    async def list_entity_tags(
        self,
        *,
        org_id: uuid.UUID,
        entity_type: str,
        entity_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[CrmTagRecord]]:
        id_set = set(entity_ids)
        result: dict[uuid.UUID, list[CrmTagRecord]] = {}
        for tg in self.taggings:
            if tg.org_id == org_id and tg.entity_type == entity_type and tg.entity_id in id_set:
                tag = self.tags.get(tg.tag_id)
                if tag is not None:
                    result.setdefault(tg.entity_id, []).append(tag)
        return result

    async def commit(self) -> None:
        """No-op commit for in-memory repository."""
        return None


def get_crm_repository(
    session: AsyncSession = Depends(get_db_session),
) -> CrmRepository:
    """FastAPI dependency providing the SQL CRM repository."""
    return SqlCrmRepository(session)
