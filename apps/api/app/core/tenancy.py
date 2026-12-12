"""Tenant context middleware, RLS catalogue, repository scoping, and SQL lint guard (CNV-012)."""

from __future__ import annotations

import ast
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, cast

from fastapi import Depends, Request
from sqlalchemy import MetaData, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.db import clear_tenant_context, session_scope, set_tenant_context
from app.errors import ProblemError

if TYPE_CHECKING:
    from app.auth.service import AuthenticatedSession

ModelT = TypeVar("ModelT")

_TAMPER_HEADERS: tuple[str, ...] = ("x-org-id", "x-tenant-id")
_SAFE_DB_RELATIVE_PATHS: frozenset[str] = frozenset(
    {"core/db.py", "core/models.py", "core/rate_limit.py"}
)
_SECURITY_DEFINER_PATTERN = re.compile(
    r"^\s*SELECT\s+(?:\*\s+FROM\s+)?convora_[a-z0-9_]+\s*\(",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TenantTableSpec:
    """Canonical specification for a tenant-isolated PostgreSQL table."""

    table_name: str
    org_column: str = "org_id"
    nullable_org_id: bool = False


TENANT_TABLE_CATALOGUE: tuple[TenantTableSpec, ...] = (
    TenantTableSpec(table_name="organization_memberships"),
    TenantTableSpec(table_name="organization_settings"),
    TenantTableSpec(table_name="invitations"),
    TenantTableSpec(table_name="audit_logs", nullable_org_id=True),
    TenantTableSpec(table_name="products"),
    TenantTableSpec(table_name="offers"),
    TenantTableSpec(table_name="file_objects"),
    TenantTableSpec(table_name="knowledge_documents"),
    TenantTableSpec(table_name="document_versions"),
    TenantTableSpec(table_name="document_chunks"),
    TenantTableSpec(table_name="jobs"),
    TenantTableSpec(table_name="branches"),
    TenantTableSpec(table_name="retention_policies"),
    TenantTableSpec(table_name="ai_usage_logs"),
    TenantTableSpec(table_name="ai_quotas"),
    TenantTableSpec(table_name="customers"),
    TenantTableSpec(table_name="conversations"),
    TenantTableSpec(table_name="consent_records"),
    TenantTableSpec(table_name="conversation_segments"),
    TenantTableSpec(table_name="conversation_analysis"),
    TenantTableSpec(table_name="conversation_participants"),
    TenantTableSpec(table_name="leads"),
    TenantTableSpec(table_name="customer_interactions"),
    TenantTableSpec(table_name="follow_up_tasks"),
    TenantTableSpec(table_name="tags"),
    TenantTableSpec(table_name="taggings"),
    TenantTableSpec(table_name="support_tickets"),
    TenantTableSpec(table_name="workflows"),
    TenantTableSpec(table_name="workflow_executions"),
    TenantTableSpec(table_name="approvals"),
    TenantTableSpec(table_name="notifications"),
)

TENANT_TABLE_NAMES: frozenset[str] = frozenset(spec.table_name for spec in TENANT_TABLE_CATALOGUE)


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Server-verified active tenant context derived strictly from authenticated session."""

    org_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    membership_status: str = "active"
    source: str = "session"


class TenantContextError(ProblemError):
    """Raised when tenant context is missing, suspended, revoked, or tampered."""

    def __init__(
        self,
        detail: str = "Valid active organization tenant context is required.",
    ) -> None:
        super().__init__(
            status=403,
            title="Tenant context invalid",
            detail=detail,
            problem_type="tenant-context-invalid",
        )


def _find_forged_tenant_override(
    request: Request, session_org_id: uuid.UUID | None
) -> tuple[str, str, str, str] | None:
    expected = str(session_org_id) if session_org_id is not None else None
    for header_name in _TAMPER_HEADERS:
        raw_header = request.headers.get(header_name)
        if raw_header is not None and (expected is None or raw_header.strip() != expected):
            return (
                "header",
                header_name,
                raw_header.strip(),
                "Client-supplied tenant headers cannot override the active session organization.",
            )

    raw_query_org = request.query_params.get("org_id")
    if raw_query_org is not None and (expected is None or raw_query_org.strip() != expected):
        return (
            "query",
            "org_id",
            raw_query_org.strip(),
            "Query parameter 'org_id' cannot override the active session organization.",
        )
    return None


def reject_forged_tenant_override(request: Request, session_org_id: uuid.UUID | None) -> None:
    """Fail closed if client-supplied headers or query parameters attempt cross-tenant override."""
    tamper = _find_forged_tenant_override(request, session_org_id)
    if tamper is not None:
        raise TenantContextError(tamper[3])


async def reject_forged_tenant_override_or_audit(
    *,
    request: Request,
    session_org_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    auth_repo: Any,
    settings: Any,
) -> None:
    """Reject forged tenant overrides with 403 and persist a durable denied audit row."""
    tamper = _find_forged_tenant_override(request, session_org_id)
    if tamper is None:
        return
    source, field_name, submitted, detail = tamper
    from app.core.permissions import record_denied_audit_event

    await record_denied_audit_event(
        request=request,
        auth_repo=auth_repo,
        settings=settings,
        org_id=session_org_id,
        actor_user_id=actor_user_id,
        action="tenant.tamper",
        target_type="tenant_context",
        target_id=submitted[:120] or None,
        diff_summary={
            "source": source,
            "field": field_name,
            "route": f"{request.method} {request.url.path}",
        },
    )
    raise TenantContextError(detail)


def resolve_tenant_context(request: Request, auth: AuthenticatedSession) -> TenantContext:
    """Derive TenantContext strictly from verified AuthenticatedSession and bind request state."""
    if auth.active_org_id is None or not auth.role:
        raise TenantContextError("Authenticated session has no active organization context.")
    reject_forged_tenant_override(request, auth.active_org_id)
    ctx = TenantContext(
        org_id=auth.active_org_id,
        user_id=auth.user.id,
        role=auth.role,
        membership_status="active",
        source="session",
    )
    request.state.tenant_context = ctx
    request.state.active_org_id = ctx.org_id
    return ctx


async def resolve_tenant_context_or_audit(
    *,
    request: Request,
    auth: AuthenticatedSession,
    auth_repo: Any,
    settings: Any,
) -> TenantContext:
    """Resolve server-verified TenantContext and durably audit missing/tampered context."""
    await reject_forged_tenant_override_or_audit(
        request=request,
        session_org_id=auth.active_org_id,
        actor_user_id=auth.user.id,
        auth_repo=auth_repo,
        settings=settings,
    )
    if auth.active_org_id is None or not auth.role:
        from app.core.permissions import record_denied_audit_event

        await record_denied_audit_event(
            request=request,
            auth_repo=auth_repo,
            settings=settings,
            org_id=None,
            actor_user_id=auth.user.id,
            action="tenant.tamper",
            target_type="tenant_context",
            target_id=None,
            diff_summary={
                "source": "session",
                "field": "active_org_id",
                "route": f"{request.method} {request.url.path}",
            },
        )
        raise TenantContextError("Authenticated session has no active organization context.")
    return resolve_tenant_context(request, auth)


class TenantContextMiddleware(BaseHTTPMiddleware):
    """Initialize and clear per-request tenant state so unverified headers never take effect."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request.state.tenant_context = None
        request.state.active_org_id = None
        try:
            return await call_next(request)
        finally:
            request.state.tenant_context = None
            request.state.active_org_id = None


def _get_session_for_tenant_dep() -> Any:
    from app.auth.router import get_current_session

    return get_current_session


def _get_auth_repo_for_tenant_dep() -> Any:
    from app.auth.router import get_auth_repository

    return get_auth_repository


def _get_settings_for_tenant_dep() -> Any:
    from app.deps import get_app_settings

    return get_app_settings


async def require_tenant_context(
    request: Request,
    auth: AuthenticatedSession = Depends(_get_session_for_tenant_dep()),
    auth_repo: Any = Depends(_get_auth_repo_for_tenant_dep()),
    settings: Any = Depends(_get_settings_for_tenant_dep()),
) -> TenantContext:
    """FastAPI dependency returning verified server-bound TenantContext."""
    return await resolve_tenant_context_or_audit(
        request=request,
        auth=auth,
        auth_repo=auth_repo,
        settings=settings,
    )


@asynccontextmanager
async def tenant_session_scope(
    session_factory: async_sessionmaker[AsyncSession],
    org_id: uuid.UUID,
) -> AsyncIterator[AsyncSession]:
    """Open an explicit DB transaction bound to `org_id` via `SET LOCAL app.org_id`."""
    if not isinstance(org_id, uuid.UUID):
        raise TenantContextError("Tenant session scope requires a valid organization UUID.")
    async with session_scope(session_factory) as session:
        await set_tenant_context(session, org_id)
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise
        else:
            if session.is_active and session.in_transaction():
                await clear_tenant_context(session)


class TenantScopedRepository[ModelT]:
    """Base repository enforcing both ORM org_id predicates and PostgreSQL SET LOCAL app.org_id."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID) -> None:
        if not isinstance(org_id, uuid.UUID):
            raise TenantContextError(
                "TenantScopedRepository requires a non-null organization UUID."
            )
        self._session = session
        self._org_id = org_id

    @property
    def org_id(self) -> uuid.UUID:
        """Return the locked organization UUID for this repository instance."""
        return self._org_id

    @property
    def session(self) -> AsyncSession:
        """Return the underlying SQLAlchemy async session."""
        return self._session

    async def ensure_rls_context(self) -> None:
        """Bind transaction-local app.org_id before issuing any tenant SQL statement."""
        await set_tenant_context(self._session, self._org_id)

    def scope_query[SelectT](self, model: type[ModelT], stmt: SelectT) -> SelectT:
        """Apply explicit `model.org_id == self._org_id` defense-in-depth filter."""
        org_col = getattr(model, "org_id", None)
        if org_col is None:
            raise TenantContextError(
                f"Model {model.__name__} does not define a tenant 'org_id' column."
            )
        return cast(SelectT, cast(Any, stmt).where(org_col == self._org_id))

    async def list_scoped(
        self,
        model: type[ModelT],
        *criteria: Any,
        order_by: Any = None,
        limit: int = 100,
    ) -> list[ModelT]:
        """List tenant rows strictly scoped to `self.org_id`."""
        await self.ensure_rls_context()
        stmt = self.scope_query(model, select(model).where(*criteria))
        if order_by is not None:
            stmt = stmt.order_by(order_by)
        stmt = stmt.limit(max(1, min(limit, 500)))
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_scoped_by_id(
        self,
        model: type[ModelT],
        record_id: uuid.UUID,
    ) -> ModelT | None:
        """Fetch a single tenant entity by primary key within `self.org_id`."""
        await self.ensure_rls_context()
        id_col = getattr(model, "id", None)
        if id_col is None:
            raise TenantContextError(f"Model {model.__name__} does not define an 'id' column.")
        stmt = self.scope_query(model, select(model).where(id_col == record_id))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_scoped(self, entity: ModelT) -> ModelT:
        """Validate entity org_id matches repository org_id, bind RLS, add and flush."""
        entity_org = getattr(entity, "org_id", None)
        if entity_org != self._org_id:
            raise TenantContextError(
                "Refused write for entity whose org_id does not match active tenant context."
            )
        await self.ensure_rls_context()
        self._session.add(entity)
        await self._session.flush()
        return entity


def tenant_tables_missing_rls(metadata: MetaData) -> list[str]:
    """Verify every SQLAlchemy table carrying an `org_id` column is registered for RLS."""
    missing: list[str] = []
    for table_name, table in sorted(metadata.tables.items()):
        if "org_id" in table.columns and table_name not in TENANT_TABLE_NAMES:
            missing.append(table_name)
    return missing


def _extract_constant_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _extract_constant_str(node.left)
        right = _extract_constant_str(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _extract_raw_sql_arg(node: ast.Call, func_name: str) -> ast.AST | None:
    if node.args:
        return node.args[0]
    kw_names = ("text", "sql") if func_name == "text" else ("statement", "stmt", "sql")
    for kw in node.keywords:
        if kw.arg in kw_names:
            return kw.value
    return None


def find_raw_tenant_text_queries(
    app_dir: Path,
    *,
    tenant_tables: frozenset[str] = TENANT_TABLE_NAMES,
) -> list[str]:
    """Inspect modules under `app_dir` and report raw text()/exec_driver_sql on tenant tables."""
    violations: list[str] = []
    if not app_dir.exists():
        return violations

    table_patterns = {
        table_name: re.compile(rf"\b{re.escape(table_name)}\b", re.IGNORECASE)
        for table_name in sorted(tenant_tables)
    }

    for py_file in sorted(app_dir.rglob("*.py")):
        rel_subpath = py_file.relative_to(app_dir).as_posix()
        if rel_subpath in _SAFE_DB_RELATIVE_PATHS:
            continue
        source = py_file.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name: str | None = None
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name not in {"text", "exec_driver_sql"}:
                continue

            sql_arg = _extract_raw_sql_arg(node, func_name)
            if sql_arg is None:
                continue

            sql_text = _extract_constant_str(sql_arg)
            rel_path = py_file.as_posix()
            if sql_text is None:
                violations.append(
                    f"{rel_path}:{node.lineno}: dynamic {func_name}() SQL expression is prohibited"
                )
                continue

            if func_name == "text" and _SECURITY_DEFINER_PATTERN.match(sql_text):
                continue

            for table_name, pattern in table_patterns.items():
                if pattern.search(sql_text):
                    violations.append(
                        f"{rel_path}:{node.lineno}: {func_name}() references tenant table "
                        f"'{table_name}'"
                    )
    return violations
