"""GitHub OAuth 2.0 Authorization Code + PKCE flow with encrypted state & anti-takeover."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote, urlencode, urlparse

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict

from app.ai.adapters.base import LLMUnsafeUrlError, validate_public_https_endpoint
from app.auth.repository import (
    AuditEventInput,
    AuthRepository,
    OAuthIdentityRecord,
    SessionRecord,
    UserRecord,
)
from app.auth.router import (
    _resolved_ip,
    _set_session_cookie,
    get_auth_repository,
    get_auth_service,
    get_current_session,
)
from app.auth.security import (
    derive_session_csrf_token,
    generate_opaque_token,
    hash_metadata,
    hash_token,
    normalize_email,
)
from app.auth.service import AuthenticatedSession, AuthService
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.rate_limit import (
    RateLimitService,
    apply_rate_limit_headers,
    get_rate_limit_service,
)
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError, sanitize_log_token

logger = logging.getLogger("convora.auth.oauth")

oauth_router = APIRouter(prefix="/auth", tags=["auth"])
me_oauth_router = APIRouter(prefix="/me", tags=["auth"])

_OAUTH_AAD = b"convora-github-oauth-cookie-v1"
_STATE_TTL_SECONDS = 300
_SAFE_OAUTH_ERRORS: frozenset[str] = frozenset(
    {
        "access_denied",
        "oauth_not_configured",
        "oauth_state_invalid",
        "oauth_provider_failed",
        "github_email_unverified",
        "account_exists_use_password",
        "account_already_linked",
        "link_session_mismatch",
    }
)


class GitHubOAuthError(Exception):
    """Sanitized OAuth error mapped to safe fixed query codes (never exposes tokens/PII)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code if code in _SAFE_OAUTH_ERRORS else "oauth_provider_failed"
        self.detail = detail


@dataclass(frozen=True, slots=True)
class GitHubIdentity:
    """Verified GitHub identity returned strictly from GitHub API."""

    provider_user_id: str
    provider_login: str
    verified_email: str


class AuthProvidersOut(BaseModel):
    """Public non-secret authentication capability discovery response."""

    model_config = ConfigDict(extra="forbid")

    github_oauth_enabled: bool
    max_orgs_per_user: int
    invite_links_enabled: bool = True


class LinkedOAuthIdentityOut(BaseModel):
    """Sanitized linked OAuth provider summary for Security settings."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    provider_login: str
    verified_email: str
    linked_at: datetime


class MeOAuthOut(BaseModel):
    """Authenticated user's OAuth link and password capability status."""

    model_config = ConfigDict(extra="forbid")

    github_oauth_enabled: bool
    has_password: bool
    identities: list[LinkedOAuthIdentityOut]


def _cookie_aes_key(secret_key: str) -> bytes:
    return hashlib.sha256(f"convora-oauth-cookie:{secret_key}".encode()).digest()


def seal_oauth_state(payload: dict[str, Any], *, secret_key: str) -> str:
    """Encrypt and authenticate transient OAuth state + PKCE verifier with AES-256-GCM."""
    nonce = os.urandom(12)
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(_cookie_aes_key(secret_key)).encrypt(nonce, raw, _OAUTH_AAD)
    return base64.urlsafe_b64encode(nonce + ct).rstrip(b"=").decode("ascii")


def unseal_oauth_state(token: str, *, secret_key: str) -> dict[str, Any] | None:
    """Decrypt and verify transient OAuth cookie; return None cleanly on tamper/corruption."""
    cleaned = token.strip()
    if not cleaned:
        return None
    pad = "=" * (-len(cleaned) % 4)
    try:
        raw_bytes = base64.urlsafe_b64decode((cleaned + pad).encode("ascii"))
        if len(raw_bytes) <= 12:
            return None
        nonce, ct = raw_bytes[:12], raw_bytes[12:]
        plaintext = AESGCM(_cookie_aes_key(secret_key)).decrypt(nonce, ct, _OAUTH_AAD)
        loaded = json.loads(plaintext.decode("utf-8"))
        return loaded if isinstance(loaded, dict) else None
    except (ValueError, InvalidTag, UnicodeDecodeError):
        return None


def compute_pkce_challenge(verifier: str) -> str:
    """Compute RFC 7636 S256 URL-safe unpadded SHA-256 PKCE code challenge."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def sanitize_relative_next_path(raw_next: str | None) -> str:
    """Allow only safe relative application routes (prevents open redirects)."""
    cleaned = (raw_next or "").strip()
    if not cleaned or len(cleaned) > 512:
        return "/dashboard"
    if (
        not cleaned.startswith("/")
        or cleaned.startswith("//")
        or "\\" in cleaned
        or any(ord(ch) < 32 for ch in cleaned)
    ):
        return "/dashboard"
    parsed = urlparse(cleaned)
    if parsed.scheme or parsed.netloc:
        return "/dashboard"
    return cleaned


def _validated_oauth_url(raw_url: str, *, env_name: str, resolve_dns: bool = True) -> str:
    try:
        return validate_public_https_endpoint(raw_url, env_name=env_name, resolve_dns=resolve_dns)
    except LLMUnsafeUrlError as exc:
        raise GitHubOAuthError("oauth_not_configured", str(exc)) from exc


class GitHubOAuthClient:
    """Strict HTTPS GitHub OAuth 2.0 + PKCE exchange and identity client."""

    def __init__(
        self,
        *,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        resolve_dns: bool | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._resolve_dns = (transport is None) if resolve_dns is None else resolve_dns

    async def exchange_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> str:
        """Exchange one-time authorization code + PKCE verifier for GitHub OAuth token."""
        token_url = _validated_oauth_url(
            self._settings.github_oauth_token_url,
            env_name="GITHUB_OAUTH_TOKEN_URL",
            resolve_dns=self._resolve_dns,
        )
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        body = {
            "client_id": self._settings.github_oauth_client_id.strip(),
            "client_secret": self._settings.github_oauth_client_secret.get_secret_value().strip(),
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                resp = await client.post(
                    token_url,
                    json=body,
                    headers=headers,
                    follow_redirects=False,
                )
        except httpx.HTTPError as exc:
            logger.warning("github.oauth.token_exchange_http_error type=%s", type(exc).__name__)
            raise GitHubOAuthError(
                "oauth_provider_failed", "GitHub token exchange failed."
            ) from exc

        if resp.status_code != 200:
            logger.warning("github.oauth.token_exchange_rejected status=%s", resp.status_code)
            raise GitHubOAuthError("oauth_provider_failed", "GitHub rejected OAuth code.")

        try:
            payload = resp.json()
        except ValueError as exc:
            raise GitHubOAuthError("oauth_provider_failed", "Invalid token JSON.") from exc

        if not isinstance(payload, dict) or payload.get("error"):
            err_tok = sanitize_log_token(str((payload or {}).get("error") or "token_error"))
            logger.warning("github.oauth.token_error error=%s", err_tok)
            raise GitHubOAuthError("oauth_provider_failed", "GitHub OAuth token error.")

        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise GitHubOAuthError("oauth_provider_failed", "Missing GitHub access token.")
        return access_token.strip()

    async def fetch_verified_identity(self, *, access_token: str) -> GitHubIdentity:
        """Fetch GitHub user ID/login and strictly require a primary verified email."""
        api_base = _validated_oauth_url(
            self._settings.github_oauth_api_base_url,
            env_name="GITHUB_OAUTH_API_BASE_URL",
            resolve_dns=self._resolve_dns,
        ).rstrip("/")
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                user_resp = await client.get(
                    f"{api_base}/user", headers=headers, follow_redirects=False
                )
                emails_resp = await client.get(
                    f"{api_base}/user/emails", headers=headers, follow_redirects=False
                )
        except httpx.HTTPError as exc:
            logger.warning("github.oauth.userinfo_http_error type=%s", type(exc).__name__)
            raise GitHubOAuthError(
                "oauth_provider_failed", "GitHub profile lookup failed."
            ) from exc

        if user_resp.status_code != 200 or emails_resp.status_code != 200:
            logger.warning(
                "github.oauth.userinfo_rejected user_status=%s emails_status=%s",
                user_resp.status_code,
                emails_resp.status_code,
            )
            raise GitHubOAuthError("oauth_provider_failed", "GitHub profile API rejected request.")

        try:
            user_data = user_resp.json()
            emails_data = emails_resp.json()
        except ValueError as exc:
            raise GitHubOAuthError("oauth_provider_failed", "Invalid GitHub profile JSON.") from exc

        if not isinstance(user_data, dict):
            raise GitHubOAuthError("oauth_provider_failed", "Invalid GitHub user response.")
        raw_id = user_data.get("id")
        if raw_id is None or isinstance(raw_id, bool) or not str(raw_id).strip():
            raise GitHubOAuthError("oauth_provider_failed", "Missing GitHub user identifier.")
        provider_user_id = str(raw_id).strip()
        provider_login = str(user_data.get("login") or "").strip()[:128]

        if not isinstance(emails_data, list):
            raise GitHubOAuthError(
                "github_email_unverified",
                "GitHub did not return verified account email addresses.",
            )

        selected_email: str | None = None
        for item in emails_data:
            if (
                isinstance(item, dict)
                and item.get("primary") is True
                and item.get("verified") is True
                and isinstance(item.get("email"), str)
            ):
                selected_email = item["email"]
                break

        if not selected_email:
            raise GitHubOAuthError(
                "github_email_unverified",
                "Your GitHub primary email address must be verified before signing in.",
            )

        try:
            normalized_email = normalize_email(selected_email)
        except ProblemError as exc:
            raise GitHubOAuthError(
                "github_email_unverified",
                "Your verified primary GitHub email format is unusable.",
            ) from exc

        return GitHubIdentity(
            provider_user_id=provider_user_id,
            provider_login=provider_login,
            verified_email=normalized_email,
        )


def _github_redirect_uri(settings: Settings) -> str:
    return f"{settings.app_base_url.rstrip('/')}{settings.api_v1_prefix}/auth/github/callback"


def _clear_oauth_cookie(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.oauth_cookie_name,
        path="/",
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def _frontend_error_redirect(
    *,
    settings: Settings,
    code: str,
    target_path: str = "/login",
) -> RedirectResponse:
    safe_code = code if code in _SAFE_OAUTH_ERRORS else "oauth_provider_failed"
    base = settings.app_base_url.rstrip("/")
    resp = RedirectResponse(
        url=f"{base}{target_path}?oauth_error={quote(safe_code, safe='')}",
        status_code=302,
    )
    resp.headers["Cache-Control"] = "no-store"
    _clear_oauth_cookie(resp, settings=settings)
    return resp


async def _optional_authenticated_session(
    request: Request,
    repo: AuthRepository,
    service: AuthService,
    settings: Settings,
) -> AuthenticatedSession | None:
    raw_sid = request.cookies.get(settings.session_cookie_name)
    if not raw_sid or not raw_sid.strip():
        return None
    try:
        return await service.authenticate_session(repo=repo, raw_session_id=raw_sid)
    except ProblemError:
        return None


async def _issue_oauth_session(
    *,
    repo: AuthRepository,
    settings: Settings,
    user: UserRecord,
    prior_raw_sid: str | None,
    ip_hash: str | None,
    ua_hash: str | None,
    now: datetime,
) -> tuple[SessionRecord, str, uuid.UUID | None]:
    if prior_raw_sid and prior_raw_sid.strip():
        old = await repo.get_session_by_token_hash(hash_token(prior_raw_sid.strip()))
        if old is not None and old.revoked_at is None:
            await repo.revoke_session(old.id, now)

    default_org_id, _ = await repo.resolve_default_org_and_role(user_id=user.id)
    mfa_enabled = await repo.has_enabled_mfa(user.id)
    secret_key = settings.validated_secret_key
    raw_sid = generate_opaque_token()
    csrf_tok = derive_session_csrf_token(raw_sid, secret_key)
    expires_at = now + timedelta(hours=settings.session_absolute_hours)
    session_row = await repo.create_session(
        token_hash=hash_token(raw_sid),
        user_id=user.id,
        active_org_id=default_org_id,
        csrf_token_hash=hash_token(csrf_tok),
        now=now,
        expires_at=expires_at,
        ip_hash=ip_hash,
        user_agent_hash=ua_hash,
        mfa_pending=mfa_enabled,
        mfa_verified_at=None,
    )
    return session_row, raw_sid, default_org_id


@oauth_router.get("/providers", response_model=AuthProvidersOut)
async def list_auth_providers(
    settings: Settings = Depends(get_app_settings),
) -> AuthProvidersOut:
    """Return non-sensitive auth capability flags (never exposes OAuth secrets or IDs)."""
    return AuthProvidersOut(
        github_oauth_enabled=settings.github_oauth_configured,
        max_orgs_per_user=settings.max_orgs_per_user,
        invite_links_enabled=True,
    )


@oauth_router.get(
    "/github/start",
    responses={
        302: {"description": "Redirect to GitHub authorization screen"},
        401: {"description": "Authenticated session required for account linking"},
        429: {"description": "Rate limit exceeded"},
        503: {"description": "GitHub OAuth not configured"},
    },
)
async def github_oauth_start(
    request: Request,
    next: str = Query(default="/dashboard", max_length=512),
    mode: Literal["login", "link"] = Query(default="login"),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> RedirectResponse:
    """Initiate GitHub OAuth 2.0 Authorization Code + PKCE S256 flow cleanly."""
    if not settings.github_oauth_configured:
        raise ProblemError(
            status=503,
            title="GitHub sign-in unavailable",
            detail="GitHub OAuth is not configured on this environment.",
            problem_type="oauth/not-configured",
        )

    client_ip = _resolved_ip(request, settings) or "unknown"
    decision = await limiter.enforce([("auth_oauth_start", "ip", client_ip)])

    link_user_id: str | None = None
    if mode == "link":
        current_auth = await _optional_authenticated_session(request, repo, service, settings)
        if current_auth is None:
            raise ProblemError(
                status=401,
                title="Authentication required",
                detail="Sign in before linking an external GitHub account.",
                problem_type="auth-required",
            )
        link_user_id = str(current_auth.user.id)

    authorize_base = _validated_oauth_url(
        settings.github_oauth_authorize_url,
        env_name="GITHUB_OAUTH_AUTHORIZE_URL",
        resolve_dns=getattr(request.app.state, "github_oauth_transport", None) is None,
    )
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = compute_pkce_challenge(verifier)
    safe_next = sanitize_relative_next_path(next)
    now_ts = int(datetime.now(UTC).timestamp())
    sealed = seal_oauth_state(
        {
            "state": state,
            "verifier": verifier,
            "next": safe_next,
            "mode": mode,
            "link_user_id": link_user_id,
            "exp": now_ts + _STATE_TTL_SECONDS,
        },
        secret_key=settings.validated_secret_key,
    )
    query = urlencode(
        {
            "client_id": settings.github_oauth_client_id.strip(),
            "redirect_uri": _github_redirect_uri(settings),
            "scope": "read:user user:email",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    resp = RedirectResponse(url=f"{authorize_base}?{query}", status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    apply_rate_limit_headers(resp, decision)
    resp.set_cookie(
        key=settings.oauth_cookie_name,
        value=sealed,
        max_age=_STATE_TTL_SECONDS,
        path="/",
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return resp


@oauth_router.get("/github/callback")
async def github_oauth_callback(
    request: Request,
    code: str | None = Query(default=None, max_length=512),
    state: str | None = Query(default=None, max_length=512),
    error: str | None = Query(default=None, max_length=128),
    repo: AuthRepository = Depends(get_auth_repository),
    service: AuthService = Depends(get_auth_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> RedirectResponse:
    """Validate OAuth state, PKCE verifier, GitHub primary verified email, and issue session."""
    if not settings.github_oauth_configured:
        return _frontend_error_redirect(settings=settings, code="oauth_not_configured")

    client_ip = _resolved_ip(request, settings)
    await limiter.enforce([("auth_oauth_callback", "ip", client_ip or "unknown")])

    if error:
        return _frontend_error_redirect(settings=settings, code="access_denied")

    raw_cookie = request.cookies.get(settings.oauth_cookie_name, "")
    sealed_payload = unseal_oauth_state(raw_cookie, secret_key=settings.validated_secret_key)
    now = datetime.now(UTC)
    if (
        sealed_payload is None
        or not isinstance(sealed_payload.get("state"), str)
        or not isinstance(sealed_payload.get("verifier"), str)
        or not state
        or not code
        or int(sealed_payload.get("exp", 0)) < int(now.timestamp())
        or not hmac.compare_digest(sealed_payload["state"], state.strip())
    ):
        return _frontend_error_redirect(settings=settings, code="oauth_state_invalid")

    mode = str(sealed_payload.get("mode") or "login")
    next_path = sanitize_relative_next_path(
        sealed_payload.get("next") if isinstance(sealed_payload.get("next"), str) else "/dashboard"
    )
    error_target = "/settings/security" if mode == "link" else "/login"

    transport = getattr(request.app.state, "github_oauth_transport", None)
    oauth_client = GitHubOAuthClient(settings=settings, transport=transport)
    try:
        access_token = await oauth_client.exchange_code(
            code=code.strip(),
            redirect_uri=_github_redirect_uri(settings),
            code_verifier=sealed_payload["verifier"],
        )
        identity = await oauth_client.fetch_verified_identity(access_token=access_token)
    except GitHubOAuthError as exc:
        return _frontend_error_redirect(settings=settings, code=exc.code, target_path=error_target)

    secret_key = settings.validated_secret_key
    ip_hash = hash_metadata(client_ip, secret_key)
    ua_hash = hash_metadata(request.headers.get("User-Agent"), secret_key)
    request_id = get_request_id(request)
    audit = AuditService(settings=settings)

    if mode == "link":
        current_auth = await _optional_authenticated_session(request, repo, service, settings)
        expected_uid = sealed_payload.get("link_user_id")
        if current_auth is None or str(current_auth.user.id) != str(expected_uid):
            return _frontend_error_redirect(
                settings=settings,
                code="link_session_mismatch",
                target_path="/settings/security",
            )
        existing_link = await repo.get_oauth_identity(
            provider="github",
            provider_user_id=identity.provider_user_id,
        )
        if existing_link is not None and existing_link.user_id != current_auth.user.id:
            return _frontend_error_redirect(
                settings=settings,
                code="account_already_linked",
                target_path="/settings/security",
            )
        await repo.upsert_oauth_identity(
            user_id=current_auth.user.id,
            provider="github",
            provider_user_id=identity.provider_user_id,
            provider_login=identity.provider_login,
            verified_email=identity.verified_email,
            now=now,
        )
        await audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=current_auth.active_org_id,
                actor_user_id=current_auth.user.id,
                action="auth.oauth.linked",
                target_type="user",
                target_id=str(current_auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"provider": "github"},
            ),
        )
        await repo.commit()
        resp = RedirectResponse(
            url=f"{settings.app_base_url.rstrip('/')}/settings/security?oauth=github_linked",
            status_code=302,
        )
        resp.headers["Cache-Control"] = "no-store"
        _clear_oauth_cookie(resp, settings=settings)
        return resp

    # Login or new verified GitHub registration
    existing_link = await repo.get_oauth_identity(
        provider="github",
        provider_user_id=identity.provider_user_id,
    )
    user: UserRecord
    if existing_link is not None:
        linked_user = await repo.get_user_by_id(existing_link.user_id)
        if linked_user is None or linked_user.email_verified_at is None:
            return _frontend_error_redirect(settings=settings, code="oauth_provider_failed")
        await repo.upsert_oauth_identity(
            user_id=linked_user.id,
            provider="github",
            provider_user_id=identity.provider_user_id,
            provider_login=identity.provider_login,
            verified_email=identity.verified_email,
            now=now,
        )
        user = linked_user
        audit_action = "auth.oauth.login"
    else:
        collision_user = await repo.get_user_by_email(identity.verified_email)
        if collision_user is not None:
            # Fail closed against unlinked email collision / account takeover.
            await audit.record(
                RepositoryAuditAdapter(repo),
                AuditEventInput(
                    org_id=None,
                    actor_user_id=None,
                    action="auth.oauth.conflict",
                    target_type="user",
                    target_id=None,
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={"provider": "github", "reason": "existing_password_account"},
                ),
            )
            await repo.commit()
            return _frontend_error_redirect(settings=settings, code="account_exists_use_password")

        user = await repo.create_verified_oauth_user(
            email=identity.verified_email,
            password_hash=f"!oauth:github:{uuid.uuid4().hex}",
            provider="github",
            provider_user_id=identity.provider_user_id,
            provider_login=identity.provider_login,
            now=now,
        )
        audit_action = "auth.oauth.register"

    session_row, raw_sid, active_org_id = await _issue_oauth_session(
        repo=repo,
        settings=settings,
        user=user,
        prior_raw_sid=request.cookies.get(settings.session_cookie_name),
        ip_hash=ip_hash,
        ua_hash=ua_hash,
        now=now,
    )
    await audit.record(
        RepositoryAuditAdapter(repo),
        AuditEventInput(
            org_id=active_org_id,
            actor_user_id=user.id,
            action=audit_action,
            target_type="user",
            target_id=str(user.id),
            result="success",
            request_id=request_id,
            ip_hash=ip_hash,
            diff_summary={"provider": "github", "mfa_pending": session_row.mfa_pending},
        ),
    )
    await repo.commit()

    base = settings.app_base_url.rstrip("/")
    if session_row.mfa_pending:
        destination = f"{base}/login?mfa=required&from={quote(next_path, safe='')}"
    elif active_org_id is None and not next_path.startswith("/accept-invite"):
        destination = f"{base}/orgs/new"
    else:
        destination = f"{base}{next_path}"

    resp = RedirectResponse(url=destination, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    _clear_oauth_cookie(resp, settings=settings)
    _set_session_cookie(resp, raw_session_id=raw_sid, settings=settings)
    return resp


def _to_linked_out(rec: OAuthIdentityRecord) -> LinkedOAuthIdentityOut:
    return LinkedOAuthIdentityOut(
        provider=rec.provider,
        provider_login=rec.provider_login,
        verified_email=rec.verified_email,
        linked_at=rec.created_at,
    )


@me_oauth_router.get(
    "/oauth",
    response_model=MeOAuthOut,
    responses={401: {"description": "Authentication required"}},
)
async def read_my_oauth_links(
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: AuthRepository = Depends(get_auth_repository),
    settings: Settings = Depends(get_app_settings),
) -> MeOAuthOut:
    """List current user's linked external OAuth providers without sensitive tokens."""
    identities = await repo.list_user_oauth_identities(auth.user.id)
    has_password = not auth.user.password_hash.startswith("!oauth:")
    return MeOAuthOut(
        github_oauth_enabled=settings.github_oauth_configured,
        has_password=has_password,
        identities=[_to_linked_out(item) for item in identities],
    )
