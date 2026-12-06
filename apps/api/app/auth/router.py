"""FastAPI routes for CNV-009 registration, verification, login, logout, and /me."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.email import EmailSender
from app.auth.repository import AuthRepository, SqlAuthRepository
from app.auth.schemas import LoginIn, MeOut, MessageOut, RegisterIn, SessionOut
from app.auth.security import PasswordService, extract_client_ip
from app.auth.service import AuthenticatedSession, AuthService
from app.config import Settings
from app.deps import (
    get_app_settings,
    get_db_session,
    get_email_sender,
    get_password_service,
    get_request_id,
)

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
    """Require an active, unrevoked, non-expired HttpOnly cookie session."""
    raw_sid = request.cookies.get(settings.session_cookie_name)
    return await service.authenticate_session(repo=repo, raw_session_id=raw_sid)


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


@auth_router.post("/register", status_code=202, response_model=MessageOut)
async def register(
    payload: RegisterIn,
    request: Request,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
) -> MessageOut:
    """Register an organization and owner user in one atomic transaction (B-01, B-02)."""
    message = await service.register_owner(
        repo=repo,
        email=payload.email,
        password=payload.password,
        organization_name=payload.organization_name,
        industry=payload.industry,
        request_id=get_request_id(request),
        client_ip=extract_client_ip(request),
    )
    return MessageOut(message=message)


@auth_router.get("/verify", status_code=204)
async def verify_email(
    request: Request,
    token: str = Query(min_length=1, max_length=256),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
) -> Response:
    """Consume single-use email verification token and verify account."""
    await service.verify_email(
        repo=repo,
        token=token,
        request_id=get_request_id(request),
        client_ip=extract_client_ip(request),
    )
    return Response(status_code=204)


@auth_router.post("/login", response_model=SessionOut)
async def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Authenticate verified user via Argon2id and start a server-side session."""
    prior_sid = request.cookies.get(settings.session_cookie_name)
    session_row, user, active_org_id, role_name, raw_sid, csrf_token = await service.login(
        repo=repo,
        email=payload.email,
        password=payload.password,
        prior_raw_session_id=prior_sid,
        request_id=get_request_id(request),
        client_ip=extract_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_session_cookie(response, raw_session_id=raw_sid, settings=settings)
    return SessionOut(
        user_id=user.id,
        email=user.email,
        active_org_id=active_org_id,
        role=role_name,
        csrf_token=csrf_token,
        expires_at=session_row.expires_at,
    )


@auth_router.post("/logout", status_code=204)
async def logout(
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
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
        client_ip=extract_client_ip(request),
    )
    resp = Response(status_code=204)
    _clear_session_cookie(resp, settings=settings)
    return resp


@me_router.get("/me", response_model=MeOut)
async def read_me(
    auth: AuthenticatedSession = Depends(get_current_session),
) -> MeOut:
    """Return current authenticated user, active organization, role, and CSRF token."""
    verified_at = auth.user.email_verified_at or datetime.now(UTC)
    return MeOut(
        user_id=auth.user.id,
        email=auth.user.email,
        active_org_id=auth.active_org_id,
        role=auth.role,
        csrf_token=auth.csrf_token,
        email_verified_at=verified_at,
        expires_at=auth.session.expires_at,
    )
