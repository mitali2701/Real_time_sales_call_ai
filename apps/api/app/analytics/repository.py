"""SQL and in-memory repositories for dashboard overview metrics, breakdowns & exports."""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.schemas import AnalyticsMetric
from app.core.db import set_tenant_context
from app.core.models import (
    Conversation,
    ConversationAnalysis,
    FollowUpTask,
    Lead,
    Product,
    SupportTicket,
)
from app.crm.repository import InMemoryCrmRepository
from app.deps import get_db_session
from app.support.repository import InMemorySupportRepository

_CSV_RISKY_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> str:
    """Prefix spreadsheet-formula triggers to prevent CSV formula injection (Section 12)."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip()
    while stripped and (ord(stripped[0]) <= 32 or stripped[0].isspace()):
        stripped = stripped[1:]
    if text[0] in _CSV_RISKY_PREFIXES or stripped.startswith(_CSV_RISKY_PREFIXES):
        return f"'{text}"
    return text


def build_safe_csv(*, headers: list[str], rows: list[list[Any]]) -> bytes:
    """Render RFC 4180 UTF-8 CSV bytes with every header and cell neutralized against formulas."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return buf.getvalue().encode("utf-8")


@dataclass(frozen=True, slots=True)
class SummaryCounts:
    conversations_count: int
    leads_count: int
    open_tasks_count: int
    overdue_tasks_count: int
    tickets_count: int
    leads_by_stage: dict[str, int]


@dataclass(frozen=True, slots=True)
class MetricSeriesData:
    total: int
    series: list[tuple[str, int]]
    breakdown: list[tuple[str, str, int]]


@dataclass(frozen=True, slots=True)
class ExportDataset:
    headers: list[str]
    rows: list[list[Any]]


class AnalyticsRepository(Protocol):
    """Contract for computing real dashboard summary counts, breakdowns, and exports."""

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

    async def get_metric_series(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> MetricSeriesData: ...

    async def get_export_dataset(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> ExportDataset: ...

    async def commit(self) -> None: ...


def _to_utc_day(dt: datetime) -> str:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).strftime("%Y-%m-%d")
    return dt.astimezone(UTC).strftime("%Y-%m-%d")


def _extract_product_mentions(
    *,
    entities_json: dict[str, Any],
    products_by_id: dict[str, tuple[str, str]],
    products_by_sku: dict[str, tuple[str, str, str]],
    products_by_name: dict[str, tuple[str, str, str]],
) -> list[tuple[str, str]]:
    """Extract matched `(key, label)` product references from analysis entity dicts."""
    found: list[tuple[str, str]] = []
    matched_raw = entities_json.get("matched_products")
    if isinstance(matched_raw, list):
        for item in matched_raw:
            if isinstance(item, dict):
                pid = str(item.get("id") or item.get("product_id") or "").strip()
                sku = str(item.get("sku") or "").strip().lower()
                name = str(item.get("name") or "").strip()
                if pid and pid in products_by_id:
                    found.append((pid, products_by_id[pid][1]))
                elif sku and sku in products_by_sku:
                    p_id, _, p_name = products_by_sku[sku]
                    found.append((p_id, p_name))
                elif name:
                    key = name.lower()
                    if key in products_by_name:
                        p_id, _, p_name = products_by_name[key]
                        found.append((p_id, p_name))
                    else:
                        found.append((key, name))
            elif isinstance(item, str) and item.strip():
                text_val = item.strip()
                if text_val in products_by_id:
                    found.append((text_val, products_by_id[text_val][1]))
                elif text_val.lower() in products_by_sku:
                    p_id, _, p_name = products_by_sku[text_val.lower()]
                    found.append((p_id, p_name))
                else:
                    found.append((text_val.lower(), text_val))

    for field_key in ("product_id", "sku", "product", "product_name", "model"):
        raw = entities_json.get(field_key)
        candidates = raw if isinstance(raw, list) else [raw]
        for item in candidates:
            if not isinstance(item, str) or not item.strip():
                continue
            val = item.strip()
            if val in products_by_id:
                found.append((val, products_by_id[val][1]))
            elif val.lower() in products_by_sku:
                p_id, _, p_name = products_by_sku[val.lower()]
                found.append((p_id, p_name))
            elif val.lower() in products_by_name:
                p_id, _, p_name = products_by_name[val.lower()]
                found.append((p_id, p_name))
            elif field_key == "product":
                found.append((val.lower(), val))
    return found


class SqlAnalyticsRepository:
    """PostgreSQL-backed analytics repository using SQL aggregates & RLS."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def commit(self) -> None:
        await self.session.commit()

    def _conv_filters(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> list[Any]:
        filters: list[Any] = [Conversation.org_id == org_id]
        if role in {"sales", "support"}:
            filters.append(Conversation.owner_user_id == user_id)
        if branch_id is not None:
            filters.append(Conversation.branch_id == branch_id)
        if from_date is not None:
            filters.append(Conversation.started_at >= from_date)
        if to_date is not None:
            filters.append(Conversation.started_at <= to_date)
        return filters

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

        conv_filters = self._conv_filters(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        conv_stmt = select(func.count(Conversation.id)).where(*conv_filters)
        conversations_count = int((await self.session.execute(conv_stmt)).scalar_one() or 0)

        lead_filters: list[Any] = [Lead.org_id == org_id]
        if role in {"sales", "support"}:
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

        task_filters: list[Any] = [
            FollowUpTask.org_id == org_id,
            FollowUpTask.status.in_(["open", "in_progress"]),
        ]
        if role in {"sales", "support"}:
            task_filters.append(FollowUpTask.assigned_to == user_id)
        if from_date is not None:
            task_filters.append(FollowUpTask.created_at >= from_date)
        if to_date is not None:
            task_filters.append(FollowUpTask.created_at <= to_date)

        open_tasks_stmt = select(func.count(FollowUpTask.id)).where(*task_filters)
        overdue_tasks_stmt = select(func.count(FollowUpTask.id)).where(
            *task_filters,
            FollowUpTask.due_at.is_not(None),
            FollowUpTask.due_at < now,
        )
        if branch_id is not None:
            open_tasks_stmt = (
                open_tasks_stmt.join(
                    Lead,
                    (Lead.org_id == FollowUpTask.org_id) & (Lead.id == FollowUpTask.lead_id),
                )
                .join(
                    Conversation,
                    (Conversation.org_id == Lead.org_id)
                    & (Conversation.id == Lead.created_from_conversation),
                )
                .where(Conversation.branch_id == branch_id)
            )
            overdue_tasks_stmt = (
                overdue_tasks_stmt.join(
                    Lead,
                    (Lead.org_id == FollowUpTask.org_id) & (Lead.id == FollowUpTask.lead_id),
                )
                .join(
                    Conversation,
                    (Conversation.org_id == Lead.org_id)
                    & (Conversation.id == Lead.created_from_conversation),
                )
                .where(Conversation.branch_id == branch_id)
            )

        open_tasks_count = int((await self.session.execute(open_tasks_stmt)).scalar_one() or 0)
        overdue_tasks_count = int(
            (await self.session.execute(overdue_tasks_stmt)).scalar_one() or 0
        )

        ticket_filters: list[Any] = [
            SupportTicket.org_id == org_id,
            SupportTicket.status.in_(["draft", "open", "in_progress"]),
        ]
        if role in {"sales", "support"}:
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

    async def _fetch_permitted_conversations(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> list[Conversation]:
        filters = self._conv_filters(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        stmt = select(Conversation).where(*filters).order_by(Conversation.started_at.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def _fetch_permitted_leads(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> list[Lead]:
        lead_filters: list[Any] = [Lead.org_id == org_id]
        if role in {"sales", "support"}:
            lead_filters.append(Lead.assigned_to == user_id)
        if from_date is not None:
            lead_filters.append(Lead.created_at >= from_date)
        if to_date is not None:
            lead_filters.append(Lead.created_at <= to_date)
        stmt = select(Lead).where(*lead_filters).order_by(Lead.created_at.asc())
        if branch_id is not None:
            stmt = stmt.join(
                Conversation,
                (Conversation.org_id == Lead.org_id)
                & (Conversation.id == Lead.created_from_conversation),
            ).where(Conversation.branch_id == branch_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def _fetch_permitted_tickets(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> list[SupportTicket]:
        filters: list[Any] = [SupportTicket.org_id == org_id]
        if role in {"sales", "support"}:
            filters.append(
                (SupportTicket.assigned_to == user_id) | (SupportTicket.created_by == user_id)
            )
        if from_date is not None:
            filters.append(SupportTicket.created_at >= from_date)
        if to_date is not None:
            filters.append(SupportTicket.created_at <= to_date)
        stmt = select(SupportTicket).where(*filters).order_by(SupportTicket.created_at.asc())
        if branch_id is not None:
            stmt = stmt.join(
                Conversation,
                (Conversation.org_id == SupportTicket.org_id)
                & (Conversation.id == SupportTicket.conversation_id),
            ).where(Conversation.branch_id == branch_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def _fetch_permitted_analyses(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> list[ConversationAnalysis]:
        conv_filters = self._conv_filters(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        stmt = (
            select(ConversationAnalysis)
            .join(
                Conversation,
                (Conversation.org_id == ConversationAnalysis.org_id)
                & (Conversation.id == ConversationAnalysis.conversation_id),
            )
            .where(*conv_filters, ConversationAnalysis.org_id == org_id)
            .order_by(ConversationAnalysis.created_at.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_metric_series(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> MetricSeriesData:
        await set_tenant_context(self.session, org_id)
        series_counts: Counter[str] = Counter()
        breakdown_counts: Counter[str] = Counter()
        labels: dict[str, str] = {}

        if metric == "conversations":
            rows = await self._fetch_permitted_conversations(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            for row in rows:
                series_counts[_to_utc_day(row.started_at)] += 1
                breakdown_counts[row.channel] += 1
                labels[row.channel] = row.channel.replace("_", " ").title()
            total = len(rows)
        elif metric == "leads":
            lead_rows = await self._fetch_permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            for lead in lead_rows:
                series_counts[_to_utc_day(lead.created_at)] += 1
                breakdown_counts[lead.stage] += 1
                labels[lead.stage] = lead.stage.replace("_", " ").title()
            total = len(lead_rows)
        elif metric == "tickets":
            ticket_rows = await self._fetch_permitted_tickets(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            for tkt in ticket_rows:
                series_counts[_to_utc_day(tkt.created_at)] += 1
                breakdown_counts[tkt.status] += 1
                labels[tkt.status] = tkt.status.replace("_", " ").title()
            total = len(ticket_rows)
        elif metric == "intents":
            analyses = await self._fetch_permitted_analyses(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            for analysis in analyses:
                series_counts[_to_utc_day(analysis.created_at)] += 1
                intent_key = analysis.intent.strip() or "unknown"
                breakdown_counts[intent_key] += 1
                labels[intent_key] = intent_key.replace("_", " ").title()
            total = len(analyses)
        elif metric == "objections":
            analyses = await self._fetch_permitted_analyses(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            total = 0
            for analysis in analyses:
                objs = [str(o).strip() for o in (analysis.objections_json or []) if str(o).strip()]
                if objs:
                    series_counts[_to_utc_day(analysis.created_at)] += len(objs)
                for obj in objs:
                    key = obj.lower()
                    breakdown_counts[key] += 1
                    labels.setdefault(key, obj)
                    total += 1
        else:  # popular_products
            prod_stmt = select(Product).where(Product.org_id == org_id)
            products = list((await self.session.execute(prod_stmt)).scalars().all())
            by_id = {str(p.id): (str(p.id), p.name) for p in products}
            by_sku = {p.sku.lower(): (str(p.id), p.sku, p.name) for p in products}
            by_name = {p.name.lower(): (str(p.id), p.sku, p.name) for p in products}

            lead_rows = await self._fetch_permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            analyses = await self._fetch_permitted_analyses(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            total = 0
            for lead in lead_rows:
                day = _to_utc_day(lead.created_at)
                for raw_pid in lead.interested_product_ids or []:
                    pid_str = str(raw_pid).strip()
                    if not pid_str:
                        continue
                    label = by_id[pid_str][1] if pid_str in by_id else pid_str
                    breakdown_counts[pid_str] += 1
                    labels.setdefault(pid_str, label)
                    series_counts[day] += 1
                    total += 1
            for analysis in analyses:
                day = _to_utc_day(analysis.created_at)
                for key, label in _extract_product_mentions(
                    entities_json=analysis.entities_json or {},
                    products_by_id=by_id,
                    products_by_sku=by_sku,
                    products_by_name=by_name,
                ):
                    breakdown_counts[key] += 1
                    labels.setdefault(key, label)
                    series_counts[day] += 1
                    total += 1

        sorted_series = sorted(series_counts.items(), key=lambda x: x[0])
        sorted_breakdown = [
            (key, labels.get(key, key), count)
            for key, count in sorted(breakdown_counts.items(), key=lambda x: (-x[1], x[0]))
        ]
        return MetricSeriesData(total=total, series=sorted_series, breakdown=sorted_breakdown)

    async def get_export_dataset(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> ExportDataset:
        await set_tenant_context(self.session, org_id)
        if metric == "conversations":
            rows = await self._fetch_permitted_conversations(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            return ExportDataset(
                headers=["id", "title", "channel", "status", "started_at"],
                rows=[
                    [str(r.id), r.title, r.channel, r.status, r.started_at.isoformat()]
                    for r in rows
                ],
            )
        if metric == "leads":
            lead_rows = await self._fetch_permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            return ExportDataset(
                headers=["id", "title", "stage", "score", "source", "notes", "created_at"],
                rows=[
                    [
                        str(r.id),
                        r.title,
                        r.stage,
                        r.score,
                        r.source,
                        r.notes,
                        r.created_at.isoformat(),
                    ]
                    for r in lead_rows
                ],
            )
        if metric == "tickets":
            ticket_rows = await self._fetch_permitted_tickets(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
            )
            return ExportDataset(
                headers=["id", "subject", "status", "priority", "escalation_reason", "created_at"],
                rows=[
                    [
                        str(r.id),
                        r.subject,
                        r.status,
                        r.priority,
                        r.escalation_reason,
                        r.created_at.isoformat(),
                    ]
                    for r in ticket_rows
                ],
            )
        series_data = await self.get_metric_series(
            org_id=org_id,
            user_id=user_id,
            role=role,
            metric=metric,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        return ExportDataset(
            headers=["key", "label", "count"],
            rows=[[k, lbl, cnt] for k, lbl, cnt in series_data.breakdown],
        )


class InMemoryAnalyticsRepository:
    """In-memory analytics repository reading live state from service doubles."""

    def __init__(
        self,
        *,
        consent_repo: Any,
        crm_repo: InMemoryCrmRepository,
        support_repo: InMemorySupportRepository | None = None,
        analysis_repo: Any | None = None,
        catalog_repo: Any | None = None,
    ) -> None:
        self._consent = consent_repo
        self._crm = crm_repo
        self._support = support_repo
        self._analysis = analysis_repo
        self._catalog = catalog_repo

    async def commit(self) -> None:
        return None

    async def _permitted_conversations(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
    ) -> tuple[list[Any], dict[uuid.UUID, Any]]:
        all_convs = await self._consent.list_conversations(
            org_id=org_id, owner_user_id=None, limit=5000, offset=0
        )
        conv_by_id = {c.id: c for c in all_convs}
        convs = list(all_convs)
        if role in {"sales", "support"}:
            convs = [c for c in convs if c.owner_user_id == user_id]
        if branch_id is not None:
            convs = [c for c in convs if c.branch_id == branch_id]
        if from_date is not None:
            convs = [c for c in convs if c.started_at >= from_date]
        if to_date is not None:
            convs = [c for c in convs if c.started_at <= to_date]
        return convs, conv_by_id

    def _permitted_leads(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
        conv_by_id: dict[uuid.UUID, Any],
    ) -> list[Any]:
        leads = [lead for lead in self._crm.leads.values() if lead.org_id == org_id]
        if role in {"sales", "support"}:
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
        return leads

    def _permitted_tickets(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        from_date: datetime | None,
        to_date: datetime | None,
        branch_id: uuid.UUID | None,
        conv_by_id: dict[uuid.UUID, Any],
    ) -> list[Any]:
        if self._support is None:
            return []
        tickets = [t for t in self._support.tickets.values() if t.org_id == org_id]
        if role in {"sales", "support"}:
            tickets = [t for t in tickets if t.assigned_to == user_id or t.created_by == user_id]
        if from_date is not None:
            tickets = [t for t in tickets if t.created_at >= from_date]
        if to_date is not None:
            tickets = [t for t in tickets if t.created_at <= to_date]
        if branch_id is not None:
            tickets = [
                t
                for t in tickets
                if t.conversation_id is not None
                and conv_by_id.get(t.conversation_id) is not None
                and conv_by_id[t.conversation_id].branch_id == branch_id
            ]
        return tickets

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
        convs, conv_by_id = await self._permitted_conversations(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        leads = self._permitted_leads(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
            conv_by_id=conv_by_id,
        )
        leads_by_stage: dict[str, int] = defaultdict(int)
        for lead in leads:
            leads_by_stage[lead.stage] += 1

        tasks = [
            t
            for t in self._crm.tasks.values()
            if t.org_id == org_id and t.status in {"open", "in_progress"}
        ]
        if role in {"sales", "support"}:
            tasks = [t for t in tasks if t.assigned_to == user_id]
        if from_date is not None:
            tasks = [t for t in tasks if t.created_at >= from_date]
        if to_date is not None:
            tasks = [t for t in tasks if t.created_at <= to_date]
        if branch_id is not None:
            branch_lead_ids = {lead.id for lead in leads}
            tasks = [t for t in tasks if t.lead_id is not None and t.lead_id in branch_lead_ids]
        overdue = sum(1 for t in tasks if t.due_at is not None and t.due_at < now)

        tickets = [
            t
            for t in self._permitted_tickets(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            if t.status in {"draft", "open", "in_progress"}
        ]

        return SummaryCounts(
            conversations_count=len(convs),
            leads_count=len(leads),
            open_tasks_count=len(tasks),
            overdue_tasks_count=overdue,
            tickets_count=len(tickets),
            leads_by_stage=dict(leads_by_stage),
        )

    def _permitted_analyses(
        self,
        *,
        org_id: uuid.UUID,
        convs: list[Any],
    ) -> list[Any]:
        if self._analysis is None:
            return []
        conv_ids = {c.id for c in convs}
        return [
            rec
            for (rec_org, rec_conv), rec in self._analysis.analyses.items()
            if rec_org == org_id and rec_conv in conv_ids
        ]

    async def _org_product_maps(
        self, org_id: uuid.UUID
    ) -> tuple[
        dict[str, tuple[str, str]],
        dict[str, tuple[str, str, str]],
        dict[str, tuple[str, str, str]],
    ]:
        if self._catalog is None:
            return {}, {}, {}
        products, _ = await self._catalog.list_products(
            org_id=org_id,
            q=None,
            kind=None,
            status_filter=None,
            sort="created_desc",
            limit=500,
            offset=0,
        )
        by_id = {str(p.id): (str(p.id), p.name) for p in products}
        by_sku = {p.sku.lower(): (str(p.id), p.sku, p.name) for p in products}
        by_name = {p.name.lower(): (str(p.id), p.sku, p.name) for p in products}
        return by_id, by_sku, by_name

    async def get_metric_series(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> MetricSeriesData:
        convs, conv_by_id = await self._permitted_conversations(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        series_counts: Counter[str] = Counter()
        breakdown_counts: Counter[str] = Counter()
        labels: dict[str, str] = {}

        if metric == "conversations":
            for c in convs:
                series_counts[_to_utc_day(c.started_at)] += 1
                breakdown_counts[c.channel] += 1
                labels[c.channel] = c.channel.replace("_", " ").title()
            total = len(convs)
        elif metric == "leads":
            leads = self._permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            for lead in leads:
                series_counts[_to_utc_day(lead.created_at)] += 1
                breakdown_counts[lead.stage] += 1
                labels[lead.stage] = lead.stage.replace("_", " ").title()
            total = len(leads)
        elif metric == "tickets":
            tickets = self._permitted_tickets(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            for t in tickets:
                series_counts[_to_utc_day(t.created_at)] += 1
                breakdown_counts[t.status] += 1
                labels[t.status] = t.status.replace("_", " ").title()
            total = len(tickets)
        elif metric == "intents":
            analyses = self._permitted_analyses(org_id=org_id, convs=convs)
            for a in analyses:
                series_counts[_to_utc_day(a.created_at)] += 1
                intent_key = a.intent.strip() or "unknown"
                breakdown_counts[intent_key] += 1
                labels[intent_key] = intent_key.replace("_", " ").title()
            total = len(analyses)
        elif metric == "objections":
            analyses = self._permitted_analyses(org_id=org_id, convs=convs)
            total = 0
            for a in analyses:
                objs = [str(o).strip() for o in (a.objections or []) if str(o).strip()]
                if objs:
                    series_counts[_to_utc_day(a.created_at)] += len(objs)
                for obj in objs:
                    key = obj.lower()
                    breakdown_counts[key] += 1
                    labels.setdefault(key, obj)
                    total += 1
        else:  # popular_products
            by_id, by_sku, by_name = await self._org_product_maps(org_id)
            leads = self._permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            analyses = self._permitted_analyses(org_id=org_id, convs=convs)
            total = 0
            for lead in leads:
                day = _to_utc_day(lead.created_at)
                for raw_pid in lead.interested_product_ids or []:
                    pid_str = str(raw_pid).strip()
                    if not pid_str:
                        continue
                    label = by_id[pid_str][1] if pid_str in by_id else pid_str
                    breakdown_counts[pid_str] += 1
                    labels.setdefault(pid_str, label)
                    series_counts[day] += 1
                    total += 1
            for a in analyses:
                day = _to_utc_day(a.created_at)
                for key, label in _extract_product_mentions(
                    entities_json=a.entities or {},
                    products_by_id=by_id,
                    products_by_sku=by_sku,
                    products_by_name=by_name,
                ):
                    breakdown_counts[key] += 1
                    labels.setdefault(key, label)
                    series_counts[day] += 1
                    total += 1

        sorted_series = sorted(series_counts.items(), key=lambda x: x[0])
        sorted_breakdown = [
            (key, labels.get(key, key), count)
            for key, count in sorted(breakdown_counts.items(), key=lambda x: (-x[1], x[0]))
        ]
        return MetricSeriesData(total=total, series=sorted_series, breakdown=sorted_breakdown)

    async def get_export_dataset(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        metric: AnalyticsMetric,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        branch_id: uuid.UUID | None = None,
    ) -> ExportDataset:
        convs, conv_by_id = await self._permitted_conversations(
            org_id=org_id,
            user_id=user_id,
            role=role,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        if metric == "conversations":
            return ExportDataset(
                headers=["id", "title", "channel", "status", "started_at"],
                rows=[
                    [str(r.id), r.title, r.channel, r.status, r.started_at.isoformat()]
                    for r in convs
                ],
            )
        if metric == "leads":
            leads = self._permitted_leads(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            return ExportDataset(
                headers=["id", "title", "stage", "score", "source", "notes", "created_at"],
                rows=[
                    [
                        str(r.id),
                        r.title,
                        r.stage,
                        r.score,
                        r.source,
                        r.notes,
                        r.created_at.isoformat(),
                    ]
                    for r in leads
                ],
            )
        if metric == "tickets":
            tickets = self._permitted_tickets(
                org_id=org_id,
                user_id=user_id,
                role=role,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                conv_by_id=conv_by_id,
            )
            return ExportDataset(
                headers=["id", "subject", "status", "priority", "escalation_reason", "created_at"],
                rows=[
                    [
                        str(r.id),
                        r.subject,
                        r.status,
                        r.priority,
                        r.escalation_reason,
                        r.created_at.isoformat(),
                    ]
                    for r in tickets
                ],
            )
        series_data = await self.get_metric_series(
            org_id=org_id,
            user_id=user_id,
            role=role,
            metric=metric,
            from_date=from_date,
            to_date=to_date,
            branch_id=branch_id,
        )
        return ExportDataset(
            headers=["key", "label", "count"],
            rows=[[k, lbl, cnt] for k, lbl, cnt in series_data.breakdown],
        )


def get_analytics_repository(
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsRepository:
    """FastAPI dependency providing SQL analytics repository."""
    return SqlAnalyticsRepository(session)
