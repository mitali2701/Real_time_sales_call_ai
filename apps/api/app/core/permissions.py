"""Canonical RBAC permission matrix and FastAPI authorization guards (Blueprint Section 6.3)."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any, Final, Protocol

from fastapi import Depends, FastAPI, Request
from fastapi.routing import APIRoute

from app.errors import ProblemError

ALL_ROLES: Final[tuple[str, ...]] = (
    "owner",
    "admin",
    "manager",
    "sales",
    "support",
    "analyst",
    "read_only",
)

ALL_PERMISSIONS: Final[tuple[str, ...]] = (
    "org:read",
    "org:write",
    "org:delete",
    "users:read",
    "users:write",
    "catalog:read",
    "catalog:write",
    "kb:read",
    "kb:write",
    "conv:read",
    "conv:read_all",
    "conv:write",
    "conv:delete",
    "crm:read",
    "crm:write",
    "crm:delete",
    "support:read",
    "support:write",
    "support:delete",
    "wf:read",
    "wf:write",
    "approve",
    "analytics:read",
    "analytics:export",
    "audit:read",
    "assistant:use",
    "privacy:manage",
)

# Canonical role -> permission mapping derived directly from Blueprint Section 6.3 & 6.4.
ROLE_PERMISSIONS: Final[dict[str, frozenset[str]]] = {
    "owner": frozenset(ALL_PERMISSIONS),
    "admin": frozenset(p for p in ALL_PERMISSIONS if p not in {"org:delete", "privacy:manage"}),
    "manager": frozenset(
        {
            "org:read",
            "users:read",
            "catalog:read",
            "catalog:write",
            "kb:read",
            "kb:write",
            "conv:read",
            "conv:read_all",
            "conv:write",
            "conv:delete",
            "crm:read",
            "crm:write",
            "crm:delete",
            "support:read",
            "support:write",
            "support:delete",
            "wf:read",
            "wf:write",
            "approve",
            "analytics:read",
            "analytics:export",
            "assistant:use",
        }
    ),
    "sales": frozenset(
        {
            "catalog:read",
            "kb:read",
            "conv:read",
            "conv:write",
            "crm:read",
            "crm:write",
            "support:read",
            "analytics:read",
            "assistant:use",
        }
    ),
    "support": frozenset(
        {
            "catalog:read",
            "kb:read",
            "conv:read",
            "conv:write",
            "crm:read",
            "support:read",
            "support:write",
            "support:delete",
            "analytics:read",
            "assistant:use",
        }
    ),
    "analyst": frozenset(
        {
            "catalog:read",
            "kb:read",
            "conv:read",
            "conv:read_all",
            "crm:read",
            "support:read",
            "wf:read",
            "analytics:read",
            "analytics:export",
        }
    ),
    "read_only": frozenset(
        {
            "catalog:read",
            "kb:read",
            "conv:read",
            "conv:read_all",
            "crm:read",
            "support:read",
            "analytics:read",
        }
    ),
}

# Permissions that restrict sales/support actors to their own/assigned resources when checked.
_OWN_RESOURCE_SCOPES: Final[dict[tuple[str, str], str]] = {
    ("sales", "conv:read"): "owner",
    ("sales", "conv:write"): "owner",
    ("sales", "crm:read"): "assigned",
    ("sales", "crm:write"): "assigned",
    ("sales", "analytics:read"): "owner",
    ("support", "conv:read"): "owner",
    ("support", "conv:write"): "owner",
    ("support", "analytics:read"): "owner",
}

# Explicit allow-list of intentionally unauthenticated / token-gated public endpoints.
PUBLIC_ROUTE_PATHS: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("GET", "/health"),
        ("GET", "/ready"),
        ("GET", "/api/v1/health"),
        ("GET", "/api/v1/ready"),
        ("POST", "/api/v1/auth/register"),
        ("GET", "/api/v1/auth/verify"),
        ("POST", "/api/v1/auth/verify/resend"),
        ("POST", "/api/v1/auth/login"),
        ("GET", "/api/v1/auth/providers"),
        ("GET", "/api/v1/auth/github/start"),
        ("GET", "/api/v1/auth/github/callback"),
        ("POST", "/api/v1/auth/password-reset/request"),
        ("POST", "/api/v1/auth/forgot-password"),
        ("POST", "/api/v1/auth/password-reset/confirm"),
        ("POST", "/api/v1/auth/reset-password"),
        ("POST", "/api/v1/invitations/accept"),
        ("POST", "/api/v1/invitations/reject"),
        # Starlette/FastAPI built-in documentation routes
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/redoc"),
        ("GET", "/openapi.json"),
    }
)

# Authenticated user-scoped routes that require an active session but not an org permission.
USER_SESSION_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/logout-all"),
        ("POST", "/api/v1/auth/switch-org"),
        ("GET", "/api/v1/auth/mfa/session"),
        ("POST", "/api/v1/auth/mfa/verify"),
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/me/oauth"),
        ("GET", "/api/v1/me/mfa"),
        ("POST", "/api/v1/me/mfa/enroll"),
        ("POST", "/api/v1/me/mfa/confirm"),
        ("POST", "/api/v1/me/mfa/step-up"),
        ("POST", "/api/v1/me/mfa/recovery-codes/regenerate"),
        ("POST", "/api/v1/me/mfa/disable"),
        ("POST", "/api/v1/me/password"),
        ("GET", "/api/v1/me/export"),
        ("GET", "/api/v1/orgs"),
        ("POST", "/api/v1/orgs"),
        ("GET", "/api/v1/industry-templates"),
        ("GET", "/api/v1/industry-templates/{slug}"),
        ("GET", "/api/v1/jobs/{job_id}"),
        ("GET", "/api/v1/notifications"),
        ("POST", "/api/v1/notifications/{notification_id}/read"),
    }
)


class PermissionSubject(Protocol):
    """Protocol representing an authenticated principal evaluated by `can`."""

    @property
    def role(self) -> str | None:
        """Role name inside the active organization, if any."""


@dataclass(frozen=True, slots=True)
class ActorContext:
    """Typed actor snapshot supporting role and ownership-aware permission checks."""

    user_id: uuid.UUID | None
    role: str | None
    active_org_id: uuid.UUID | None = None
    membership_status: str = "active"


def can(
    subject: PermissionSubject | str | None,
    permission: str,
    resource: Any = None,
) -> bool:
    """Evaluate Section 6.3 permission matrix with fail-closed defaults and resource ownership."""
    if not permission or permission not in ALL_PERMISSIONS:
        return False

    role_name: str | None
    actor_user_id: uuid.UUID | None = None
    active_org_id: uuid.UUID | None = None
    if isinstance(subject, str) or subject is None:
        role_name = subject
    else:
        role_name = subject.role
        actor_user_id = getattr(getattr(subject, "user", None), "id", None) or getattr(
            subject, "user_id", None
        )
        active_org_id = getattr(subject, "active_org_id", None)
        membership_status = getattr(subject, "membership_status", "active")
        if membership_status != "active":
            return False

    if not role_name or role_name not in ROLE_PERMISSIONS:
        return False

    if permission not in ROLE_PERMISSIONS[role_name]:
        return False

    if resource is None:
        return True

    resource_org_id = _extract_attr_or_key(resource, "org_id")
    if (
        active_org_id is not None
        and resource_org_id is not None
        and resource_org_id != active_org_id
    ):
        return False

    scope_mode = _OWN_RESOURCE_SCOPES.get((role_name, permission))
    if scope_mode is None:
        return True
    if actor_user_id is None:
        return False

    if scope_mode == "owner":
        owner_id = (
            _extract_attr_or_key(resource, "owner_user_id")
            or _extract_attr_or_key(resource, "owner_id")
            or _extract_attr_or_key(resource, "user_id")
        )
        return bool(owner_id == actor_user_id)

    if scope_mode == "assigned":
        assigned_id = _extract_attr_or_key(resource, "assigned_to") or _extract_attr_or_key(
            resource, "assigned_user_id"
        )
        return bool(assigned_id == actor_user_id)

    return False


def _extract_attr_or_key(obj: Any, field: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(field)
    return getattr(obj, field, None)


async def record_denied_audit_event(
    *,
    request: Request,
    auth_repo: Any,
    settings: Any,
    org_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: str | None,
    diff_summary: dict[str, Any],
) -> None:
    """Persist a 403 denial audit entry via AuditService in an isolated DB session."""
    from app.auth.router import get_auth_repository
    from app.auth.security import extract_client_ip
    from app.core.audit import AuditService, RepositoryAuditAdapter, SqlAuditRepository
    from app.core.db import session_scope
    from app.deps import get_request_id

    client_ip = extract_client_ip(request, settings.trusted_proxy_networks) or "unknown"
    audit_service = AuditService(settings=settings)
    request_id = get_request_id(request)

    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is not None and get_auth_repository not in request.app.dependency_overrides:
        async with session_scope(factory) as iso_session:
            await audit_service.record_security_event(
                SqlAuditRepository(iso_session),
                org_id=org_id,
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                result="denied",
                request_id=request_id,
                client_ip=client_ip,
                diff_summary=diff_summary,
                auto_commit=True,
            )
        return

    await audit_service.record_security_event(
        RepositoryAuditAdapter(auth_repo),
        org_id=org_id,
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result="denied",
        request_id=request_id,
        client_ip=client_ip,
        diff_summary=diff_summary,
        auto_commit=True,
    )


def require_permission(
    permission: str,
) -> Callable[..., Awaitable[Any]]:
    """Create a FastAPI dependency enforcing authenticated org context + RBAC permission."""
    if permission not in ALL_PERMISSIONS:
        raise ValueError(f"Unknown permission '{permission}'.")

    from app.auth.repository import AuthRepository
    from app.auth.router import get_auth_repository, get_current_session
    from app.auth.service import AuthenticatedSession
    from app.config import Settings
    from app.core.tenancy import resolve_tenant_context_or_audit
    from app.deps import get_app_settings

    async def _enforce_permission(
        request: Request,
        auth: AuthenticatedSession = Depends(get_current_session),
        auth_repo: AuthRepository = Depends(get_auth_repository),
        settings: Settings = Depends(get_app_settings),
    ) -> AuthenticatedSession:
        await resolve_tenant_context_or_audit(
            request=request,
            auth=auth,
            auth_repo=auth_repo,
            settings=settings,
        )
        if auth.active_org_id is None or not auth.role or not can(auth, permission):
            await record_denied_audit_event(
                request=request,
                auth_repo=auth_repo,
                settings=settings,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="authz.denied",
                target_type="endpoint",
                target_id=f"{request.method} {request.url.path}",
                diff_summary={"required_permission": permission, "role": auth.role},
            )
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail=f"Missing required permission: {permission}.",
                problem_type="forbidden",
            )
        request.state.required_permission = permission
        return auth

    _enforce_permission._convora_required_permission = permission  # type: ignore[attr-defined]
    return _enforce_permission


def iter_route_dependencies(route: APIRoute) -> Iterable[Any]:
    """Yield flattened FastAPI dependency callables declared on a route and sub-dependencies."""
    seen: set[int] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dep = stack.pop()
        if dep.call is not None:
            ident = id(dep.call)
            if ident not in seen:
                seen.add(ident)
                yield dep.call
        stack.extend(dep.dependencies)


def _iter_api_routes(routes: Iterable[Any], prefix: str = "") -> Iterable[tuple[str, APIRoute]]:
    """Recursively yield `(full_path, APIRoute)` including FastAPI 0.165+ `_IncludedRouter`s."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield f"{prefix}{route.path}", route
            continue
        inner_router = getattr(route, "original_router", None)
        if inner_router is not None:
            ctx = getattr(route, "include_context", None)
            sub_prefix = f"{prefix}{getattr(ctx, 'prefix', '')}"
            yield from _iter_api_routes(getattr(inner_router, "routes", ()), sub_prefix)


def find_unprotected_routes(
    application: FastAPI,
    *,
    extra_public_routes: frozenset[tuple[str, str]] = frozenset(),
    extra_user_routes: frozenset[tuple[str, str]] = frozenset(),
) -> list[str]:
    """Return `METHOD PATH` strings for any route missing explicit public/session/RBAC guard."""
    from app.auth.router import get_current_session, get_mfa_pending_or_active_session

    public = PUBLIC_ROUTE_PATHS | extra_public_routes
    user_routes = USER_SESSION_ROUTES | extra_user_routes
    unprotected: list[str] = []

    for full_path, route in _iter_api_routes(application.routes):
        methods = route.methods or {"GET"}
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            key = (method, full_path)
            if key in public:
                continue

            dep_calls = list(iter_route_dependencies(route))
            has_permission = any(
                getattr(call, "_convora_required_permission", None) is not None
                for call in dep_calls
            )
            has_session = any(
                call in (get_current_session, get_mfa_pending_or_active_session)
                for call in dep_calls
            )

            if key in user_routes:
                if not has_session:
                    unprotected.append(f"{method} {full_path} (missing session dependency)")
                continue

            if not has_permission:
                unprotected.append(f"{method} {full_path} (missing require_permission)")

    return unprotected
