"""FastAPI routers for organization management, memberships, invitations, and switch-org."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response

from app.auth.csrf import verify_csrf_and_origin
from app.auth.email import EmailSender
from app.auth.mfa import require_step_up_if_mfa_enabled
from app.auth.repository import AuthRepository
from app.auth.router import (
    _resolved_ip,
    _set_session_cookie,
    get_auth_repository,
    get_auth_service,
    get_current_session,
)
from app.auth.schemas import MeExportMembershipOut, MeExportOut, SessionOut
from app.auth.security import PasswordService, hash_token
from app.auth.service import AuthenticatedSession, AuthService
from app.config import Settings
from app.core.permissions import require_permission
from app.core.rate_limit import (
    RateLimitService,
    apply_rate_limit_headers,
    get_rate_limit_service,
)
from app.deps import (
    get_app_settings,
    get_email_sender,
    get_password_service,
    get_request_id,
)
from app.errors import ProblemError
from app.orgs.repository import OrgRepository
from app.orgs.repository import get_org_repository as get_org_repository
from app.orgs.schemas import (
    InvitationAcceptIn,
    InvitationCreateIn,
    InvitationOut,
    InvitationRejectIn,
    MemberOut,
    MemberUpdateIn,
    OrgCreateIn,
    OrgMembershipSummaryOut,
    OrgOut,
    OrgSwitchIn,
    OrgUpdateIn,
)
from app.orgs.service import OrgService

orgs_router = APIRouter(prefix="/orgs", tags=["organizations"])
org_router = APIRouter(prefix="/org", tags=["organizations"])
invitations_router = APIRouter(prefix="/invitations", tags=["invitations"])
org_auth_router = APIRouter(prefix="/auth", tags=["auth"])
me_export_router = APIRouter(tags=["auth"])


@me_export_router.get(
    "/me/export",
    response_model=MeExportOut,
    responses={401: {"description": "Authentication required"}},
)
async def export_my_data(
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: AuthRepository = Depends(get_auth_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
) -> MeExportOut:
    """Export authenticated user's profile and org memberships without credentials or secrets."""
    mfa_enabled = await repo.has_enabled_mfa(auth.user.id)
    memberships = await org_repo.list_user_organizations(auth.user.id)
    return MeExportOut(
        exported_at=datetime.now(UTC),
        user_id=auth.user.id,
        email=auth.user.email,
        email_verified_at=auth.user.email_verified_at,
        mfa_enabled=mfa_enabled,
        active_org_id=auth.active_org_id,
        active_role=auth.role,
        memberships=[
            MeExportMembershipOut(
                org_id=m.org_id,
                organization_name=m.name,
                industry=m.industry,
                role=m.role,
                membership_status=m.membership_status,
            )
            for m in memberships
        ],
    )


# get_org_repository is imported from app.orgs.repository and re-exported here.


def get_org_service(
    settings: Settings = Depends(get_app_settings),
    password_service: PasswordService = Depends(get_password_service),
    email_sender: EmailSender = Depends(get_email_sender),
) -> OrgService:
    """Build OrgService with configured runtime settings and adapters."""
    return OrgService(
        settings=settings,
        password_service=password_service,
        email_sender=email_sender,
    )


async def get_optional_session(
    request: Request,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthenticatedSession | None:
    """Resolve authenticated session when a session cookie is presented; return None otherwise."""
    raw_sid = request.cookies.get(settings.session_cookie_name)
    if not raw_sid or not raw_sid.strip():
        return None
    try:
        return await service.authenticate_session(repo=repo, raw_session_id=raw_sid)
    except ProblemError as exc:
        if exc.status == 401:
            return None
        raise


@org_auth_router.post(
    "/switch-org",
    response_model=SessionOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "CSRF failed"},
        404: {"description": "Organization not found"},
    },
)
async def switch_org(
    payload: OrgSwitchIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_current_session),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Switch active organization via verified membership and rotate session ID (ADR-005)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id, role_name, new_sid, new_csrf, expires_at = await org_service.switch_organization(
        repo=org_repo,
        auth=auth,
        target_org_id=payload.org_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_session_cookie(response, raw_session_id=new_sid, settings=settings)
    return SessionOut(
        user_id=auth.user.id,
        email=auth.user.email,
        active_org_id=org_id,
        role=role_name,
        csrf_token=new_csrf,
        expires_at=expires_at,
        mfa_required=False,
        mfa_verified=auth.session.mfa_verified_at is not None,
    )


@orgs_router.get(
    "",
    response_model=list[OrgMembershipSummaryOut],
    responses={401: {"description": "Authentication required"}},
)
async def list_my_organizations(
    auth: AuthenticatedSession = Depends(get_current_session),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
) -> list[OrgMembershipSummaryOut]:
    """List organizations accessible to the authenticated user."""
    records = await org_service.list_accessible_organizations(repo=org_repo, user_id=auth.user.id)
    return [
        OrgMembershipSummaryOut(
            id=item.org_id,
            name=item.name,
            industry=item.industry,
            status=item.status,
            plan=item.plan,
            role=item.role,
            membership_status=item.membership_status,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )
        for item in records
    ]


@orgs_router.post(
    "",
    status_code=201,
    response_model=OrgOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "CSRF failed or org quota exceeded"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def create_organization(
    payload: OrgCreateIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_current_session),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> OrgOut:
    """Create a new organization with the caller as owner."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    client_ip = _resolved_ip(request, settings)
    decision = await limiter.enforce(
        [
            ("org_create", "ip", client_ip or "unknown"),
            ("org_create", "account", str(auth.user.id)),
        ]
    )
    org = await org_service.create_organization(
        repo=org_repo,
        auth=auth,
        name=payload.name,
        industry=payload.industry,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return OrgOut(
        id=org.id,
        name=org.name,
        industry=org.industry,
        status=org.status,
        plan=org.plan,
        role="owner",
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


def _active_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Missing active organization context.",
            problem_type="forbidden",
        )
    return auth.active_org_id


@org_router.get(
    "",
    response_model=OrgOut,
    responses={401: {"description": "Authentication required"}, 403: {"description": "Forbidden"}},
)
async def get_current_org(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
) -> OrgOut:
    """Retrieve the active organization profile (requires org:read)."""
    org = await org_service.get_current_organization(
        repo=org_repo, org_id=_active_org_id(auth)
    )
    return OrgOut(
        id=org.id,
        name=org.name,
        industry=org.industry,
        status=org.status,
        plan=org.plan,
        role=auth.role,
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


@org_router.put(
    "",
    response_model=OrgOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
    },
)
async def update_current_org(
    payload: OrgUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> OrgOut:
    """Update active organization settings/status (requires org:write + CSRF)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if payload.status == "suspended":
        await require_step_up_if_mfa_enabled(auth=auth, auth_repo=auth_repo, settings=settings)
    org = await org_service.update_current_organization(
        repo=org_repo,
        auth=auth,
        name=payload.name,
        industry=payload.industry,
        status=payload.status,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return OrgOut(
        id=org.id,
        name=org.name,
        industry=org.industry,
        status=org.status,
        plan=org.plan,
        role=auth.role,
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


@org_router.get(
    "/members",
    response_model=list[MemberOut],
    responses={401: {"description": "Authentication required"}, 403: {"description": "Forbidden"}},
)
async def list_org_members(
    auth: AuthenticatedSession = Depends(require_permission("users:read")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
) -> list[MemberOut]:
    """List memberships in the active organization (requires users:read)."""
    members = await org_service.list_members(repo=org_repo, org_id=_active_org_id(auth))
    return [
        MemberOut(
            id=m.id,
            org_id=m.org_id,
            user_id=m.user_id,
            email=m.email,
            role=m.role,
            status=m.status,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m in members
    ]


@org_router.patch(
    "/members/{member_id}",
    response_model=MemberOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Member not found"},
        409: {"description": "Cannot demote or disable last owner"},
    },
)
async def update_org_member(
    member_id: uuid.UUID,
    payload: MemberUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("users:write")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> MemberOut:
    """Update member role or status within active org (requires users:write + CSRF)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    updated = await org_service.update_member(
        repo=org_repo,
        auth=auth,
        member_id=member_id,
        new_role=payload.role,
        new_status=payload.status,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return MemberOut(
        id=updated.id,
        org_id=updated.org_id,
        user_id=updated.user_id,
        email=updated.email,
        role=updated.role,
        status=updated.status,
        created_at=updated.created_at,
        updated_at=updated.updated_at,
    )


@org_router.delete(
    "/members/{member_id}",
    status_code=204,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Member not found"},
        409: {"description": "Cannot remove last owner"},
    },
)
async def remove_org_member(
    member_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("users:write")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Remove a member from the active organization (requires users:write + CSRF)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await org_service.remove_member(
        repo=org_repo,
        auth=auth,
        member_id=member_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=204)


@org_router.get(
    "/invitations",
    response_model=list[InvitationOut],
    responses={401: {"description": "Authentication required"}, 403: {"description": "Forbidden"}},
)
async def list_org_invitations(
    auth: AuthenticatedSession = Depends(require_permission("users:write")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
) -> list[InvitationOut]:
    """List invitations for the active organization (requires users:write per Section 6.4)."""
    invs = await org_service.list_invitations(repo=org_repo, org_id=_active_org_id(auth))
    return [
        InvitationOut(
            id=inv.id,
            org_id=inv.org_id,
            email=inv.email,
            role=inv.role,
            status=inv.status,
            expires_at=inv.expires_at,
            accepted_at=inv.accepted_at,
            created_at=inv.created_at,
        )
        for inv in invs
    ]


@org_router.post(
    "/invitations",
    status_code=201,
    response_model=InvitationOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        409: {"description": "Duplicate membership or pending invitation"},
    },
)
async def create_org_invitation(
    payload: InvitationCreateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("users:write")),
    org_repo: OrgRepository = Depends(get_org_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> InvitationOut:
    """Create and send an expiring hashed invitation email (requires users:write + CSRF)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    inv, invite_url = await org_service.create_invitation_with_delivery(
        repo=org_repo,
        auth_repo=auth_repo,
        auth=auth,
        email=payload.email,
        role_name=payload.role,
        delivery_mode=payload.delivery_mode,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return InvitationOut(
        id=inv.id,
        org_id=inv.org_id,
        email=inv.email,
        role=inv.role,
        status=inv.status,
        expires_at=inv.expires_at,
        accepted_at=inv.accepted_at,
        created_at=inv.created_at,
        delivery_mode=payload.delivery_mode,
        invite_url=invite_url,
    )


@org_router.delete(
    "/invitations/{invitation_id}",
    status_code=204,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Invitation not found"},
    },
)
async def revoke_org_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("users:write")),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Revoke a pending organization invitation (requires users:write + CSRF)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await org_service.revoke_invitation(
        repo=org_repo,
        auth=auth,
        invitation_id=invitation_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=204)


@invitations_router.post(
    "/accept",
    response_model=SessionOut,
    responses={
        400: {"description": "Invalid or expired invitation token"},
        401: {"description": "Existing account verification required"},
        403: {"description": "Signed-in account does not match invitation email"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def accept_invitation(
    payload: InvitationAcceptIn,
    request: Request,
    response: Response,
    current_auth: AuthenticatedSession | None = Depends(get_optional_session),
    org_repo: OrgRepository = Depends(get_org_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    org_service: OrgService = Depends(get_org_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Accept a single-use invitation token and establish session for the invited org."""
    if current_auth is not None:
        verify_csrf_and_origin(
            request,
            expected_csrf_hash=current_auth.session.csrf_token_hash,
            settings=settings,
        )
    client_ip = _resolved_ip(request, settings)
    decision = await limiter.enforce(
        [
            ("org_invite_accept", "ip", client_ip),
            ("org_invite_accept_token", "token", hash_token(payload.token.strip())),
        ]
    )
    sess, org_id, email, role_name, raw_sid, csrf_tok = await org_service.accept_invitation(
        repo=org_repo,
        auth_repo=auth_repo,
        token=payload.token,
        password=payload.password,
        current_auth=current_auth,
        request_id=get_request_id(request),
        client_ip=client_ip,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_session_cookie(response, raw_session_id=raw_sid, settings=settings)
    apply_rate_limit_headers(response, decision)
    return SessionOut(
        user_id=sess.user_id,
        email=email,
        active_org_id=org_id,
        role=role_name,
        csrf_token=csrf_tok,
        expires_at=sess.expires_at,
        mfa_required=sess.mfa_pending,
        mfa_verified=sess.mfa_verified_at is not None,
    )


@invitations_router.post(
    "/reject",
    status_code=204,
    responses={
        400: {"description": "Invalid or expired invitation token"},
        403: {"description": "Signed-in account does not match invitation email"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def reject_invitation(
    payload: InvitationRejectIn,
    request: Request,
    current_auth: AuthenticatedSession | None = Depends(get_optional_session),
    org_repo: OrgRepository = Depends(get_org_repository),
    org_service: OrgService = Depends(get_org_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Decline a pending invitation token safely."""
    if current_auth is not None:
        verify_csrf_and_origin(
            request,
            expected_csrf_hash=current_auth.session.csrf_token_hash,
            settings=settings,
        )
    client_ip = _resolved_ip(request, settings)
    decision = await limiter.enforce(
        [
            ("org_invite_accept", "ip", client_ip),
            ("org_invite_accept_token", "token", hash_token(payload.token.strip())),
        ]
    )
    await org_service.reject_invitation(
        repo=org_repo,
        token=payload.token,
        current_auth=current_auth,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    resp = Response(status_code=204)
    apply_rate_limit_headers(resp, decision)
    return resp
