"""Pydantic schemas for dashboard overview, metric breakdowns & CSV exports (CNV-034, CNV-039)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalyticsMetric = Literal[
    "conversations",
    "leads",
    "tickets",
    "intents",
    "objections",
    "popular_products",
]


class AnalyticsSummaryOut(BaseModel):
    """Real SQL-backed dashboard counts scoped by org, role, date range, and branch."""

    model_config = ConfigDict(extra="forbid")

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


class TimeSeriesPointOut(BaseModel):
    """Daily time-series bucket for a workspace metric."""

    model_config = ConfigDict(extra="forbid")

    bucket: str
    count: int


class BreakdownItemOut(BaseModel):
    """Aggregated category/item count for breakdowns (intents, objections, stages, products)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    count: int


class AnalyticsSeriesOut(BaseModel):
    """Metric trend series and categorical breakdown scoped strictly to active tenant & role."""

    model_config = ConfigDict(extra="forbid")

    org_id: uuid.UUID
    metric: AnalyticsMetric
    from_date: datetime | None = None
    to_date: datetime | None = None
    branch_id: uuid.UUID | None = None
    total: int
    series: list[TimeSeriesPointOut] = Field(default_factory=list)
    breakdown: list[BreakdownItemOut] = Field(default_factory=list)


class ExportCreateIn(BaseModel):
    """Request payload for creating an audited analytics CSV export job."""

    model_config = ConfigDict(extra="forbid")

    metric: AnalyticsMetric = "leads"
    format: Literal["csv"] = "csv"
    from_date: datetime | None = None
    to_date: datetime | None = None
    branch_id: uuid.UUID | None = None


class ExportJobOut(BaseModel):
    """Projection of an analytics export job with download route (never leaks storage keys)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    org_id: uuid.UUID
    metric: AnalyticsMetric
    format: str
    state: str
    row_count: int
    download_url: str
    created_at: datetime
    finished_at: datetime | None = None
