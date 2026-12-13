"""PostgreSQL-backed tenant-aware background job queue with FOR UPDATE SKIP LOCKED (CNV-019)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import AuthRepository
from app.auth.router import get_auth_repository, get_current_session
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import ConsentRepository, get_consent_repository
from app.core.db import set_tenant_context
from app.core.models import BackgroundJob
from app.core.permissions import can, record_denied_audit_event
from app.core.tenancy import TenantScopedRepository
from app.deps import get_app_settings, get_db_session
from app.errors import ProblemError

JobState = Literal["queued", "running", "succeeded", "failed", "dead_letter"]


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Domain projection of a tenant-scoped queued background job."""

    id: uuid.UUID
    org_id: uuid.UUID
    job_type: str
    resource_type: str
    resource_id: uuid.UUID
    payload: dict[str, Any]
    state: str
    attempts: int
    max_attempts: int
    run_after: datetime
    locked_at: datetime | None
    locked_by: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


def _to_job_record(row: BackgroundJob) -> JobRecord:
    return JobRecord(
        id=row.id,
        org_id=row.org_id,
        job_type=row.job_type,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        payload=dict(row.payload),
        state=row.state,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        run_after=row.run_after,
        locked_at=row.locked_at,
        locked_by=row.locked_by,
        last_error=row.last_error,
        created_at=row.created_at,
        updated_at=row.updated_at,
        finished_at=row.finished_at,
    )


class JobQueueRepository(Protocol):
    """Protocol for tenant-scoped job persistence and worker claiming."""

    async def enqueue_job(
        self,
        *,
        org_id: uuid.UUID,
        job_type: str,
        resource_type: str,
        resource_id: uuid.UUID,
        payload: dict[str, Any],
        max_attempts: int,
        now: datetime,
    ) -> JobRecord:
        """Create a new queued background job scoped strictly to org_id."""

    async def get_job(self, org_id: uuid.UUID, job_id: uuid.UUID) -> JobRecord | None:
        """Fetch job strictly within org_id."""

    async def claim_next_jobs(
        self,
        *,
        job_type: str | None,
        worker_id: str,
        limit: int,
        stale_seconds: int,
        now: datetime,
    ) -> list[JobRecord]:
        """Atomically claim queued or crashed-stale jobs via SKIP LOCKED."""

    async def claim_job_by_id(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        worker_id: str,
        now: datetime,
    ) -> JobRecord | None:
        """Atomically claim a single queued job strictly within org_id for inline execution."""

    async def mark_succeeded(
        self, *, org_id: uuid.UUID, job_id: uuid.UUID, now: datetime
    ) -> JobRecord | None:
        """Mark claimed job succeeded cleanly under org_id RLS."""

    async def mark_failed_or_retry(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        error_message: str,
        retryable: bool,
        now: datetime,
    ) -> JobRecord | None:
        """Reschedule with exponential backoff or move to failed/dead_letter."""


class SqlJobQueueRepository:
    """PostgreSQL job queue leveraging RLS and convora_claim_next_jobs (SKIP LOCKED)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _jobs_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[BackgroundJob]:
        return TenantScopedRepository[BackgroundJob](self._session, org_id)

    async def enqueue_job(
        self,
        *,
        org_id: uuid.UUID,
        job_type: str,
        resource_type: str,
        resource_id: uuid.UUID,
        payload: dict[str, Any],
        max_attempts: int,
        now: datetime,
    ) -> JobRecord:
        scoped = self._jobs_repo(org_id)
        row = BackgroundJob(
            org_id=org_id,
            job_type=job_type,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=payload,
            state="queued",
            attempts=0,
            max_attempts=max_attempts,
            run_after=now,
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_job_record(row)

    async def get_job(self, org_id: uuid.UUID, job_id: uuid.UUID) -> JobRecord | None:
        scoped = self._jobs_repo(org_id)
        row = await scoped.get_scoped_by_id(BackgroundJob, job_id)
        return _to_job_record(row) if row is not None else None

    async def claim_job_by_id(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        worker_id: str,
        now: datetime,
    ) -> JobRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(BackgroundJob)
                .where(
                    BackgroundJob.org_id == org_id,
                    BackgroundJob.id == job_id,
                    BackgroundJob.state == "queued",
                )
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if row is None or row.attempts >= row.max_attempts:
            return None
        row.state = "running"
        row.attempts += 1
        row.locked_at = now
        row.locked_by = worker_id
        row.updated_at = now
        await self._session.flush()
        return _to_job_record(row)

    async def claim_next_jobs(
        self,
        *,
        job_type: str | None,
        worker_id: str,
        limit: int,
        stale_seconds: int,
        now: datetime,
    ) -> list[JobRecord]:
        rows = (
            await self._session.execute(
                text(
                    "SELECT * FROM convora_claim_next_jobs("
                    ":job_type, :worker_id, :claim_limit, :stale_seconds)"
                ),
                {
                    "job_type": job_type,
                    "worker_id": worker_id,
                    "claim_limit": limit,
                    "stale_seconds": stale_seconds,
                },
            )
        ).mappings().all()
        claimed: list[JobRecord] = []
        for row in rows:
            claimed.append(
                JobRecord(
                    id=row["id"],
                    org_id=row["org_id"],
                    job_type=row["job_type"],
                    resource_type=row["resource_type"],
                    resource_id=row["resource_id"],
                    payload=dict(row["payload"]),
                    state="running",
                    attempts=int(row["attempts"]),
                    max_attempts=int(row["max_attempts"]),
                    run_after=now,
                    locked_at=now,
                    locked_by=worker_id,
                    last_error=None,
                    created_at=now,
                    updated_at=now,
                    finished_at=None,
                )
            )
        return claimed

    async def mark_succeeded(
        self, *, org_id: uuid.UUID, job_id: uuid.UUID, now: datetime
    ) -> JobRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.id == job_id,
                    BackgroundJob.org_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.state = "succeeded"
        row.last_error = None
        row.locked_at = None
        row.locked_by = None
        row.updated_at = now
        row.finished_at = now
        await self._session.flush()
        return _to_job_record(row)

    async def mark_failed_or_retry(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        error_message: str,
        retryable: bool,
        now: datetime,
    ) -> JobRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.id == job_id,
                    BackgroundJob.org_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        safe_err = error_message.strip()[:500]
        row.last_error = safe_err
        row.locked_at = None
        row.locked_by = None
        row.updated_at = now
        if retryable and row.attempts < row.max_attempts:
            delay_seconds = min(300, 2 ** max(0, row.attempts))
            row.state = "queued"
            row.run_after = now + timedelta(seconds=delay_seconds)
        else:
            row.state = "dead_letter" if row.attempts >= row.max_attempts else "failed"
            row.finished_at = now
        await self._session.flush()
        return _to_job_record(row)


class JobOut(BaseModel):
    """API projection of a background ingestion/indexing job."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    org_id: uuid.UUID
    job_type: str
    resource_type: str
    resource_id: uuid.UUID
    state: str
    attempts: int
    max_attempts: int
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


def job_to_out(rec: JobRecord) -> JobOut:
    """Convert internal JobRecord to public JobOut contract."""
    return JobOut(
        id=rec.id,
        org_id=rec.org_id,
        job_type=rec.job_type,
        resource_type=rec.resource_type,
        resource_id=rec.resource_id,
        state=rec.state,
        attempts=rec.attempts,
        max_attempts=rec.max_attempts,
        last_error=rec.last_error,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        finished_at=rec.finished_at,
    )


def get_job_repository(
    session: AsyncSession = Depends(get_db_session),
) -> JobQueueRepository:
    """Provide SQL-backed JobQueueRepository scoped to current DB session."""
    return SqlJobQueueRepository(session)


jobs_router = APIRouter(prefix="/jobs", tags=["jobs"])


@jobs_router.get(
    "/{job_id}",
    response_model=JobOut,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def get_job_status(
    job_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    settings: Settings = Depends(get_app_settings),
    repo: JobQueueRepository = Depends(get_job_repository),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
) -> JobOut:
    """Poll status of a background job scoped strictly to the active organization."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    rec = await repo.get_job(auth.active_org_id, job_id)
    if rec is None:
        raise ProblemError(
            status=404,
            title="Job not found",
            detail="Background job not found in active organization.",
            problem_type="not-found",
        )
    if rec.resource_type == "conversation":
        required_perm = "conv:read"
    elif rec.resource_type == "analytics_export":
        required_perm = "analytics:export"
    else:
        required_perm = "kb:read"
    if not can(auth, required_perm):
        await record_denied_audit_event(
            request=request,
            auth_repo=auth_repo,
            settings=settings,
            org_id=auth.active_org_id,
            actor_user_id=auth.user.id,
            action="authz.denied",
            target_type="job",
            target_id=str(job_id),
            diff_summary={"required_permission": required_perm, "role": auth.role},
        )
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail=f"Missing permission: {required_perm}.",
            problem_type="auth/forbidden",
        )
    if rec.resource_type == "conversation" and not can(auth, "conv:read_all"):
        conv = await consent_repo.get_conversation(auth.active_org_id, rec.resource_id)
        if conv is None or not can(auth, "conv:read", conv):
            await record_denied_audit_event(
                request=request,
                auth_repo=auth_repo,
                settings=settings,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="authz.denied",
                target_type="job",
                target_id=str(job_id),
                diff_summary={"required_permission": "conv:read", "role": auth.role},
            )
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Missing resource permission: conv:read.",
                problem_type="auth/forbidden",
            )
    return job_to_out(rec)
