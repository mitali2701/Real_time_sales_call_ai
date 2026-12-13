"""Authenticated analytics summary, breakdowns, and audited CSV export routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.analytics.repository import (
    AnalyticsRepository,
    build_safe_csv,
    get_analytics_repository,
)
from app.analytics.schemas import (
    AnalyticsMetric,
    AnalyticsSeriesOut,
    AnalyticsSummaryOut,
    BreakdownItemOut,
    ExportCreateIn,
    ExportJobOut,
    TimeSeriesPointOut,
)
from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.audit import AuditRepository, AuditService, get_audit_repository
from app.core.jobs import JobQueueRepository, JobRecord, get_job_repository
from app.core.permissions import require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.knowledge.router import get_file_storage_backend
from app.knowledge.storage import FileStorageBackend, FileStorageError

analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])
exports_router = APIRouter(prefix="/exports", tags=["analytics"])

_VALID_METRICS: frozenset[str] = frozenset(
    {
        "conversations",
        "leads",
        "tickets",
        "intents",
        "objections",
        "popular_products",
    }
)


def _require_active_org(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    return auth.active_org_id


def _validate_date_range(from_date: datetime | None, to_date: datetime | None) -> None:
    if from_date is not None and to_date is not None and from_date > to_date:
        raise ProblemError(
            status=422,
            title="Invalid date range",
            detail="from_date must be earlier than or equal to to_date.",
            problem_type="validation-error",
        )


def _assert_export_access(job: JobRecord, auth: AuthenticatedSession) -> None:
    if job.job_type != "analytics_export":
        raise ProblemError(
            status=404,
            title="Export not found",
            detail="Export job not found in active organization.",
            problem_type="not-found",
        )
    requested_by = str(job.payload.get("requested_by") or "")
    if auth.role in {"sales", "support"} and requested_by != str(auth.user.id):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="You may only access analytics exports you created.",
            problem_type="auth/forbidden",
        )


def _to_export_out(job: JobRecord) -> ExportJobOut:
    metric_raw = str(job.payload.get("metric") or "leads")
    metric_val: AnalyticsMetric = cast(
        AnalyticsMetric,
        metric_raw if metric_raw in _VALID_METRICS else "leads",
    )
    return ExportJobOut(
        id=job.id,
        org_id=job.org_id,
        metric=metric_val,
        format=str(job.payload.get("format") or "csv"),
        state=job.state,
        row_count=int(job.payload.get("row_count") or 0),
        download_url=f"/api/v1/exports/{job.id}/download",
        created_at=job.created_at,
        finished_at=job.finished_at,
    )


@analytics_router.get("/summary", response_model=AnalyticsSummaryOut)
async def get_analytics_summary(
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    auth: AuthenticatedSession = Depends(require_permission("analytics:read")),
    repo: AnalyticsRepository = Depends(get_analytics_repository),
) -> AnalyticsSummaryOut:
    """Return real SQL-computed counts for conversations, leads, tasks, and tickets."""
    org_id = _require_active_org(auth)
    _validate_date_range(from_date, to_date)

    counts = await repo.get_summary_counts(
        org_id=org_id,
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
        org_id=org_id,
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


@analytics_router.get("/{metric}", response_model=AnalyticsSeriesOut)
async def get_analytics_series(
    metric: str,
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    auth: AuthenticatedSession = Depends(require_permission("analytics:read")),
    repo: AnalyticsRepository = Depends(get_analytics_repository),
) -> AnalyticsSeriesOut:
    """Return role- and tenant-scoped daily trends and breakdowns for an analytics metric."""
    org_id = _require_active_org(auth)
    if metric not in _VALID_METRICS:
        raise ProblemError(
            status=422,
            title="Invalid analytics metric",
            detail=f"Unsupported metric '{metric}'. Valid metrics: {sorted(_VALID_METRICS)}.",
            problem_type="validation-error",
        )
    _validate_date_range(from_date, to_date)
    typed_metric = cast(AnalyticsMetric, metric)
    data = await repo.get_metric_series(
        org_id=org_id,
        user_id=auth.user.id,
        role=auth.role or "read_only",
        metric=typed_metric,
        from_date=from_date,
        to_date=to_date,
        branch_id=branch_id,
    )
    return AnalyticsSeriesOut(
        org_id=org_id,
        metric=typed_metric,
        from_date=from_date,
        to_date=to_date,
        branch_id=branch_id,
        total=data.total,
        series=[TimeSeriesPointOut(bucket=b, count=c) for b, c in data.series],
        breakdown=[BreakdownItemOut(key=k, label=lbl, count=c) for k, lbl, c in data.breakdown],
    )


@exports_router.post(
    "",
    response_model=ExportJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_analytics_export(
    request: Request,
    payload: ExportCreateIn,
    auth: AuthenticatedSession = Depends(require_permission("analytics:export")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("export", scope="org_or_ip")),
    repo: AnalyticsRepository = Depends(get_analytics_repository),
    jobs: JobQueueRepository = Depends(get_job_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    settings: Settings = Depends(get_app_settings),
    request_id: str = Depends(get_request_id),
) -> ExportJobOut:
    """Generate a CSV-injection-safe export scoped strictly to permitted org/role records."""
    org_id = _require_active_org(auth)
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    _validate_date_range(payload.from_date, payload.to_date)

    dataset = await repo.get_export_dataset(
        org_id=org_id,
        user_id=auth.user.id,
        role=auth.role or "read_only",
        metric=payload.metric,
        from_date=payload.from_date,
        to_date=payload.to_date,
        branch_id=payload.branch_id,
    )
    csv_bytes = build_safe_csv(headers=dataset.headers, rows=dataset.rows)
    stored = storage.put_bytes(org_id=org_id, extension="csv", data=csv_bytes)

    now = datetime.now(UTC)
    export_resource_id = uuid.uuid4()
    job_payload = {
        "metric": payload.metric,
        "format": payload.format,
        "row_count": len(dataset.rows),
        "storage_key": stored.storage_key,
        "requested_by": str(auth.user.id),
        "branch_id": str(payload.branch_id) if payload.branch_id is not None else None,
        "from_date": payload.from_date.isoformat() if payload.from_date is not None else None,
        "to_date": payload.to_date.isoformat() if payload.to_date is not None else None,
    }
    try:
        enqueued = await jobs.enqueue_job(
            org_id=org_id,
            job_type="analytics_export",
            resource_type="analytics_export",
            resource_id=export_resource_id,
            payload=job_payload,
            max_attempts=1,
            now=now,
        )
        completed = await jobs.mark_succeeded(org_id=org_id, job_id=enqueued.id, now=now)
        final_job = completed or enqueued

        audit_svc = AuditService(settings=settings)
        await audit_svc.record_security_event(
            audit_repo,
            org_id=org_id,
            actor_user_id=auth.user.id,
            action="analytics.exported",
            target_type="analytics_export",
            target_id=str(final_job.id),
            result="success",
            request_id=request_id,
            client_ip=_resolved_ip(request, settings),
            diff_summary={
                "metric": payload.metric,
                "format": payload.format,
                "row_count": len(dataset.rows),
                "branch_id": str(payload.branch_id) if payload.branch_id is not None else None,
            },
        )
        await repo.commit()
        await audit_repo.commit()
    except Exception:
        storage.delete_object(org_id=org_id, storage_key=stored.storage_key)
        raise
    return _to_export_out(final_job)


@exports_router.get("/{export_id}", response_model=ExportJobOut)
async def get_analytics_export_status(
    export_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("analytics:export")),
    jobs: JobQueueRepository = Depends(get_job_repository),
) -> ExportJobOut:
    """Retrieve status metadata for an analytics export job in the active organization."""
    org_id = _require_active_org(auth)
    job = await jobs.get_job(org_id, export_id)
    if job is None:
        raise ProblemError(
            status=404,
            title="Export not found",
            detail="Export job not found in active organization.",
            problem_type="not-found",
        )
    _assert_export_access(job, auth)
    return _to_export_out(job)


@exports_router.get("/{export_id}/download")
async def download_analytics_export(
    export_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("analytics:export")),
    jobs: JobQueueRepository = Depends(get_job_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
) -> Response:
    """Download the generated formula-safe CSV export file for the active organization."""
    org_id = _require_active_org(auth)
    job = await jobs.get_job(org_id, export_id)
    if job is None:
        raise ProblemError(
            status=404,
            title="Export not found",
            detail="Export job not found in active organization.",
            problem_type="not-found",
        )
    _assert_export_access(job, auth)
    storage_key = str(job.payload.get("storage_key") or "")
    if not storage_key or job.state != "succeeded":
        raise ProblemError(
            status=409,
            title="Export not ready",
            detail="Export artifact is not yet available for download.",
            problem_type="conflict",
        )
    try:
        csv_bytes = storage.read_bytes(org_id=org_id, storage_key=storage_key)
    except FileStorageError as exc:
        raise ProblemError(
            status=404,
            title="Export artifact missing",
            detail="Export file could not be read from tenant storage.",
            problem_type="not-found",
        ) from exc

    metric = str(job.payload.get("metric") or "analytics")
    safe_metric = metric if metric in _VALID_METRICS else "analytics"
    filename = f"convora-{safe_metric}-{export_id}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
