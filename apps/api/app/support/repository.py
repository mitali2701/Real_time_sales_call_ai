"""Tenant-isolated SQL and in-memory repositories for support tickets (CNV-036)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import SupportTicket
from app.deps import get_db_session

ACTIVE_TICKET_STATUSES: tuple[str, ...] = ("open", "in_progress")


@dataclass(frozen=True, slots=True)
class TicketRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    subject: str
    description: str
    status: str
    priority: str
    escalation_reason: str
    source: str
    assigned_to: uuid.UUID | None
    customer_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    created_by: uuid.UUID | None
    confirmed_by: uuid.UUID | None
    confirmed_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SupportRepository(Protocol):
    """Contract for tenant-scoped support ticket persistence."""

    async def list_tickets(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TicketRecord]: ...

    async def get_ticket(self, *, org_id: uuid.UUID, ticket_id: uuid.UUID) -> TicketRecord | None:
        ...

    async def create_ticket(
        self,
        *,
        org_id: uuid.UUID,
        subject: str,
        description: str,
        status: str,
        priority: str,
        escalation_reason: str,
        source: str,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> TicketRecord: ...

    async def update_ticket(
        self,
        *,
        org_id: uuid.UUID,
        ticket_id: uuid.UUID,
        fields: dict[str, Any],
        expected_status: str | None = None,
    ) -> TicketRecord | None: ...

    async def count_active(self, *, org_id: uuid.UUID, assigned_to: uuid.UUID | None) -> int: ...

    async def commit(self) -> None: ...


def _to_record(row: SupportTicket) -> TicketRecord:
    return TicketRecord(
        id=row.id,
        org_id=row.org_id,
        subject=row.subject,
        description=row.description,
        status=row.status,
        priority=row.priority,
        escalation_reason=row.escalation_reason,
        source=row.source,
        assigned_to=row.assigned_to,
        customer_id=row.customer_id,
        conversation_id=row.conversation_id,
        created_by=row.created_by,
        confirmed_by=row.confirmed_by,
        confirmed_at=row.confirmed_at,
        resolved_at=row.resolved_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _apply_resolution(
    current_status: str, current_resolved: datetime | None, fields: dict[str, Any]
) -> datetime | None:
    next_status = fields.get("status", current_status)
    if next_status in {"resolved", "closed"}:
        return current_resolved or datetime.now(UTC)
    return None


class SqlSupportRepository:
    """PostgreSQL support ticket repository; every statement binds app.org_id for RLS."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _bind(self, org_id: uuid.UUID) -> None:
        await set_tenant_context(self.session, org_id)

    async def list_tickets(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TicketRecord]:
        await self._bind(org_id)
        stmt = select(SupportTicket).where(SupportTicket.org_id == org_id)
        if status is not None:
            stmt = stmt.where(SupportTicket.status == status)
        if assigned_to is not None:
            stmt = stmt.where(SupportTicket.assigned_to == assigned_to)
        stmt = stmt.order_by(SupportTicket.created_at.desc()).limit(limit).offset(offset)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [_to_record(r) for r in rows]

    async def get_ticket(self, *, org_id: uuid.UUID, ticket_id: uuid.UUID) -> TicketRecord | None:
        await self._bind(org_id)
        row = (
            await self.session.execute(
                select(SupportTicket).where(
                    and_(SupportTicket.org_id == org_id, SupportTicket.id == ticket_id)
                )
            )
        ).scalar_one_or_none()
        return _to_record(row) if row is not None else None

    async def create_ticket(
        self,
        *,
        org_id: uuid.UUID,
        subject: str,
        description: str,
        status: str,
        priority: str,
        escalation_reason: str,
        source: str,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> TicketRecord:
        await self._bind(org_id)
        now = datetime.now(UTC)
        row = SupportTicket(
            id=uuid.uuid4(),
            org_id=org_id,
            subject=subject,
            description=description,
            status=status,
            priority=priority,
            escalation_reason=escalation_reason,
            source=source,
            assigned_to=assigned_to,
            customer_id=customer_id,
            conversation_id=conversation_id,
            created_by=created_by,
            confirmed_by=None,
            confirmed_at=None,
            resolved_at=None,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return _to_record(row)

    async def update_ticket(
        self,
        *,
        org_id: uuid.UUID,
        ticket_id: uuid.UUID,
        fields: dict[str, Any],
        expected_status: str | None = None,
    ) -> TicketRecord | None:
        await self._bind(org_id)
        stmt = (
            select(SupportTicket)
            .where(and_(SupportTicket.org_id == org_id, SupportTicket.id == ticket_id))
            .with_for_update()
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        if expected_status is not None and row.status != expected_status:
            return None
        resolved = _apply_resolution(row.status, row.resolved_at, fields)
        for key, value in fields.items():
            setattr(row, key, value)
        row.resolved_at = resolved
        row.updated_at = datetime.now(UTC)
        await self.session.flush()
        return _to_record(row)

    async def count_active(self, *, org_id: uuid.UUID, assigned_to: uuid.UUID | None) -> int:
        await self._bind(org_id)
        stmt = select(func.count(SupportTicket.id)).where(
            SupportTicket.org_id == org_id,
            SupportTicket.status.in_(ACTIVE_TICKET_STATUSES),
        )
        if assigned_to is not None:
            stmt = stmt.where(SupportTicket.assigned_to == assigned_to)
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def commit(self) -> None:
        """Persist buffered ticket, conversation-handoff and audit writes."""
        await self.session.commit()


@dataclass
class InMemorySupportRepository:
    """In-memory support repository for offline API tests."""

    tickets: dict[uuid.UUID, TicketRecord] = field(default_factory=dict)

    async def list_tickets(
        self,
        *,
        org_id: uuid.UUID,
        status: str | None = None,
        assigned_to: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TicketRecord]:
        items = [t for t in self.tickets.values() if t.org_id == org_id]
        if status is not None:
            items = [t for t in items if t.status == status]
        if assigned_to is not None:
            items = [t for t in items if t.assigned_to == assigned_to]
        items.sort(key=lambda t: t.created_at, reverse=True)
        return items[offset : offset + limit]

    async def get_ticket(self, *, org_id: uuid.UUID, ticket_id: uuid.UUID) -> TicketRecord | None:
        item = self.tickets.get(ticket_id)
        return item if item is not None and item.org_id == org_id else None

    async def create_ticket(
        self,
        *,
        org_id: uuid.UUID,
        subject: str,
        description: str,
        status: str,
        priority: str,
        escalation_reason: str,
        source: str,
        assigned_to: uuid.UUID | None,
        customer_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        created_by: uuid.UUID | None,
    ) -> TicketRecord:
        now = datetime.now(UTC)
        rec = TicketRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            subject=subject,
            description=description,
            status=status,
            priority=priority,
            escalation_reason=escalation_reason,
            source=source,
            assigned_to=assigned_to,
            customer_id=customer_id,
            conversation_id=conversation_id,
            created_by=created_by,
            confirmed_by=None,
            confirmed_at=None,
            resolved_at=None,
            created_at=now,
            updated_at=now,
        )
        self.tickets[rec.id] = rec
        return rec

    async def update_ticket(
        self,
        *,
        org_id: uuid.UUID,
        ticket_id: uuid.UUID,
        fields: dict[str, Any],
        expected_status: str | None = None,
    ) -> TicketRecord | None:
        existing = await self.get_ticket(org_id=org_id, ticket_id=ticket_id)
        if existing is None:
            return None
        if expected_status is not None and existing.status != expected_status:
            return None
        resolved = _apply_resolution(existing.status, existing.resolved_at, fields)
        updated = replace(existing, **fields, resolved_at=resolved, updated_at=datetime.now(UTC))
        self.tickets[ticket_id] = updated
        return updated

    async def count_active(self, *, org_id: uuid.UUID, assigned_to: uuid.UUID | None) -> int:
        return sum(
            1
            for t in self.tickets.values()
            if t.org_id == org_id
            and t.status in ACTIVE_TICKET_STATUSES
            and (assigned_to is None or t.assigned_to == assigned_to)
        )

    async def commit(self) -> None:
        return None


def get_support_repository(
    session: AsyncSession = Depends(get_db_session),
) -> SupportRepository:
    """FastAPI dependency providing the SQL support repository."""
    return SqlSupportRepository(session)
