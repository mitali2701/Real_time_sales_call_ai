"""SQL and in-memory repositories for dashboard overview metrics (CNV-034)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import Conversation, FollowUpTask, Lead, SupportTicket
from app.crm.repository import InMemoryCrmRepository
from app.deps import get_db_session
from app.support.repository import InMemorySupportRepository


@dataclass(frozen=True, slots=True)
class SummaryCounts:
    conversations_count: int
    leads_count: int
    open_tasks_count: int
    overdue_tasks_count: int
    tickets_count: int
    leads_by_stage: dict[str, int]


class AnalyticsRepository(Protocol):
    """Contract for computing real dashboard summary counts."""

    async def get_summary_counts(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> SummaryCounts: ...


class SqlAnalyticsRepository:
    """PostgreSQL-backed analytics summary repository using SQL COUNT aggregates."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_summary_counts(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> SummaryCounts:
        await set_tenant_context(self.session, org_id)
        now = datetime.now(UTC)

        # Conversations count
        conv_stmt = select(func.count(Conversation.id)).where(Conversation.org_id == org_id)
        if role in {"sales", "support"}:
            conv_stmt = conv_stmt.where(Conversation.owner_user_id == user_id)
        if branch_id is not None:
            conv_stmt = conv_stmt.where(Conversation.branch_id == branch_id)
        if from_date is not None:
            conv_stmt = conv_stmt.where(Conversation.started_at >= from_date)
        if to_date is not None:
            conv_stmt = conv_stmt.where(Conversation.started_at <= to_date)
        conversations_count = int((await self.session.execute(conv_stmt)).scalar_one() or 0)

        # Leads count & stage breakdown (if branch_id is set, scope via linked conversation branch)
        lead_filters: list[Any] = [Lead.org_id == org_id]
        if role == "sales":
            lead_filters.append(Lead.assigned_to == user_id)
        if from_date is not None:
            lead_filters.append(Lead.created_at >= from_date)
        if to_date is not None:
            lead_filters.append(Lead.created_at <= to_date)

        stage_stmt = select(Lead.stage, func.count(Lead.id)).where(*lead_filters)
        if branch_id is not None:
            stage_stmt = stage_stmt.join(
                Conversation,
                (Conversation.org_id == Lead.org_id)
                & (Conversation.id == Lead.created_from_conversation),
            ).where(Conversation.branch_id == branch_id)
        stage_stmt = stage_stmt.group_by(Lead.stage)
        stage_rows = (await self.session.execute(stage_stmt)).all()
        leads_by_stage = {str(stage): int(cnt) for stage, cnt in stage_rows}
        leads_count = sum(leads_by_stage.values())

        # Follow-up tasks (open / in_progress, plus overdue subset)
        task_filters: list[Any] = [
            FollowUpTask.org_id == org_id,
            FollowUpTask.status.in_(["open", "in_progress"]),
        ]
        if role == "sales":
            task_filters.append(FollowUpTask.assigned_to == user_id)
        if from_date is not None:
            task_filters.append(FollowUpTask.created_at >= from_date)
        if to_date is not None:
            task_filters.append(FollowUpTask.created_at <= to_date)

        open_tasks_count = int(
            (await self.session.execute(select(func.count(FollowUpTask.id)).where(*task_filters)))
            .scalar_one()
            or 0
        )
        overdue_tasks_count = int(
            (
                await self.session.execute(
                    select(func.count(FollowUpTask.id)).where(
                        *task_filters,
                        FollowUpTask.due_at.is_not(None),
                        FollowUpTask.due_at < now,
                    )
                )
            ).scalar_one()
            or 0
        )

        # Active support tickets count (excludes resolved/closed)
        ticket_filters: list[Any] = [
            SupportTicket.org_id == org_id,
            SupportTicket.status.in_(["draft", "open", "in_progress"]),
        ]
        if role == "sales":
            ticket_filters.append(
                (SupportTicket.assigned_to == user_id) | (SupportTicket.created_by == user_id)
            )
        if from_date is not None:
            ticket_filters.append(SupportTicket.created_at >= from_date)
        if to_date is not None:
            ticket_filters.append(SupportTicket.created_at <= to_date)
        ticket_stmt = select(func.count(SupportTicket.id)).where(*ticket_filters)
        if branch_id is not None:
            ticket_stmt = ticket_stmt.join(
                Conversation,
                (Conversation.org_id == SupportTicket.org_id)
                & (Conversation.id == SupportTicket.conversation_id),
            ).where(Conversation.branch_id == branch_id)
        tickets_count = int((await self.session.execute(ticket_stmt)).scalar_one() or 0)

        return SummaryCounts(
            conversations_count=conversations_count,
            leads_count=leads_count,
            open_tasks_count=open_tasks_count,
            overdue_tasks_count=overdue_tasks_count,
            tickets_count=tickets_count,
            leads_by_stage=leads_by_stage,
        )


class InMemoryAnalyticsRepository:
    """In-memory analytics repository reading live state from consent and CRM doubles."""

    def __init__(
        self,
        *,
        consent_repo: Any,
        crm_repo: InMemoryCrmRepository,
        support_repo: InMemorySupportRepository | None = None,
    ) -> None:
        self._consent = consent_repo
        self._crm = crm_repo
        self._support = support_repo

    async def get_summary_counts(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> SummaryCounts:
        now = datetime.now(UTC)

        all_convs = await self._consent.list_conversations(
            org_id=org_id, owner_user_id=None, limit=1000, offset=0
        )
        convs = list(all_convs)
        if role in {"sales", "support"}:
            convs = [c for c in convs if c.owner_user_id == user_id]
        if branch_id is not None:
            convs = [c for c in convs if c.branch_id == branch_id]
        if from_date is not None:
            convs = [c for c in convs if c.started_at >= from_date]
        if to_date is not None:
            convs = [c for c in convs if c.started_at <= to_date]

        conv_by_id = {c.id: c for c in all_convs}

        leads = [lead for lead in self._crm.leads.values() if lead.org_id == org_id]
        if role == "sales":
            leads = [lead for lead in leads if lead.assigned_to == user_id]
        if from_date is not None:
            leads = [lead for lead in leads if lead.created_at >= from_date]
        if to_date is not None:
            leads = [lead for lead in leads if lead.created_at <= to_date]
        if branch_id is not None:
            leads = [
                lead
                for lead in leads
                if lead.created_from_conversation is not None
                and conv_by_id.get(lead.created_from_conversation) is not None
                and conv_by_id[lead.created_from_conversation].branch_id == branch_id
            ]

        leads_by_stage: dict[str, int] = {}
        for lead in leads:
            leads_by_stage[lead.stage] = leads_by_stage.get(lead.stage, 0) + 1

        tasks = [
            t
            for t in self._crm.tasks.values()
            if t.org_id == org_id and t.status in {"open", "in_progress"}
        ]
        if role == "sales":
            tasks = [t for t in tasks if t.assigned_to == user_id]
        if from_date is not None:
            tasks = [t for t in tasks if t.created_at >= from_date]
        if to_date is not None:
            tasks = [t for t in tasks if t.created_at <= to_date]

        overdue = sum(1 for t in tasks if t.due_at is not None and t.due_at < now)

        tickets_count = 0
        if self._support is not None:
            active_tickets = [
                t
                for t in self._support.tickets.values()
                if t.org_id == org_id and t.status in {"draft", "open", "in_progress"}
            ]
            if role == "sales":
                active_tickets = [
                    t
                    for t in active_tickets
                    if t.assigned_to == user_id or t.created_by == user_id
                ]
            if from_date is not None:
                active_tickets = [t for t in active_tickets if t.created_at >= from_date]
            if to_date is not None:
                active_tickets = [t for t in active_tickets if t.created_at <= to_date]
            if branch_id is not None:
                active_tickets = [
                    t
                    for t in active_tickets
                    if t.conversation_id is not None
                    and conv_by_id.get(t.conversation_id) is not None
                    and conv_by_id[t.conversation_id].branch_id == branch_id
                ]
            tickets_count = len(active_tickets)

        return SummaryCounts(
            conversations_count=len(convs),
            leads_count=len(leads),
            open_tasks_count=len(tasks),
            overdue_tasks_count=overdue,
            tickets_count=tickets_count,
            leads_by_stage=leads_by_stage,
        )


def get_analytics_repository(
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsRepository:
    """FastAPI dependency providing SQL analytics repository."""
    return SqlAnalyticsRepository(session)
