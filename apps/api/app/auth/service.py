"""Business logic for CNV-009 registration, verification, login, logout, and sessions."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy.exc import IntegrityError

from app.auth.email import EmailDeliveryError, EmailSandboxRestrictedError, EmailSender
from app.auth.repository import AuditEventInput, AuthRepository, SessionRecord, UserRecord
from app.auth.security import (
    PasswordService,
    derive_session_csrf_token,
    generate_opaque_token,
    hash_metadata,
    hash_token,
    normalize_email,
    validate_password_policy,
)
from app.config import Settings
from app.errors import ProblemError

_REGISTER_MESSAGE = (
    "Registration accepted. If the email is eligible, check your configured "
    "verification delivery channel to activate your account."
)
_RESEND_VERIFY_MESSAGE = (
    "If an unverified account exists for this email address, a fresh "
    "verification link has been dispatched via the configured email channel."
)
_RESET_REQUEST_MESSAGE = (
    "If an eligible account exists for this email address, password reset "
    "instructions have been dispatched via the configured email channel."
)


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    """Validated request authentication context derived from server-side session."""

    session: SessionRecord
    user: UserRecord
    active_org_id: uuid.UUID | None
    role: str | None
    csrf_token: str


def _auth_failed_error(detail: str = "Invalid credentials or unverified account.") -> ProblemError:
    return ProblemError(
        status=401,
        title="Authentication failed",
        detail=detail,
        problem_type="auth-failed",
    )


def _auth_required_error() -> ProblemError:
    return ProblemError(
        status=401,
        title="Authentication required",
        detail="A valid active session is required.",
        problem_type="auth-required",
    )


class AuthService:
    """Orchestrates registration, email verification, session lifecycle, and audit logging."""

    def __init__(
        self,
        *,
        settings: Settings,
        password_service: PasswordService,
        email_sender: EmailSender,
    ) -> None:
        from app.core.audit import AuditService

        self._settings = settings
        self._password_service = password_service
        self._email_sender = email_sender
        self._audit = AuditService(settings=settings)

    async def _record_audit(self, repo: AuthRepository, event: AuditEventInput) -> None:
        from app.core.audit import RepositoryAuditAdapter

        await self._audit.record(RepositoryAuditAdapter(repo), event)

    async def register_owner(
        self,
        *,
        repo: AuthRepository,
        email: str,
        password: str,
        organization_name: str,
        industry: str,
        request_id: str,
        client_ip: str | None,
    ) -> str:
        """Register an owner and organization atomically without enumerating existing emails."""
        normalized_email = normalize_email(email)
        validate_password_policy(password)
        cleaned_org = organization_name.strip()
        if len(cleaned_org) < 2:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="organization_name: must contain at least 2 non-whitespace characters",
                problem_type="validation",
            )
        cleaned_industry = industry.strip() or "general"
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)

        existing = await repo.get_user_by_email(normalized_email)
        if existing is not None:
            # Equalize password-hashing work and never create a duplicate account (B-02).
            await asyncio.to_thread(self._password_service.dummy_verify, password)
            org_id, _ = await repo.resolve_default_org_and_role(user_id=existing.id)
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=org_id,
                    actor_user_id=existing.id,
                    action="auth.register.duplicate",
                    target_type="user",
                    target_id=str(existing.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                )
            )
            await repo.commit()
            return _REGISTER_MESSAGE

        password_hash = await asyncio.to_thread(self._password_service.hash_password, password)
        raw_token = generate_opaque_token()
        token_hash = hash_token(raw_token)
        expires_at = datetime.now(UTC) + timedelta(
            hours=self._settings.email_verification_ttl_hours
        )

        try:
            await repo.create_owner_registration(
                org_name=cleaned_org,
                industry=cleaned_industry,
                email=normalized_email,
                password_hash=password_hash,
                token_hash=token_hash,
                token_expires_at=expires_at,
                request_id=request_id,
                ip_hash=ip_hash,
            )
        except IntegrityError:
            # Handle concurrent duplicate-email registration race without enumerating or 500ing
            return _REGISTER_MESSAGE

        base_url = self._settings.app_base_url.rstrip("/")
        verification_url = f"{base_url}/verify-email?token={quote(raw_token, safe='')}"
        try:
            await self._email_sender.send_verification_email(
                to_email=normalized_email,
                verification_url=verification_url,
                expires_at=expires_at,
            )
        except EmailSandboxRestrictedError as exc:
            raise ProblemError(
                status=503,
                title="External email delivery unavailable",
                detail=(
                    "Automated verification emails are limited to approved sandbox addresses "
                    "during Free Public Beta. No account was created; explore the public "
                    "interactive demo instead."
                ),
                problem_type="email-sandbox-restricted",
            ) from exc
        except EmailDeliveryError as exc:
            raise ProblemError(
                status=503,
                title="Verification delivery unavailable",
                detail="Unable to dispatch verification message; please retry later.",
                problem_type="email-delivery-failed",
            ) from exc

        await repo.commit()
        return _REGISTER_MESSAGE

    async def resend_verification_email(
        self,
        *,
        repo: AuthRepository,
        email: str,
        request_id: str,
        client_ip: str | None,
    ) -> str:
        """Issue a fresh verification token for an unverified user without enumerating."""
        normalized_email = normalize_email(email)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        now = datetime.now(UTC)

        user = await repo.get_user_by_email(normalized_email)
        if user is None or user.email_verified_at is not None:
            await asyncio.to_thread(self._password_service.dummy_verify, normalized_email)
            org_id: uuid.UUID | None = None
            if user is not None:
                org_id, _ = await repo.resolve_default_org_and_role(user_id=user.id)
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=org_id,
                    actor_user_id=user.id if user is not None else None,
                    action="auth.verify_email.resend",
                    target_type="user",
                    target_id=str(user.id) if user is not None else None,
                    result="success",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={"eligible": False},
                ),
            )
            await repo.commit()
            return _RESEND_VERIFY_MESSAGE

        raw_token = generate_opaque_token()
        expires_at = now + timedelta(hours=self._settings.email_verification_ttl_hours)
        await repo.replace_email_verification_token(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
            now=now,
        )
        org_id, _ = await repo.resolve_default_org_and_role(user_id=user.id)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=user.id,
                action="auth.verify_email.resend",
                target_type="user",
                target_id=str(user.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"eligible": True},
            ),
        )

        base_url = self._settings.app_base_url.rstrip("/")
        verification_url = f"{base_url}/verify-email?token={quote(raw_token, safe='')}"
        try:
            await self._email_sender.send_verification_email(
                to_email=user.email,
                verification_url=verification_url,
                expires_at=expires_at,
            )
        except EmailSandboxRestrictedError as exc:
            raise ProblemError(
                status=503,
                title="External email delivery unavailable",
                detail=(
                    "Automated verification emails are limited to approved sandbox addresses "
                    "during Free Public Beta."
                ),
                problem_type="email-sandbox-restricted",
            ) from exc
        except EmailDeliveryError as exc:
            raise ProblemError(
                status=503,
                title="Verification delivery unavailable",
                detail="Unable to dispatch verification message; please retry later.",
                problem_type="email-delivery-failed",
            ) from exc

        await repo.commit()
        return _RESEND_VERIFY_MESSAGE

    async def verify_email(
        self,
        *,
        repo: AuthRepository,
        token: str,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        """Consume a single-use expiring verification token and activate email login."""
        cleaned_token = token.strip()
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        now = datetime.now(UTC)

        user_id: uuid.UUID | None = None
        if cleaned_token:
            user_id = await repo.claim_email_verification_token(
                token_hash=hash_token(cleaned_token),
                now=now,
            )

        if user_id is None:
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=None,
                    actor_user_id=None,
                    action="auth.verify_email",
                    target_type="email_token",
                    target_id=None,
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                )
            )
            await repo.commit()
            raise ProblemError(
                status=400,
                title="Verification failed",
                detail="Verification link is invalid or has expired.",
                problem_type="verification-invalid",
            )

        org_id, _ = await repo.resolve_default_org_and_role(user_id=user_id)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=user_id,
                action="auth.verify_email",
                target_type="user",
                target_id=str(user_id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={},
            )
        )
        await repo.commit()

    async def login(
        self,
        *,
        repo: AuthRepository,
        email: str,
        password: str,
        prior_raw_session_id: str | None,
        request_id: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> tuple[SessionRecord, UserRecord, uuid.UUID | None, str | None, str, str]:
        """Verify credentials, prevent session fixation, and issue a server-side session."""
        normalized_email = normalize_email(email)
        secret_key = self._settings.validated_secret_key
        ip_hash = hash_metadata(client_ip, secret_key)
        ua_hash = hash_metadata(user_agent, secret_key)
        now = datetime.now(UTC)

        user = await repo.get_user_by_email(normalized_email)
        if user is None:
            await asyncio.to_thread(self._password_service.dummy_verify, password)
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=None,
                    actor_user_id=None,
                    action="auth.login",
                    target_type="user",
                    target_id=None,
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={"reason": "invalid_credentials"},
                )
            )
            await repo.commit()
            raise _auth_failed_error()

        password_ok = await asyncio.to_thread(
            self._password_service.verify_password, user.password_hash, password
        )
        if not password_ok or user.email_verified_at is None:
            org_id, _ = await repo.resolve_default_org_and_role(user_id=user.id)
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=org_id,
                    actor_user_id=user.id,
                    action="auth.login",
                    target_type="user",
                    target_id=str(user.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={
                        "reason": "unverified_email" if password_ok else "invalid_credentials"
                    },
                )
            )
            await repo.commit()
            raise _auth_failed_error()

        if self._password_service.needs_rehash(user.password_hash):
            rehashed = await asyncio.to_thread(self._password_service.hash_password, password)
            await repo.update_user_password_hash(
                user.id,
                rehashed,
            )

        # Mitigate session fixation (S-06): revoke any session presented on login and rotate ID.
        if prior_raw_session_id:
            prior_session = await repo.get_session_by_token_hash(hash_token(prior_raw_session_id))
            if prior_session is not None and prior_session.revoked_at is None:
                await repo.revoke_session(prior_session.id, now)

        active_org_id, role_name = await repo.resolve_default_org_and_role(user_id=user.id)
        mfa_required = await repo.has_enabled_mfa(user.id)
        raw_session_id = generate_opaque_token()
        raw_csrf_token = derive_session_csrf_token(raw_session_id, secret_key)
        expires_at = now + timedelta(hours=self._settings.session_absolute_hours)

        session_row = await repo.create_session(
            token_hash=hash_token(raw_session_id),
            user_id=user.id,
            active_org_id=active_org_id,
            csrf_token_hash=hash_token(raw_csrf_token),
            now=now,
            expires_at=expires_at,
            ip_hash=ip_hash,
            user_agent_hash=ua_hash,
            mfa_pending=mfa_required,
            mfa_verified_at=None,
        )
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=active_org_id,
                actor_user_id=user.id,
                action="auth.login",
                target_type="session",
                target_id=str(session_row.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"mfa_required": mfa_required},
            )
        )
        await repo.commit()
        return session_row, user, active_org_id, role_name, raw_session_id, raw_csrf_token

    async def authenticate_session(
        self,
        *,
        repo: AuthRepository,
        raw_session_id: str | None,
        allow_mfa_pending: bool = False,
    ) -> AuthenticatedSession:
        """Validate session cookie, revocation, idle timeout, and absolute lifetime."""
        if not raw_session_id or not raw_session_id.strip():
            raise _auth_required_error()

        cleaned_sid = raw_session_id.strip()
        session_row = await repo.get_session_by_token_hash(hash_token(cleaned_sid))
        if session_row is None or session_row.revoked_at is not None:
            raise _auth_required_error()

        now = datetime.now(UTC)
        idle_cutoff = now - timedelta(minutes=self._settings.session_idle_minutes)
        if session_row.expires_at <= now or session_row.last_seen_at < idle_cutoff:
            await repo.revoke_session(session_row.id, now)
            await repo.commit()
            raise _auth_required_error()

        user = await repo.get_user_by_id(session_row.user_id)
        if user is None or user.email_verified_at is None:
            raise _auth_required_error()

        if session_row.mfa_pending and not allow_mfa_pending:
            raise ProblemError(
                status=403,
                title="MFA required",
                detail="Multi-factor authentication verification is required.",
                problem_type="mfa-required",
            )

        active_org_id, role_name = await repo.resolve_default_org_and_role(
            user_id=user.id,
            org_id=session_row.active_org_id,
        )
        await repo.touch_session(session_row.id, now)
        await repo.commit()
        csrf_token = derive_session_csrf_token(
            cleaned_sid,
            self._settings.validated_secret_key,
        )
        return AuthenticatedSession(
            session=session_row,
            user=user,
            active_org_id=active_org_id,
            role=role_name,
            csrf_token=csrf_token,
        )

    async def logout(
        self,
        *,
        repo: AuthRepository,
        auth: AuthenticatedSession,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        """Immediately revoke the current server-side session and emit an audit entry."""
        now = datetime.now(UTC)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await repo.revoke_session(auth.session.id, now)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.logout",
                target_type="session",
                target_id=str(auth.session.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={},
            )
        )
        await repo.commit()

    async def logout_all(
        self,
        *,
        repo: AuthRepository,
        auth: AuthenticatedSession,
        request_id: str,
        client_ip: str | None,
    ) -> int:
        """Immediately revoke all sessions belonging to the authenticated user."""
        now = datetime.now(UTC)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        revoked_count = await repo.revoke_all_user_sessions(user_id=auth.user.id, now=now)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.logout_all",
                target_type="session",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"revoked_count": revoked_count},
            )
        )
        await repo.commit()
        return revoked_count

    async def request_password_reset(
        self,
        *,
        repo: AuthRepository,
        email: str,
        request_id: str,
        client_ip: str | None,
    ) -> str:
        """Issue a single-use 15-minute reset token if user exists without disclosing existence."""
        normalized_email = normalize_email(email)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        now = datetime.now(UTC)

        user = await repo.get_user_by_email(normalized_email)
        if user is None:
            # Equalize hashing/lookup timing and never dispatch email for unknown addresses.
            await asyncio.to_thread(self._password_service.dummy_verify, normalized_email)
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=None,
                    actor_user_id=None,
                    action="auth.password_reset.request",
                    target_type="user",
                    target_id=None,
                    result="success",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                )
            )
            await repo.commit()
            return _RESET_REQUEST_MESSAGE

        raw_token = generate_opaque_token()
        expires_at = now + timedelta(minutes=self._settings.email_reset_ttl_minutes)
        await repo.create_password_reset_token(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
        )

        org_id, _ = await repo.resolve_default_org_and_role(user_id=user.id)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=user.id,
                action="auth.password_reset.request",
                target_type="user",
                target_id=str(user.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={},
            )
        )

        base_url = self._settings.app_base_url.rstrip("/")
        reset_url = f"{base_url}/reset-password?token={quote(raw_token, safe='')}"
        try:
            await self._email_sender.send_password_reset_email(
                to_email=user.email,
                reset_url=reset_url,
                expires_at=expires_at,
            )
        except EmailSandboxRestrictedError as exc:
            raise ProblemError(
                status=503,
                title="External email delivery unavailable",
                detail=(
                    "Automated password reset emails are limited to approved sandbox addresses "
                    "during Free Public Beta."
                ),
                problem_type="email-sandbox-restricted",
            ) from exc
        except EmailDeliveryError as exc:
            raise ProblemError(
                status=503,
                title="Reset delivery unavailable",
                detail="Unable to dispatch reset message; please retry later.",
                problem_type="email-delivery-failed",
            ) from exc

        await repo.commit()
        return _RESET_REQUEST_MESSAGE

    async def confirm_password_reset(
        self,
        *,
        repo: AuthRepository,
        token: str,
        new_password: str,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        """Consume reset token atomically, update Argon2id password, and revoke all sessions."""
        validate_password_policy(new_password)
        cleaned_token = token.strip()
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        now = datetime.now(UTC)

        new_password_hash = await asyncio.to_thread(
            self._password_service.hash_password, new_password
        )
        user_id: uuid.UUID | None = None
        if cleaned_token:
            user_id = await repo.claim_password_reset_token_and_update_password(
                token_hash=hash_token(cleaned_token),
                new_password_hash=new_password_hash,
                now=now,
            )

        if user_id is None:
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=None,
                    actor_user_id=None,
                    action="auth.password_reset.confirm",
                    target_type="email_token",
                    target_id=None,
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                )
            )
            await repo.commit()
            raise ProblemError(
                status=400,
                title="Password reset failed",
                detail="Password reset link is invalid or has expired.",
                problem_type="reset-invalid",
            )

        org_id, _ = await repo.resolve_default_org_and_role(user_id=user_id)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=user_id,
                action="auth.password_reset.confirm",
                target_type="user",
                target_id=str(user_id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={},
            )
        )
        await repo.commit()

    async def change_password(
        self,
        *,
        repo: AuthRepository,
        auth: AuthenticatedSession,
        current_password: str,
        new_password: str,
        request_id: str,
        client_ip: str | None,
    ) -> int:
        """Verify current password, enforce policy, update Argon2id hash, and revoke sessions."""
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        now = datetime.now(UTC)
        verified = await asyncio.to_thread(
            self._password_service.verify_password,
            auth.user.password_hash,
            current_password,
        )
        if not verified:
            await self._record_audit(
                repo,
                AuditEventInput(
                    org_id=auth.active_org_id,
                    actor_user_id=auth.user.id,
                    action="auth.password_change",
                    target_type="user",
                    target_id=str(auth.user.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={"reason": "invalid_current_password"},
                ),
            )
            await repo.commit()
            raise ProblemError(
                status=400,
                title="Invalid current password",
                detail="Current password is incorrect.",
                problem_type="auth/invalid-current-password",
            )

        validate_password_policy(new_password)
        if new_password == current_password:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="new_password: must differ from current password",
                problem_type="validation",
            )

        new_hash = await asyncio.to_thread(self._password_service.hash_password, new_password)
        await repo.update_user_password_hash(auth.user.id, new_hash)
        revoked_count = await repo.revoke_all_user_sessions(user_id=auth.user.id, now=now)
        await self._record_audit(
            repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.password_change",
                target_type="user",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"revoked_sessions": revoked_count},
            ),
        )
        await repo.commit()
        return revoked_count
