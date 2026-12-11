"""Authenticated analytics summary routes (CNV-034)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query

from app.analytics.repository import AnalyticsRepository, get_analytics_repository
from app.analytics.schemas import AnalyticsSummaryOut
from app.auth.service import AuthenticatedSession
from app.core.permissions import require_permission
from app.errors import ProblemError

analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])


@analytics_router.get("/summary", response_model=AnalyticsSummaryOut)
async def get_analytics_summary(
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    auth: AuthenticatedSession = Depends(require_permission("analytics:read")),
    repo: AnalyticsRepository = Depends(get_analytics_repository),
) -> AnalyticsSummaryOut:
    """Return real SQL-computed counts for conversations, leads, tasks, and tickets."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    if from_date is not None and to_date is not None and from_date > to_date:
        raise ProblemError(
            status=422,
            title="Invalid date range",
            detail="from_date must be earlier than or equal to to_date.",
            problem_type="validation-error",
        )

    counts = await repo.get_summary_counts(
        org_id=auth.active_org_id,
        user_id=auth.user.id,
        role=auth.role or "read_only",
        from_date=from_date,
        to_date=to_date,
        branch_id=branch_id,
    )
    has_any = (
        counts.conversations_count > 0
        or counts.leads_count > 0
        or counts.open_tasks_count > 0
        or counts.tickets_count > 0
    )
    return AnalyticsSummaryOut(
        org_id=auth.active_org_id,
        from_date=from_date,
        to_date=to_date,
        branch_id=branch_id,
        conversations_count=counts.conversations_count,
        leads_count=counts.leads_count,
        open_tasks_count=counts.open_tasks_count,
        overdue_tasks_count=counts.overdue_tasks_count,
        tickets_count=counts.tickets_count,
        leads_by_stage=counts.leads_by_stage,
        has_any_data=has_any,
    )
