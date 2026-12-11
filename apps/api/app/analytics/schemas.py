"""Pydantic schemas for dashboard overview & analytics summary (CNV-034)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class AnalyticsSummaryOut(BaseModel):
    """Real SQL-backed dashboard counts scoped by org, role, date range, and branch."""

    org_id: uuid.UUID
    from_date: datetime | None = None
    to_date: datetime | None = None
    branch_id: uuid.UUID | None = None
    conversations_count: int
    leads_count: int
    open_tasks_count: int
    overdue_tasks_count: int
    tickets_count: int
    leads_by_stage: dict[str, int] = Field(default_factory=dict)
    has_any_data: bool
