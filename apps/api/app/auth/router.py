"""FastAPI routes for registration, verification, login, password reset, logout, and /me."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.email import EmailSender
from app.auth.repository import AuthRepository, SqlAuthRepository
from app.auth.schemas import (
    LoginIn,
    MeOut,
    MessageOut,
    PasswordChangeIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    RegisterIn,
    ResendVerificationIn,
    SessionOut,
)
from app.auth.security import (
    PasswordService,
    extract_client_ip,
    hash_token,
    normalize_email,
)
from app.auth.service import AuthenticatedSession, AuthService
from app.config import Settings
from app.core.rate_limit import (
    RateLimitDecision,
    RateLimitService,
    apply_rate_limit_headers,
    get_rate_limit_service,
    rate_limit_headers,
)
from app.deps import (
    get_app_settings,
    get_db_session,
    get_email_sender,
    get_password_service,
    get_request_id,
)
from app.errors import ProblemError

auth_router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["auth"])


def get_auth_repository(
    session: AsyncSession = Depends(get_db_session),
) -> AuthRepository:
    """Provide SQL-backed AuthRepository scoped to the current DB session."""
    return SqlAuthRepository(session)


def get_auth_service(
    settings: Settings = Depends(get_app_settings),
    password_service: PasswordService = Depends(get_password_service),
    email_sender: EmailSender = Depends(get_email_sender),
) -> AuthService:
    """Construct AuthService from runtime settings and dependencies."""
    return AuthService(
        settings=settings,
        password_service=password_service,
        email_sender=email_sender,
    )


async def get_current_session(
    request: Request,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthenticatedSession:
    """Require an active, unrevoked, non-expired, MFA-completed HttpOnly cookie session."""
    raw_sid = request.cookies.get(settings.session_cookie_name)
    auth = await service.authenticate_session(repo=repo, raw_session_id=raw_sid)
    from app.core.tenancy import reject_forged_tenant_override_or_audit

    await reject_forged_tenant_override_or_audit(
        request=request,
        session_org_id=auth.active_org_id,
        actor_user_id=auth.user.id,
        auth_repo=repo,
        settings=settings,
    )
    request.state.active_org_id = auth.active_org_id
    return auth


async def get_mfa_pending_or_active_session(
    request: Request,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthenticatedSession:
    """Require a valid server-side session, permitting MFA-pending state for verify/logout."""
    raw_sid = request.cookies.get(settings.session_cookie_name)
    auth = await service.authenticate_session(
        repo=repo, raw_session_id=raw_sid, allow_mfa_pending=True
    )
    from app.core.tenancy import reject_forged_tenant_override_or_audit

    await reject_forged_tenant_override_or_audit(
        request=request,
        session_org_id=auth.active_org_id,
        actor_user_id=auth.user.id,
        auth_repo=repo,
        settings=settings,
    )
    request.state.active_org_id = auth.active_org_id
    return auth


def _set_session_cookie(response: Response, *, raw_session_id: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_id,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite="lax",
        path="/",
        max_age=settings.session_absolute_hours * 3600,
    )


def _clear_session_cookie(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite="lax",
        path="/",
    )


def _resolved_ip(request: Request, settings: Settings) -> str:
    return extract_client_ip(request, settings.trusted_proxy_networks) or "unknown"


async def _record_rate_limit_audit(
    *,
    repo: AuthRepository,
    request: Request,
    settings: Settings,
    policy_group: str,
    client_ip: str,
) -> None:
    from app.core.audit import AuditService, RepositoryAuditAdapter

    await AuditService(settings=settings).record_security_event(
        RepositoryAuditAdapter(repo),
        org_id=None,
        actor_user_id=None,
        action="auth.rate_limited",
        target_type="rate_limit",
        target_id=policy_group,
        result="denied",
        request_id=get_request_id(request),
        client_ip=client_ip,
        diff_summary={"policy_group": policy_group},
        auto_commit=True,
    )


async def _enforce_or_audit(
    *,
    checks: list[tuple[str, str, str]],
    policy_group: str,
    request: Request,
    settings: Settings,
    limiter: RateLimitService,
    repo: AuthRepository,
    client_ip: str,
) -> RateLimitDecision:
    try:
        return await limiter.enforce(checks)
    except ProblemError as exc:
        if exc.status == 429:
            await _record_rate_limit_audit(
                repo=repo,
                request=request,
                settings=settings,
                policy_group=policy_group,
                client_ip=client_ip,
            )
        raise


@auth_router.post(
    "/register",
    status_code=202,
    response_model=MessageOut,
    responses={
        422: {"description": "Validation failed"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def register(
    payload: RegisterIn,
    request: Request,
    response: Response,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Register an organization and owner user in one atomic transaction (B-01, B-02)."""
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[("auth_register", "ip", client_ip)],
        policy_group="auth_register",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=repo,
        client_ip=client_ip,
    )
    message = await service.register_owner(
        repo=repo,
        email=payload.email,
        password=payload.password,
        organization_name=payload.organization_name,
        industry=payload.industry,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return MessageOut(message=message)


@auth_router.post(
    "/verify/resend",
    status_code=202,
    response_model=MessageOut,
    responses={
        422: {"description": "Validation failed"},
        429: {"description": "Rate limit exceeded"},
        503: {"description": "Email delivery unavailable"},
    },
)
async def resend_verification(
    payload: ResendVerificationIn,
    request: Request,
    response: Response,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Issue a replacement verification link for unverified accounts with cooldown & rate limits."""
    normalized_email = normalize_email(payload.email)
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_verify_resend_ip", "ip", client_ip),
            ("auth_verify_resend_account", "account", normalized_email),
        ],
        policy_group="auth_verify_resend",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=repo,
        client_ip=client_ip,
    )
    message = await service.resend_verification_email(
        repo=repo,
        email=normalized_email,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return MessageOut(message=message)


@auth_router.get("/verify", status_code=204)
async def verify_email(
    request: Request,
    response: Response,
    token: str = Query(min_length=1, max_length=256),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Consume single-use email verification token and verify account."""
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[("auth_verify", "ip", client_ip)],
        policy_group="auth_verify",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=repo,
        client_ip=client_ip,
    )
    await service.verify_email(
        repo=repo,
        token=token,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    res = Response(status_code=204)
    apply_rate_limit_headers(res, decision)
    return res


@auth_router.post(
    "/login",
    response_model=SessionOut,
    responses={
        401: {"description": "Authentication failed"},
        429: {"description": "Rate limit or login backoff exceeded"},
    },
)
async def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Authenticate verified user via Argon2id, rate limits, and server-side session."""
    normalized_email = normalize_email(payload.email)
    client_ip = _resolved_ip(request, settings)

    try:
        quota_decision = await limiter.check_login_preconditions(
            client_ip=client_ip,
            normalized_email=normalized_email,
        )
    except ProblemError as exc:
        if exc.status == 429:
            await _record_rate_limit_audit(
                repo=repo,
                request=request,
                settings=settings,
                policy_group="auth_login",
                client_ip=client_ip,
            )
        raise

    prior_sid = request.cookies.get(settings.session_cookie_name)
    try:
        session_row, user, active_org_id, role_name, raw_sid, csrf_token = await service.login(
            repo=repo,
            email=normalized_email,
            password=payload.password,
            prior_raw_session_id=prior_sid,
            request_id=get_request_id(request),
            client_ip=client_ip,
            user_agent=request.headers.get("User-Agent"),
        )
    except ProblemError as exc:
        if exc.status == 401:
            failure_decision = await limiter.record_login_failure(
                normalized_email=normalized_email,
            )
            exc.headers = rate_limit_headers(
                failure_decision,
                include_retry_after=not failure_decision.allowed,
            )
        raise

    await limiter.clear_login_failures(normalized_email=normalized_email)
    apply_rate_limit_headers(response, quota_decision)
    _set_session_cookie(response, raw_session_id=raw_sid, settings=settings)
    return SessionOut(
        user_id=user.id,
        email=user.email,
        active_org_id=active_org_id,
        role=role_name,
        csrf_token=csrf_token,
        expires_at=session_row.expires_at,
        mfa_required=session_row.mfa_pending,
        mfa_verified=session_row.mfa_verified_at is not None,
    )


@auth_router.post(
    "/password-reset/request",
    status_code=202,
    response_model=MessageOut,
    responses={
        422: {"description": "Validation failed"},
        429: {"description": "Rate limit exceeded"},
    },
)
@auth_router.post(
    "/forgot-password",
    status_code=202,
    response_model=MessageOut,
    responses={
        422: {"description": "Validation failed"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def request_password_reset(
    payload: PasswordResetRequestIn,
    request: Request,
    response: Response,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Issue single-use password reset token if email exists without disclosing existence."""
    normalized_email = normalize_email(payload.email)
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_reset_request_ip", "ip", client_ip),
            ("auth_reset_request_account", "account", normalized_email),
        ],
        policy_group="auth_reset_request",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=repo,
        client_ip=client_ip,
    )
    message = await service.request_password_reset(
        repo=repo,
        email=normalized_email,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return MessageOut(message=message)


@auth_router.post(
    "/password-reset/confirm",
    status_code=204,
    responses={
        400: {"description": "Invalid or expired reset token"},
        422: {"description": "Password policy or payload validation failed"},
        429: {"description": "Rate limit exceeded"},
    },
)
@auth_router.post(
    "/reset-password",
    status_code=204,
    responses={
        400: {"description": "Invalid or expired reset token"},
        422: {"description": "Password policy or payload validation failed"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def confirm_password_reset(
    payload: PasswordResetConfirmIn,
    request: Request,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Validate token and password, update Argon2id hash, and revoke all user sessions."""
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_reset_confirm_ip", "ip", client_ip),
            ("auth_reset_confirm_token", "token", hash_token(payload.token.strip())),
        ],
        policy_group="auth_reset_confirm",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=repo,
        client_ip=client_ip,
    )
    await service.confirm_password_reset(
        repo=repo,
        token=payload.token,
        new_password=payload.new_password,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    resp = Response(status_code=204)
    apply_rate_limit_headers(resp, decision)
    _clear_session_cookie(resp, settings=settings)
    return resp


@auth_router.post("/logout", status_code=204)
async def logout(
    request: Request,
    auth: AuthenticatedSession = Depends(get_mfa_pending_or_active_session),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Immediately revoke current server-side session after verifying CSRF and origin."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.logout(
        repo=repo,
        auth=auth,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    resp = Response(status_code=204)
    _clear_session_cookie(resp, settings=settings)
    return resp


@auth_router.post(
    "/logout-all",
    status_code=204,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "CSRF failed"},
    },
)
async def logout_all(
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Immediately revoke every active session belonging to the authenticated user."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.logout_all(
        repo=repo,
        auth=auth,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    resp = Response(status_code=204)
    _clear_session_cookie(resp, settings=settings)
    return resp


@me_router.get("/me", response_model=MeOut)
async def read_me(
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: AuthRepository = Depends(get_auth_repository),
) -> MeOut:
    """Return current authenticated user, active organization, role, and CSRF token."""
    verified_at = auth.user.email_verified_at or datetime.now(UTC)
    mfa_enabled = await repo.has_enabled_mfa(auth.user.id)
    return MeOut(
        user_id=auth.user.id,
        email=auth.user.email,
        active_org_id=auth.active_org_id,
        role=auth.role,
        csrf_token=auth.csrf_token,
        email_verified_at=verified_at,
        expires_at=auth.session.expires_at,
        mfa_enabled=mfa_enabled,
        mfa_verified=auth.session.mfa_verified_at is not None,
    )


@me_router.post(
    "/me/password",
    response_model=MessageOut,
    responses={
        400: {"description": "Current password incorrect"},
        401: {"description": "Authentication required"},
        403: {"description": "CSRF validation failed"},
        422: {"description": "Password policy validation failed"},
    },
)
async def change_my_password(
    payload: PasswordChangeIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Verify current password, update Argon2id hash, and revoke all active sessions."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.change_password(
        repo=repo,
        auth=auth,
        current_password=payload.current_password,
        new_password=payload.new_password,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    _clear_session_cookie(response, settings=settings)
    return MessageOut(
        message="Password updated. All active sessions were revoked; please sign in again."
    )
