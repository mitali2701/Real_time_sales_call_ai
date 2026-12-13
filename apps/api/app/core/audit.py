"""Append-only security & domain audit logging service, sanitizer, and API router (CNV-013)."""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import AuditEventInput
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.models import AuditLog
from app.core.permissions import require_permission
from app.core.tenancy import TenantScopedRepository
from app.deps import get_app_settings, get_db_session
from app.errors import ProblemError

logger = logging.getLogger("convora.audit")

AuditResult = Literal["success", "failure", "denied"]

_SAFE_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "email_verified",
        "email_verified_at",
        "mfa_enabled",
        "mfa_required",
        "mfa_verified",
        "recovery_codes_issued",
        "token_count",
        "token_purpose",
        "request_id",
        "target_type",
        "role_name",
        "previous_role",
        "old_role",
        "new_role",
    }
)

_SENSITIVE_SUBSTRING_MARKERS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "private_key",
    "transcript",
    "signature",
)

_SENSITIVE_EXACT_TOKENS: frozenset[str] = frozenset(
    {
        "audio",
        "prompt",
        "content",
        "body",
        "message",
        "ssn",
        "email",
        "phone",
        "address",
        "bearer",
    }
)

_EMAIL_VALUE_PATTERN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_BEARER_VALUE_PATTERN = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
_JWT_VALUE_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)?")

_SECURITY_CRITICAL_PREFIXES: tuple[str, ...] = (
    "auth.",
    "authz.",
    "tenant.",
    "role.",
    "org.",
    "consent.",
    "security.",
    "audit.",
    "ai.guard.",
    "ai.tool_call",
)
_SECURITY_CRITICAL_SUFFIXES: tuple[str, ...] = (".deleted", ".exported", ".revoked")

AUDIT_CATEGORIES: tuple[str, ...] = (
    "auth",
    "role",
    "org",
    "consent",
    "delete",
    "export",
    "ai",
    "security",
)


class AuditWriteError(ProblemError):
    """Raised when persisting a security-critical audit event fails (fail-closed)."""

    def __init__(self) -> None:
        super().__init__(
            status=503,
            title="Audit logging unavailable",
            detail="Security operation could not be recorded in the audit log.",
            problem_type="audit-write-failed",
        )


def is_security_critical_action(action: str) -> bool:
    """Return True when `action` represents a security-sensitive or compliance-critical event."""
    normalized = action.strip().lower()
    return normalized.startswith(_SECURITY_CRITICAL_PREFIXES) or normalized.endswith(
        _SECURITY_CRITICAL_SUFFIXES
    )


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SAFE_METADATA_KEYS:
        return False
    if lowered.startswith("raw_"):
        return True
    if any(marker in lowered for marker in _SENSITIVE_SUBSTRING_MARKERS):
        return True
    tokens = {tok for tok in re.split(r"[^a-z0-9]+", lowered) if tok}
    return bool(tokens & _SENSITIVE_EXACT_TOKENS)


def _sanitize_value(value: Any, *, depth: int) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, str):
        scrubbed = _BEARER_VALUE_PATTERN.sub("[REDACTED]", value)
        scrubbed = _JWT_VALUE_PATTERN.sub("[REDACTED]", scrubbed)
        scrubbed = _EMAIL_VALUE_PATTERN.sub("[REDACTED]", scrubbed)
        return scrubbed[:200]
    if depth >= 4:
        return "[TRUNCATED]"
    if isinstance(value, Mapping):
        clean: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 32:
                break
            key_str = str(k)[:64]
            if _is_sensitive_key(key_str):
                clean[key_str] = "[REDACTED]"
            else:
                clean[key_str] = _sanitize_value(v, depth=depth + 1)
        return clean
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_value(item, depth=depth + 1) for item in list(value)[:32]]
    return str(value)[:200]


def sanitize_audit_diff(summary: Mapping[str, Any] | None) -> dict[str, Any]:
    """Strip PII, secrets, tokens, and raw content from structured audit metadata."""
    if not summary:
        return {}
    sanitized = _sanitize_value(summary, depth=0)
    return sanitized if isinstance(sanitized, dict) else {}


@dataclass(frozen=True, slots=True)
class AuditRecord:
    """Persisted append-only audit entry returned by repository queries."""

    id: int
    org_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    result: AuditResult
    request_id: str
    ip_hash: str | None
    diff_summary: dict[str, Any]
    created_at: datetime


class AuditRepository(Protocol):
    """Persistence contract for append-only audit writes and tenant-scoped queries."""

    async def append_event(self, event: AuditEventInput) -> int:
        """Persist an audit log row and return its generated sequential ID."""

    async def list_events(
        self,
        *,
        org_id: uuid.UUID,
        action: str | None = None,
        result: AuditResult | None = None,
        actor_user_id: uuid.UUID | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> tuple[list[AuditRecord], int | None]:
        """List audit log rows strictly within `org_id`, ordered newest first."""

    async def commit(self) -> None:
        """Commit pending audit write transaction."""


class SqlAuditRepository:
    """PostgreSQL append-only audit repository backed by forced RLS and vetted global function."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append_event(self, event: AuditEventInput) -> int:
        clean_diff = sanitize_audit_diff(event.diff_summary)
        try:
            async with self._session.begin_nested():
                if event.org_id is not None:
                    scoped = TenantScopedRepository[AuditLog](self._session, event.org_id)
                    row = AuditLog(
                        org_id=event.org_id,
                        actor_user_id=event.actor_user_id,
                        action=event.action,
                        target_type=event.target_type,
                        target_id=event.target_id,
                        result=event.result,
                        request_id=event.request_id,
                        ip_hash=event.ip_hash,
                        diff_summary=clean_diff,
                    )
                    await scoped.add_scoped(row)
                    return int(row.id)

                new_id: Any = (
                    await self._session.execute(
                        text(
                            "SELECT convora_record_global_audit("
                            "CAST(:actor_user_id AS uuid), "
                            "CAST(:action AS varchar), "
                            "CAST(:target_type AS varchar), "
                            "CAST(:target_id AS varchar), "
                            "CAST(:result AS varchar), "
                            "CAST(:request_id AS varchar), "
                            "CAST(:ip_hash AS varchar), "
                            "CAST(:diff_summary AS jsonb))"
                        ),
                        {
                            "actor_user_id": event.actor_user_id,
                            "action": event.action,
                            "target_type": event.target_type,
                            "target_id": event.target_id,
                            "result": event.result,
                            "request_id": event.request_id,
                            "ip_hash": event.ip_hash,
                            "diff_summary": json.dumps(clean_diff),
                        },
                    )
                ).scalar_one()
                return int(new_id) if new_id is not None else 0
        except SQLAlchemyError as exc:
            raise AuditWriteError() from exc

    async def list_events(
        self,
        *,
        org_id: uuid.UUID,
        action: str | None = None,
        result: AuditResult | None = None,
        actor_user_id: uuid.UUID | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> tuple[list[AuditRecord], int | None]:
        scoped = TenantScopedRepository[AuditLog](self._session, org_id)
        await scoped.ensure_rls_context()

        page_limit = max(1, min(limit, 100))
        stmt: Select[Any] = scoped.scope_query(AuditLog, select(AuditLog))
        if action:
            stmt = stmt.where(AuditLog.action == action.strip())
        if result is not None:
            stmt = stmt.where(AuditLog.result == result)
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        if before_id is not None:
            stmt = stmt.where(AuditLog.id < before_id)

        stmt = stmt.order_by(AuditLog.id.desc()).limit(page_limit + 1)
        rows: list[AuditLog] = list((await self._session.execute(stmt)).scalars().all())
        has_more = len(rows) > page_limit
        items = rows[:page_limit]
        next_cursor = int(items[-1].id) if has_more and items else None

        return (
            [
                AuditRecord(
                    id=int(r.id),
                    org_id=r.org_id,
                    actor_user_id=r.actor_user_id,
                    action=r.action,
                    target_type=r.target_type,
                    target_id=r.target_id,
                    result=r.result,  # type: ignore[arg-type]
                    request_id=r.request_id,
                    ip_hash=r.ip_hash,
                    diff_summary=dict(r.diff_summary or {}),
                    created_at=r.created_at,
                )
                for r in items
            ],
            next_cursor,
        )

    async def commit(self) -> None:
        await self._session.commit()


class _AuditSinkProtocol(Protocol):
    async def record_audit_event(self, event: AuditEventInput) -> None: ...
    async def commit(self) -> None: ...


class RepositoryAuditAdapter:
    """Adapt AuthRepository/OrgRepository audit methods cleanly into AuditRepository."""

    def __init__(self, repo: _AuditSinkProtocol) -> None:
        self._repo = repo

    async def append_event(self, event: AuditEventInput) -> int:
        try:
            await self._repo.record_audit_event(event)
        except AuditWriteError:
            raise
        except SQLAlchemyError as exc:
            raise AuditWriteError() from exc
        return 0

    async def list_events(
        self,
        *,
        org_id: uuid.UUID,
        action: str | None = None,
        result: AuditResult | None = None,
        actor_user_id: uuid.UUID | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> tuple[list[AuditRecord], int | None]:
        return [], None

    async def commit(self) -> None:
        await self._repo.commit()


class AuditService:
    """High-level audit service enforcing metadata sanitization, request IDs, and fail-closed."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings

    async def record(
        self,
        repo: AuditRepository,
        event: AuditEventInput,
        *,
        critical: bool | None = None,
        auto_commit: bool = False,
    ) -> int | None:
        """Sanitize and record an audit event; fail closed when `critical` is True."""
        is_critical = is_security_critical_action(event.action) if critical is None else critical
        req_id = (event.request_id.strip() or "unknown")[:128]
        sanitized_event = replace(
            event,
            request_id=req_id,
            diff_summary=sanitize_audit_diff(event.diff_summary),
        )
        try:
            audit_id = await repo.append_event(sanitized_event)
            if auto_commit:
                await repo.commit()
            return audit_id
        except AuditWriteError:
            if is_critical:
                raise
            logger.warning(
                "Non-critical audit write skipped action=%s request_id=%s",
                sanitized_event.action,
                req_id,
            )
            return None
        except Exception as exc:
            if is_critical:
                raise AuditWriteError() from exc
            logger.warning(
                "Non-critical audit write error action=%s request_id=%s",
                sanitized_event.action,
                req_id,
            )
            return None

    def _hash_ip(self, client_ip: str | None) -> str | None:
        if not client_ip:
            return None
        return hash_metadata(client_ip, self._settings.validated_secret_key)

    async def record_security_event(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID | None,
        actor_user_id: uuid.UUID | None,
        action: str,
        target_type: str,
        target_id: str | None,
        result: AuditResult,
        request_id: str,
        client_ip: str | None = None,
        diff_summary: Mapping[str, Any] | None = None,
        auto_commit: bool = False,
    ) -> int | None:
        """Record an arbitrary sanitized audit event using uniform service guarantees."""
        return await self.record(
            repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                result=result,
                request_id=request_id,
                ip_hash=self._hash_ip(client_ip),
                diff_summary=dict(diff_summary or {}),
            ),
            auto_commit=auto_commit,
        )

    async def record_consent_event(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        consent_id: str,
        granted: bool,
        consent_type: str,
        request_id: str,
        client_ip: str | None = None,
    ) -> int | None:
        """Record explicit consent capture or revocation (FR-AUD-01)."""
        return await self.record_security_event(
            repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="consent.recorded" if granted else "consent.revoked",
            target_type="consent",
            target_id=consent_id,
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"consent_type": consent_type, "granted": granted},
        )

    async def record_role_change(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        member_id: str,
        old_role: str | None,
        new_role: str,
        request_id: str,
        client_ip: str | None = None,
    ) -> int | None:
        """Record an RBAC role grant or transition."""
        return await self.record_security_event(
            repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="role.assigned",
            target_type="organization_membership",
            target_id=member_id,
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"old_role": old_role, "new_role": new_role},
        )

    async def record_deletion_event(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        resource_type: str,
        resource_id: str,
        request_id: str,
        reason: str | None = None,
        client_ip: str | None = None,
    ) -> int | None:
        """Record irreversible or soft-delete action across domain entities."""
        summary: dict[str, Any] = {}
        if reason:
            summary["reason"] = reason
        return await self.record_security_event(
            repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action=f"{resource_type}.deleted",
            target_type=resource_type,
            target_id=resource_id,
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary=summary,
        )

    async def record_export_event(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        export_kind: str,
        export_format: str,
        record_count: int,
        request_id: str,
        client_ip: str | None = None,
    ) -> int | None:
        """Record data export without leaking exported contents."""
        return await self.record_security_event(
            repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action=f"{export_kind}.exported",
            target_type=export_kind,
            target_id=None,
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"format": export_format, "record_count": record_count},
        )

    async def record_ai_tool_call(
        self,
        repo: AuditRepository,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        tool_name: str,
        result: AuditResult,
        request_id: str,
        policy_rule: str | None = None,
        latency_ms: int | None = None,
        client_ip: str | None = None,
    ) -> int | None:
        """Record AI tool invocation and guard decision without storing prompts/transcripts."""
        summary: dict[str, Any] = {"tool_name": tool_name}
        if policy_rule is not None:
            summary["policy_rule"] = policy_rule
        if latency_ms is not None:
            summary["latency_ms"] = latency_ms
        return await self.record_security_event(
            repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="ai.tool_call",
            target_type="ai_tool",
            target_id=tool_name,
            result=result,
            request_id=request_id,
            client_ip=client_ip,
            diff_summary=summary,
        )


class AuditLogOut(BaseModel):
    """Sanitized public representation of an append-only audit log row."""

    model_config = ConfigDict(extra="forbid")

    id: int
    org_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    result: AuditResult
    request_id: str
    diff_summary: dict[str, Any]
    created_at: datetime


class AuditPageOut(BaseModel):
    """Cursor-paginated list of tenant-scoped audit log entries."""

    model_config = ConfigDict(extra="forbid")

    items: list[AuditLogOut]
    next_cursor: int | None = None


def get_audit_repository(
    session: AsyncSession = Depends(get_db_session),
) -> AuditRepository:
    """Provide SQL-backed AuditRepository bound to active request DB session."""
    return SqlAuditRepository(session)


def get_audit_service(
    settings: Settings = Depends(get_app_settings),
) -> AuditService:
    """Provide AuditService configured with application settings."""
    return AuditService(settings=settings)


audit_router = APIRouter(prefix="/audit-logs", tags=["audit"])


@audit_router.get(
    "",
    response_model=AuditPageOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Missing audit:read permission or invalid tenant context"},
    },
)
async def list_audit_logs(
    action: str | None = Query(default=None, max_length=120),
    result: AuditResult | None = Query(default=None),
    actor_user_id: uuid.UUID | None = Query(default=None),
    before_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    auth: AuthenticatedSession = Depends(require_permission("audit:read")),
    repo: AuditRepository = Depends(get_audit_repository),
) -> AuditPageOut:
    """List append-only audit events strictly within the authenticated active organization."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization required.",
            problem_type="forbidden",
        )
    rows, next_cursor = await repo.list_events(
        org_id=auth.active_org_id,
        action=action,
        result=result,
        actor_user_id=actor_user_id,
        before_id=before_id,
        limit=limit,
    )
    return AuditPageOut(
        items=[
            AuditLogOut(
                id=row.id,
                org_id=row.org_id,
                actor_user_id=row.actor_user_id,
                action=row.action,
                target_type=row.target_type,
                target_id=row.target_id,
                result=row.result,
                request_id=row.request_id,
                diff_summary=row.diff_summary,
                created_at=row.created_at,
            )
            for row in rows
        ],
        next_cursor=next_cursor,
    )
