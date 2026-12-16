"""Auth persistence models, repository protocol, and PostgreSQL implementation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import (
    AuditLog,
    EmailToken,
    MfaCredential,
    OAuthIdentity,
    OAuthState,
    Organization,
    OrganizationMembership,
    Role,
    Session,
    User,
)


@dataclass(frozen=True, slots=True)
class UserRecord:
    """Internal projection of a stored user identity."""

    id: uuid.UUID
    email: str
    password_hash: str
    email_verified_at: datetime | None
    is_platform_admin: bool


@dataclass(frozen=True, slots=True)
class OAuthIdentityRecord:
    """Internal projection of a linked external OAuth identity."""

    id: uuid.UUID
    user_id: uuid.UUID
    provider: str
    provider_user_id: str
    provider_login: str
    verified_email: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OAuthStateRecord:
    """Internal projection of a short-lived single-use OAuth PKCE transaction."""

    id: uuid.UUID
    cookie_hash: str
    state_hash: str
    code_verifier: str
    next_path: str
    mode: str
    link_user_id: uuid.UUID | None
    expires_at: datetime
    consumed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """Internal projection of a server-side session row."""

    id: uuid.UUID
    token_hash: str
    user_id: uuid.UUID
    active_org_id: uuid.UUID | None
    csrf_token_hash: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    mfa_pending: bool = False
    mfa_verified_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AuditEventInput:
    """Non-sensitive audit record payload."""

    org_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    result: str
    request_id: str
    ip_hash: str | None
    diff_summary: dict[str, Any] = field(default_factory=dict)


class AuthRepository(Protocol):
    """Persistence contract for authentication, verification tokens, sessions, and audit logs."""

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        """Fetch user identity by normalized lowercase email."""

    async def get_user_by_id(self, user_id: uuid.UUID) -> UserRecord | None:
        """Fetch user identity by primary key."""

    async def update_user_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        """Persist upgraded Argon2id hash after transparent rehash."""

    async def create_owner_registration(
        self,
        *,
        org_name: str,
        industry: str,
        email: str,
        password_hash: str,
        token_hash: str,
        token_expires_at: datetime,
        request_id: str,
        ip_hash: str | None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """Atomically create org, user, owner membership, verification token, and audit row."""

    async def replace_email_verification_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        """Invalidate prior unused verify_email tokens for user_id and insert replacement."""

    async def claim_email_verification_token(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        """Atomically consume a valid unused email verification token and mark user verified."""

    async def resolve_default_org_and_role(
        self,
        *,
        user_id: uuid.UUID,
        org_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID | None, str | None]:
        """Resolve active organization ID (via SECURITY DEFINER helper if needed) and role."""

    async def create_session(
        self,
        *,
        token_hash: str,
        user_id: uuid.UUID,
        active_org_id: uuid.UUID | None,
        csrf_token_hash: str,
        now: datetime,
        expires_at: datetime,
        ip_hash: str | None,
        user_agent_hash: str | None,
        mfa_pending: bool = False,
        mfa_verified_at: datetime | None = None,
    ) -> SessionRecord:
        """Insert a new hashed server-side session row."""

    async def has_enabled_mfa(self, user_id: uuid.UUID) -> bool:
        """Return True when `user_id` has confirmed TOTP MFA enabled."""

    async def get_session_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        """Look up a server-side session by token hash."""

    async def touch_session(self, session_id: uuid.UUID, now: datetime) -> None:
        """Refresh last_seen_at for idle-timeout enforcement."""

    async def revoke_session(self, session_id: uuid.UUID, now: datetime) -> None:
        """Mark session revoked_at immediately."""

    async def revoke_all_user_sessions(self, *, user_id: uuid.UUID, now: datetime) -> int:
        """Revoke all active sessions belonging to user_id and return count updated."""

    async def create_password_reset_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        """Store a hashed single-use expiring password_reset token."""

    async def claim_password_reset_token_and_update_password(
        self,
        *,
        token_hash: str,
        new_password_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        """Atomically claim reset token, update Argon2id hash, and revoke all user sessions."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Write an append-only audit event cleanly inside RLS or global audit helper."""

    async def get_oauth_identity(
        self,
        *,
        provider: str,
        provider_user_id: str,
    ) -> OAuthIdentityRecord | None:
        """Fetch an OAuth identity link by (provider, provider_user_id)."""

    async def list_user_oauth_identities(self, user_id: uuid.UUID) -> list[OAuthIdentityRecord]:
        """List linked external OAuth identities belonging to user_id."""

    async def create_verified_oauth_user(
        self,
        *,
        email: str,
        password_hash: str,
        provider: str,
        provider_user_id: str,
        provider_login: str,
        now: datetime,
    ) -> UserRecord:
        """Create a verified user + linked OAuthIdentity row atomically (no password login)."""

    async def upsert_oauth_identity(
        self,
        *,
        user_id: uuid.UUID,
        provider: str,
        provider_user_id: str,
        provider_login: str,
        verified_email: str,
        now: datetime,
    ) -> OAuthIdentityRecord:
        """Create or update an explicit OAuth link for user_id without silent takeover."""

    async def create_oauth_state(
        self,
        *,
        cookie_hash: str,
        state_hash: str,
        code_verifier: str,
        next_path: str,
        mode: str,
        link_user_id: uuid.UUID | None,
        expires_at: datetime,
        now: datetime,
    ) -> OAuthStateRecord:
        """Store an ephemeral server-side OAuth PKCE transaction bound to a cookie hash."""

    async def consume_oauth_state(
        self,
        *,
        cookie_hash: str,
        state_hash: str,
        now: datetime,
    ) -> OAuthStateRecord | None:
        """Atomically consume a matching unexpired single-use OAuth PKCE state."""

    async def commit(self) -> None:
        """Commit the current unit of work."""


def _to_oauth_state_record(row: OAuthState) -> OAuthStateRecord:
    return OAuthStateRecord(
        id=row.id,
        cookie_hash=row.cookie_hash,
        state_hash=row.state_hash,
        code_verifier=row.code_verifier,
        next_path=row.next_path,
        mode=row.mode,
        link_user_id=row.link_user_id,
        expires_at=row.expires_at,
        consumed_at=row.consumed_at,
        created_at=row.created_at,
    )


def _to_oauth_identity_record(row: OAuthIdentity) -> OAuthIdentityRecord:
    return OAuthIdentityRecord(
        id=row.id,
        user_id=row.user_id,
        provider=row.provider,
        provider_user_id=row.provider_user_id,
        provider_login=row.provider_login,
        verified_email=row.verified_email,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_user_record(row: User) -> UserRecord:
    return UserRecord(
        id=row.id,
        email=row.email,
        password_hash=row.password_hash,
        email_verified_at=row.email_verified_at,
        is_platform_admin=row.is_platform_admin,
    )


def _to_session_record(row: Session) -> SessionRecord:
    return SessionRecord(
        id=row.id,
        token_hash=row.token_hash,
        user_id=row.user_id,
        active_org_id=row.active_org_id,
        csrf_token_hash=row.csrf_token_hash,
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        mfa_pending=row.mfa_pending,
        mfa_verified_at=row.mfa_verified_at,
    )


class SqlAuthRepository:
    """Async SQLAlchemy repository backed by PostgreSQL + RLS."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        """Fetch user identity by normalized lowercase email."""
        row = (
            await self._session.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()
        return _to_user_record(row) if row is not None else None

    async def get_user_by_id(self, user_id: uuid.UUID) -> UserRecord | None:
        """Fetch user identity by primary key."""
        row = (
            await self._session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        return _to_user_record(row) if row is not None else None

    async def update_user_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        """Persist upgraded Argon2id hash after transparent rehash."""
        await self._session.execute(
            update(User).where(User.id == user_id).values(password_hash=password_hash)
        )

    async def create_owner_registration(
        self,
        *,
        org_name: str,
        industry: str,
        email: str,
        password_hash: str,
        token_hash: str,
        token_expires_at: datetime,
        request_id: str,
        ip_hash: str | None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """Atomically create org, user, owner membership, verification token, and audit row."""
        org = Organization(name=org_name, industry=industry)
        self._session.add(org)
        await self._session.flush()

        await set_tenant_context(self._session, org.id)

        user = User(email=email, password_hash=password_hash)
        self._session.add(user)
        await self._session.flush()

        owner_role = (
            await self._session.execute(select(Role).where(Role.name == "owner"))
        ).scalar_one()

        membership = OrganizationMembership(
            org_id=org.id,
            user_id=user.id,
            role_id=owner_role.id,
            status="active",
        )
        email_token = EmailToken(
            user_id=user.id,
            token_hash=token_hash,
            purpose="verify_email",
            expires_at=token_expires_at,
        )
        audit_row = AuditLog(
            org_id=org.id,
            actor_user_id=user.id,
            action="auth.register",
            target_type="user",
            target_id=str(user.id),
            result="success",
            request_id=request_id,
            ip_hash=ip_hash,
            diff_summary={"purpose": "verify_email", "role": "owner"},
        )
        from app.business.templates.repository import seed_default_org_settings_row

        self._session.add_all([membership, email_token, audit_row])
        await seed_default_org_settings_row(
            self._session,
            org_id=org.id,
            industry=industry,
            now=datetime.now(UTC),
        )
        await self._session.flush()
        return user.id, org.id

    async def replace_email_verification_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        """Invalidate prior unused verify_email tokens for user_id and insert replacement."""
        await self._session.execute(
            update(EmailToken)
            .where(
                EmailToken.user_id == user_id,
                EmailToken.purpose == "verify_email",
                EmailToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        row = EmailToken(
            user_id=user_id,
            token_hash=token_hash,
            purpose="verify_email",
            expires_at=expires_at,
        )
        self._session.add(row)
        await self._session.flush()

    async def claim_email_verification_token(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        """Atomically mark an unused non-expired verify_email token used and verify user."""
        stmt = (
            update(EmailToken)
            .where(
                EmailToken.token_hash == token_hash,
                EmailToken.purpose == "verify_email",
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(EmailToken.user_id)
        )
        user_id = (await self._session.execute(stmt)).scalar_one_or_none()
        if user_id is None:
            return None

        user = (
            await self._session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        if user is None:
            return None
        if user.email_verified_at is None:
            user.email_verified_at = now
        await self._session.flush()
        return user_id

    async def resolve_default_org_and_role(
        self,
        *,
        user_id: uuid.UUID,
        org_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID | None, str | None]:
        """Resolve active organization ID safely under RLS and return role name."""
        target_org_id = org_id
        if target_org_id is None:
            target_org_id = (
                await self._session.execute(
                    text("SELECT convora_resolve_user_default_org(CAST(:user_id AS uuid))"),
                    {"user_id": user_id},
                )
            ).scalar_one_or_none()

        if target_org_id is None:
            return None, None

        await set_tenant_context(self._session, target_org_id)
        role_name = (
            await self._session.execute(
                select(Role.name)
                .join(OrganizationMembership, OrganizationMembership.role_id == Role.id)
                .join(Organization, Organization.id == OrganizationMembership.org_id)
                .where(
                    OrganizationMembership.org_id == target_org_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "active",
                    Organization.status == "active",
                )
            )
        ).scalar_one_or_none()
        if role_name is None:
            return None, None
        return target_org_id, role_name

    async def create_session(
        self,
        *,
        token_hash: str,
        user_id: uuid.UUID,
        active_org_id: uuid.UUID | None,
        csrf_token_hash: str,
        now: datetime,
        expires_at: datetime,
        ip_hash: str | None,
        user_agent_hash: str | None,
        mfa_pending: bool = False,
        mfa_verified_at: datetime | None = None,
    ) -> SessionRecord:
        """Insert a new hashed server-side session row."""
        row = Session(
            token_hash=token_hash,
            user_id=user_id,
            active_org_id=active_org_id,
            csrf_token_hash=csrf_token_hash,
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
            ip_hash=ip_hash,
            user_agent_hash=user_agent_hash,
            mfa_pending=mfa_pending,
            mfa_verified_at=mfa_verified_at,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_session_record(row)

    async def has_enabled_mfa(self, user_id: uuid.UUID) -> bool:
        """Return True when `user_id` has confirmed TOTP MFA enabled."""
        found = (
            await self._session.execute(
                select(MfaCredential.id).where(
                    MfaCredential.user_id == user_id,
                    MfaCredential.enabled_at.is_not(None),
                )
            )
        ).scalar_one_or_none()
        return found is not None

    async def get_session_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        """Look up a server-side session by token hash."""
        row = (
            await self._session.execute(select(Session).where(Session.token_hash == token_hash))
        ).scalar_one_or_none()
        return _to_session_record(row) if row is not None else None

    async def touch_session(self, session_id: uuid.UUID, now: datetime) -> None:
        """Refresh last_seen_at for idle-timeout enforcement."""
        await self._session.execute(
            update(Session).where(Session.id == session_id).values(last_seen_at=now)
        )
        await self._session.flush()

    async def revoke_session(self, session_id: uuid.UUID, now: datetime) -> None:
        """Mark session revoked_at immediately."""
        await self._session.execute(
            update(Session).where(Session.id == session_id).values(revoked_at=now)
        )
        await self._session.flush()

    async def revoke_all_user_sessions(self, *, user_id: uuid.UUID, now: datetime) -> int:
        """Revoke all active sessions belonging to user_id and return count updated."""
        stmt = (
            update(Session)
            .where(Session.user_id == user_id, Session.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        result = await self._session.execute(stmt)
        await self._session.flush()
        return int(getattr(result, "rowcount", 0) or 0)

    async def create_password_reset_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        """Store a hashed single-use expiring password_reset token."""
        row = EmailToken(
            user_id=user_id,
            token_hash=token_hash,
            purpose="password_reset",
            expires_at=expires_at,
        )
        self._session.add(row)
        await self._session.flush()

    async def claim_password_reset_token_and_update_password(
        self,
        *,
        token_hash: str,
        new_password_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        """Atomically claim reset token, update Argon2id hash, and revoke all user sessions."""
        claim_stmt = (
            update(EmailToken)
            .where(
                EmailToken.token_hash == token_hash,
                EmailToken.purpose == "password_reset",
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(EmailToken.user_id)
        )
        user_id = (await self._session.execute(claim_stmt)).scalar_one_or_none()
        if user_id is None:
            return None

        user_upd = await self._session.execute(
            update(User).where(User.id == user_id).values(password_hash=new_password_hash)
        )
        if not getattr(user_upd, "rowcount", 0):
            return None

        await self._session.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self._session.flush()
        return user_id

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Write an append-only audit event inside tenant RLS or global audit helper."""
        from app.core.audit import SqlAuditRepository

        await SqlAuditRepository(self._session).append_event(event)

    async def get_oauth_identity(
        self,
        *,
        provider: str,
        provider_user_id: str,
    ) -> OAuthIdentityRecord | None:
        """Fetch OAuth identity by (provider, provider_user_id)."""
        row = (
            await self._session.execute(
                select(OAuthIdentity).where(
                    OAuthIdentity.provider == provider,
                    OAuthIdentity.provider_user_id == provider_user_id,
                )
            )
        ).scalar_one_or_none()
        return _to_oauth_identity_record(row) if row is not None else None

    async def list_user_oauth_identities(self, user_id: uuid.UUID) -> list[OAuthIdentityRecord]:
        """List linked external OAuth identities for user_id."""
        rows = (
            await self._session.execute(
                select(OAuthIdentity)
                .where(OAuthIdentity.user_id == user_id)
                .order_by(OAuthIdentity.created_at.asc())
            )
        ).scalars().all()
        return [_to_oauth_identity_record(r) for r in rows]

    async def create_verified_oauth_user(
        self,
        *,
        email: str,
        password_hash: str,
        provider: str,
        provider_user_id: str,
        provider_login: str,
        now: datetime,
    ) -> UserRecord:
        """Atomically create a verified user and linked OAuthIdentity row."""
        user = User(
            email=email,
            password_hash=password_hash,
            email_verified_at=now,
            created_at=now,
            updated_at=now,
        )
        self._session.add(user)
        await self._session.flush()
        identity = OAuthIdentity(
            user_id=user.id,
            provider=provider,
            provider_user_id=provider_user_id,
            provider_login=provider_login[:128],
            verified_email=email,
            created_at=now,
            updated_at=now,
        )
        self._session.add(identity)
        await self._session.flush()
        return _to_user_record(user)

    async def upsert_oauth_identity(
        self,
        *,
        user_id: uuid.UUID,
        provider: str,
        provider_user_id: str,
        provider_login: str,
        verified_email: str,
        now: datetime,
    ) -> OAuthIdentityRecord:
        """Create or refresh explicit OAuth link for user_id."""
        existing = (
            await self._session.execute(
                select(OAuthIdentity).where(
                    OAuthIdentity.user_id == user_id,
                    OAuthIdentity.provider == provider,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            row = OAuthIdentity(
                user_id=user_id,
                provider=provider,
                provider_user_id=provider_user_id,
                provider_login=provider_login[:128],
                verified_email=verified_email,
                created_at=now,
                updated_at=now,
            )
            self._session.add(row)
            await self._session.flush()
            return _to_oauth_identity_record(row)
        existing.provider_user_id = provider_user_id
        existing.provider_login = provider_login[:128]
        existing.verified_email = verified_email
        existing.updated_at = now
        await self._session.flush()
        return _to_oauth_identity_record(existing)

    async def create_oauth_state(
        self,
        *,
        cookie_hash: str,
        state_hash: str,
        code_verifier: str,
        next_path: str,
        mode: str,
        link_user_id: uuid.UUID | None,
        expires_at: datetime,
        now: datetime,
    ) -> OAuthStateRecord:
        """Store an ephemeral server-side OAuth PKCE transaction bound to a cookie hash."""
        row = OAuthState(
            cookie_hash=cookie_hash,
            state_hash=state_hash,
            code_verifier=code_verifier,
            next_path=next_path,
            mode=mode,
            link_user_id=link_user_id,
            expires_at=expires_at,
            created_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_oauth_state_record(row)

    async def consume_oauth_state(
        self,
        *,
        cookie_hash: str,
        state_hash: str,
        now: datetime,
    ) -> OAuthStateRecord | None:
        """Atomically consume a matching unexpired single-use OAuth PKCE state."""
        stmt = (
            update(OAuthState)
            .where(
                OAuthState.cookie_hash == cookie_hash,
                OAuthState.state_hash == state_hash,
                OAuthState.consumed_at.is_(None),
                OAuthState.expires_at > now,
            )
            .values(consumed_at=now)
            .returning(OAuthState)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_oauth_state_record(row) if row is not None else None

    async def commit(self) -> None:
        """Commit the current transaction."""
        await self._session.commit()
