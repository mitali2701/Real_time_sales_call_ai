"""Test fixtures and in-memory doubles for offline auth and rate-limit API tests."""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.email import ConsoleEmailSink
from app.auth.mfa import MfaCredentialRecord, get_mfa_repository
from app.auth.repository import AuditEventInput, SessionRecord, UserRecord
from app.auth.router import get_auth_repository
from app.auth.security import PasswordService
from app.business.products import (
    DuplicateSkuError,
    OfferRecord,
    ProductRecord,
    ProductSort,
    get_catalog_repository,
)
from app.business.templates.catalogue import (
    CANONICAL_TEMPLATES,
    build_default_org_settings_payload,
)
from app.business.templates.repository import (
    IndustryTemplateRecord,
    OrgSettingsRecord,
    _parse_semver,
)
from app.business.templates.router import get_template_repository
from app.config import Settings
from app.core.audit import (
    AuditRecord,
    AuditResult,
    get_audit_repository,
    sanitize_audit_diff,
)
from app.core.rate_limit import (
    RateLimitDecision,
    RateLimitPolicy,
    _compute_progressive_delay,
    _seconds_until,
    get_rate_limit_backend,
)
from app.main import create_app
from app.orgs.repository import (
    InvitationRecord,
    OrgMemberRecord,
    OrgRecord,
    UserOrgMembershipRecord,
)
from app.orgs.router import get_org_repository


@dataclass
class InMemoryOrg:
    """In-memory organization row matching CNV-007 schema defaults."""

    id: uuid.UUID
    name: str
    industry: str
    status: str = "active"
    plan: str = "free"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class InMemoryMembership:
    """In-memory organization membership row."""

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    status: str = "active"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class InMemoryEmailToken:
    """In-memory email verification or password-reset token row."""

    id: uuid.UUID
    user_id: uuid.UUID
    token_hash: str
    purpose: str
    expires_at: datetime
    used_at: datetime | None = None


@dataclass
class InMemoryRateLimitBucket:
    """In-memory rate-limit bucket mirroring PostgreSQL rate_limit_buckets semantics."""

    bucket_key: str
    policy_name: str
    request_count: int
    window_expires_at: datetime
    failure_count: int = 0
    locked_until: datetime | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class InMemoryRateLimitBackend:
    """Deterministic RateLimitBackend double sharing state across callers."""

    buckets: dict[str, InMemoryRateLimitBucket] = field(default_factory=dict)

    async def consume_quota(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        next_exp = now + timedelta(seconds=policy.window_seconds)
        row = self.buckets.get(bucket_key)
        if row is None:
            row = InMemoryRateLimitBucket(
                bucket_key=bucket_key,
                policy_name=policy.name,
                request_count=1,
                window_expires_at=next_exp,
                updated_at=now,
            )
            self.buckets[bucket_key] = row
        else:
            if row.locked_until is not None and row.locked_until > now:
                row.updated_at = now
                return RateLimitDecision(
                    allowed=False,
                    limit=policy.max_failures or policy.limit,
                    remaining=0,
                    reset_at=row.locked_until,
                    retry_after=_seconds_until(row.locked_until, now),
                    failure_count=row.failure_count,
                    reason="locked_out",
                )
            if (row.locked_until is not None and row.locked_until <= now) or (
                row.window_expires_at <= now
            ):
                row.request_count = 1
                row.window_expires_at = next_exp
                row.failure_count = 0
                row.locked_until = None
            else:
                row.request_count = min(row.request_count + 1, policy.limit + 1)
            row.updated_at = now

        allowed = row.request_count <= policy.limit
        remaining = max(0, policy.limit - row.request_count)
        return RateLimitDecision(
            allowed=allowed,
            limit=policy.limit,
            remaining=remaining,
            reset_at=row.window_expires_at,
            retry_after=0 if allowed else _seconds_until(row.window_expires_at, now),
            failure_count=row.failure_count,
            reason="ok" if allowed else "quota_exceeded",
        )

    async def inspect_lockout(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision | None:
        row = self.buckets.get(bucket_key)
        if row is None:
            return None
        if row.locked_until is not None and row.locked_until > now:
            return RateLimitDecision(
                allowed=False,
                limit=policy.max_failures or policy.limit,
                remaining=0,
                reset_at=row.locked_until,
                retry_after=_seconds_until(row.locked_until, now),
                failure_count=row.failure_count,
                reason="locked_out",
            )
        if row.window_expires_at <= now or (
            row.locked_until is not None and row.locked_until <= now
        ):
            return None
        return RateLimitDecision(
            allowed=True,
            limit=policy.max_failures,
            remaining=max(0, policy.max_failures - row.failure_count),
            reset_at=row.window_expires_at,
            retry_after=0,
            failure_count=row.failure_count,
        )

    async def record_failure(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        next_exp = now + timedelta(seconds=policy.window_seconds)
        next_lock = now + timedelta(seconds=policy.lockout_seconds)
        row = self.buckets.get(bucket_key)
        if row is None:
            row = InMemoryRateLimitBucket(
                bucket_key=bucket_key,
                policy_name=policy.name,
                request_count=0,
                window_expires_at=next_exp,
                failure_count=1,
                locked_until=next_lock if policy.max_failures <= 1 else None,
                updated_at=now,
            )
            self.buckets[bucket_key] = row
        else:
            if (row.locked_until is not None and row.locked_until <= now) or (
                row.window_expires_at <= now
            ):
                row.failure_count = 1
                row.window_expires_at = next_exp
                row.locked_until = None
            else:
                row.failure_count += 1
            if row.failure_count >= max(1, policy.max_failures):
                row.locked_until = next_lock
            row.updated_at = now

        delay = _compute_progressive_delay(row.failure_count, policy)
        if row.locked_until is not None and row.locked_until > now:
            return RateLimitDecision(
                allowed=False,
                limit=policy.max_failures,
                remaining=0,
                reset_at=row.locked_until,
                retry_after=_seconds_until(row.locked_until, now),
                failure_count=row.failure_count,
                delay_seconds=delay,
                reason="locked_out",
            )
        return RateLimitDecision(
            allowed=True,
            limit=policy.max_failures,
            remaining=max(0, policy.max_failures - row.failure_count),
            reset_at=row.window_expires_at,
            retry_after=0,
            failure_count=row.failure_count,
            delay_seconds=delay,
            reason="failure_recorded",
        )

    async def reset_bucket(self, *, bucket_key: str) -> None:
        row = self.buckets.get(bucket_key)
        if row is not None:
            row.failure_count = 0
            row.locked_until = None

    async def purge_expired(self, *, now: datetime, batch_limit: int = 500) -> int:
        expired = [
            key
            for key, row in self.buckets.items()
            if row.window_expires_at < now
            and (row.locked_until is None or row.locked_until < now)
        ][:batch_limit]
        for key in expired:
            del self.buckets[key]
        return len(expired)


@dataclass
class InMemoryAuthRepository:
    """Deterministic in-memory AuthRepository double for fast offline tests."""

    orgs: dict[uuid.UUID, InMemoryOrg] = field(default_factory=dict)
    users: dict[uuid.UUID, UserRecord] = field(default_factory=dict)
    memberships: list[InMemoryMembership] = field(default_factory=list)
    email_tokens: dict[str, InMemoryEmailToken] = field(default_factory=dict)
    invitations: dict[uuid.UUID, InvitationRecord] = field(default_factory=dict)
    sessions: dict[uuid.UUID, SessionRecord] = field(default_factory=dict)
    mfa_credentials: dict[uuid.UUID, MfaCredentialRecord] = field(default_factory=dict)
    org_settings: dict[uuid.UUID, OrgSettingsRecord] = field(default_factory=dict)
    products: dict[uuid.UUID, ProductRecord] = field(default_factory=dict)
    offers: dict[uuid.UUID, OfferRecord] = field(default_factory=dict)
    audit_logs: list[AuditEventInput] = field(default_factory=list)
    commits: int = 0

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        for user in self.users.values():
            if user.email == email:
                return user
        return None

    async def get_user_by_id(self, user_id: uuid.UUID) -> UserRecord | None:
        return self.users.get(user_id)

    async def update_user_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        user = self.users.get(user_id)
        if user is not None:
            self.users[user_id] = replace(user, password_hash=password_hash)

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
        org_id = uuid.uuid4()
        user_id = uuid.uuid4()
        now = datetime.now(UTC)
        self.orgs[org_id] = InMemoryOrg(id=org_id, name=org_name, industry=industry)
        defaults = build_default_org_settings_payload(industry)
        self.org_settings[org_id] = OrgSettingsRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            template_slug=defaults["template_slug"],
            template_version=defaults["template_version"],
            template_snapshot=defaults["template_snapshot"],
            custom_overrides={},
            business_profile={},
            ai_settings={"cloud_opt_in": False},
            enabled_modules=[],
            setup_state={"completed_steps": []},
            created_at=now,
            updated_at=now,
        )
        self.users[user_id] = UserRecord(
            id=user_id,
            email=email,
            password_hash=password_hash,
            email_verified_at=None,
            is_platform_admin=False,
        )
        self.memberships.append(
            InMemoryMembership(
                id=uuid.uuid4(),
                org_id=org_id,
                user_id=user_id,
                role="owner",
            )
        )
        self.email_tokens[token_hash] = InMemoryEmailToken(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            purpose="verify_email",
            expires_at=token_expires_at,
        )
        self.audit_logs.append(
            AuditEventInput(
                org_id=org_id,
                actor_user_id=user_id,
                action="auth.register",
                target_type="user",
                target_id=str(user_id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"purpose": "verify_email", "role": "owner"},
            )
        )
        return user_id, org_id

    async def claim_email_verification_token(
        self,
        *,
        token_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        row = self.email_tokens.get(token_hash)
        if row is None or row.purpose != "verify_email" or row.used_at is not None:
            return None
        if row.expires_at <= now:
            return None
        row.used_at = now
        user = self.users.get(row.user_id)
        if user is None:
            return None
        if user.email_verified_at is None:
            self.users[user.id] = replace(user, email_verified_at=now)
        return user.id

    async def create_password_reset_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        self.email_tokens[token_hash] = InMemoryEmailToken(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            purpose="password_reset",
            expires_at=expires_at,
        )

    async def claim_password_reset_token_and_update_password(
        self,
        *,
        token_hash: str,
        new_password_hash: str,
        now: datetime,
    ) -> uuid.UUID | None:
        row = self.email_tokens.get(token_hash)
        if row is None or row.purpose != "password_reset" or row.used_at is not None:
            return None
        if row.expires_at <= now:
            return None
        user = self.users.get(row.user_id)
        if user is None:
            return None
        row.used_at = now
        self.users[user.id] = replace(user, password_hash=new_password_hash)
        for sid, sess in list(self.sessions.items()):
            if sess.user_id == user.id and sess.revoked_at is None:
                self.sessions[sid] = replace(sess, revoked_at=now)
        return user.id

    async def resolve_default_org_and_role(
        self,
        *,
        user_id: uuid.UUID,
        org_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID | None, str | None]:
        for membership in self.memberships:
            if membership.user_id != user_id or membership.status != "active":
                continue
            org = self.orgs.get(membership.org_id)
            if org is None or org.status != "active":
                continue
            if org_id is not None and membership.org_id != org_id:
                continue
            return membership.org_id, membership.role
        return None, None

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
        record = SessionRecord(
            id=uuid.uuid4(),
            token_hash=token_hash,
            user_id=user_id,
            active_org_id=active_org_id,
            csrf_token_hash=csrf_token_hash,
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
            revoked_at=None,
            mfa_pending=mfa_pending,
            mfa_verified_at=mfa_verified_at,
        )
        self.sessions[record.id] = record
        return record

    async def has_enabled_mfa(self, user_id: uuid.UUID) -> bool:
        cred = self.mfa_credentials.get(user_id)
        return cred is not None and cred.enabled_at is not None

    async def get_session_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        for row in self.sessions.values():
            if row.token_hash == token_hash:
                return row
        return None

    async def touch_session(self, session_id: uuid.UUID, now: datetime) -> None:
        row = self.sessions.get(session_id)
        if row is not None:
            self.sessions[session_id] = replace(row, last_seen_at=now)

    async def revoke_session(self, session_id: uuid.UUID, now: datetime) -> None:
        row = self.sessions.get(session_id)
        if row is not None:
            self.sessions[session_id] = replace(row, revoked_at=now)

    async def revoke_all_user_sessions(self, *, user_id: uuid.UUID, now: datetime) -> int:
        count = 0
        for sid, row in list(self.sessions.items()):
            if row.user_id == user_id and row.revoked_at is None:
                self.sessions[sid] = replace(row, revoked_at=now)
                count += 1
        return count

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self.audit_logs.append(
            replace(
                event,
                request_id=event.request_id.strip() or "unknown",
                diff_summary=sanitize_audit_diff(event.diff_summary),
            )
        )

    async def commit(self) -> None:
        self.commits += 1

    def expire_all_email_tokens(self) -> None:
        """Test helper simulating token expiration."""
        past = datetime(2020, 1, 1, tzinfo=UTC)
        for token in self.email_tokens.values():
            token.expires_at = past


class InMemoryOrgRepository:
    """In-memory OrgRepository double sharing state with InMemoryAuthRepository."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def create_organization_with_owner(
        self,
        *,
        user_id: uuid.UUID,
        name: str,
        industry: str,
        now: datetime,
    ) -> OrgRecord:
        org = InMemoryOrg(
            id=uuid.uuid4(),
            name=name,
            industry=industry,
            created_at=now,
            updated_at=now,
        )
        self._auth.orgs[org.id] = org
        self._auth.memberships.append(
            InMemoryMembership(
                id=uuid.uuid4(),
                org_id=org.id,
                user_id=user_id,
                role="owner",
                created_at=now,
                updated_at=now,
            )
        )
        defaults = build_default_org_settings_payload(industry)
        self._auth.org_settings[org.id] = OrgSettingsRecord(
            id=uuid.uuid4(),
            org_id=org.id,
            template_slug=defaults["template_slug"],
            template_version=defaults["template_version"],
            template_snapshot=defaults["template_snapshot"],
            custom_overrides={},
            business_profile={},
            ai_settings={"cloud_opt_in": False},
            enabled_modules=[],
            setup_state={"completed_steps": []},
            created_at=now,
            updated_at=now,
        )
        return OrgRecord(
            id=org.id,
            name=org.name,
            industry=org.industry,
            status=org.status,
            plan=org.plan,
            created_at=org.created_at,
            updated_at=org.updated_at,
        )

    async def list_user_organizations(self, user_id: uuid.UUID) -> list[UserOrgMembershipRecord]:
        items: list[UserOrgMembershipRecord] = []
        for m in self._auth.memberships:
            if m.user_id != user_id:
                continue
            org = self._auth.orgs.get(m.org_id)
            if org is None:
                continue
            items.append(
                UserOrgMembershipRecord(
                    org_id=org.id,
                    name=org.name,
                    industry=org.industry,
                    status=org.status,
                    plan=org.plan,
                    role=m.role,
                    membership_status=m.status,
                    created_at=org.created_at,
                    updated_at=org.updated_at,
                )
            )
        return items

    async def get_organization(self, org_id: uuid.UUID) -> OrgRecord | None:
        org = self._auth.orgs.get(org_id)
        if org is None:
            return None
        return OrgRecord(
            id=org.id,
            name=org.name,
            industry=org.industry,
            status=org.status,
            plan=org.plan,
            created_at=org.created_at,
            updated_at=org.updated_at,
        )

    async def update_organization(
        self,
        *,
        org_id: uuid.UUID,
        name: str | None,
        industry: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgRecord | None:
        org = self._auth.orgs.get(org_id)
        if org is None:
            return None
        if name is not None:
            org.name = name
        if industry is not None:
            org.industry = industry
        if status is not None:
            org.status = status
        org.updated_at = now
        return await self.get_organization(org_id)

    async def list_members(self, org_id: uuid.UUID) -> list[OrgMemberRecord]:
        members: list[OrgMemberRecord] = []
        for m in self._auth.memberships:
            if m.org_id != org_id:
                continue
            user = self._auth.users.get(m.user_id)
            if user is None:
                continue
            members.append(
                OrgMemberRecord(
                    id=m.id,
                    org_id=m.org_id,
                    user_id=m.user_id,
                    email=user.email,
                    role=m.role,
                    status=m.status,
                    created_at=m.created_at,
                    updated_at=m.updated_at,
                )
            )
        return members

    async def get_member(
        self, *, org_id: uuid.UUID, member_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        for item in await self.list_members(org_id):
            if item.id == member_id:
                return item
        return None

    async def get_member_by_user(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        for item in await self.list_members(org_id):
            if item.user_id == user_id:
                return item
        return None

    async def count_active_owners(self, org_id: uuid.UUID) -> int:
        return sum(
            1
            for m in self._auth.memberships
            if m.org_id == org_id and m.status == "active" and m.role == "owner"
        )

    async def update_member(
        self,
        *,
        org_id: uuid.UUID,
        member_id: uuid.UUID,
        role_name: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgMemberRecord | None:
        for m in self._auth.memberships:
            if m.org_id == org_id and m.id == member_id:
                if role_name is not None:
                    m.role = role_name
                if status is not None:
                    m.status = status
                m.updated_at = now
                return await self.get_member(org_id=org_id, member_id=member_id)
        return None

    async def remove_member(self, *, org_id: uuid.UUID, member_id: uuid.UUID) -> bool:
        for idx, m in enumerate(self._auth.memberships):
            if m.org_id == org_id and m.id == member_id:
                self._auth.memberships.pop(idx)
                return True
        return False

    async def detach_org_sessions(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        now: datetime,
    ) -> int:
        count = 0
        for sid, row in list(self._auth.sessions.items()):
            if row.active_org_id != org_id or row.revoked_at is not None:
                continue
            if user_id is not None and row.user_id != user_id:
                continue
            self._auth.sessions[sid] = replace(row, revoked_at=now)
            count += 1
        return count

    async def list_invitations(self, org_id: uuid.UUID) -> list[InvitationRecord]:
        return [
            inv for inv in reversed(list(self._auth.invitations.values())) if inv.org_id == org_id
        ]

    async def get_invitation_by_id(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        inv = self._auth.invitations.get(invitation_id)
        if inv is None or inv.org_id != org_id:
            return None
        return inv

    async def has_pending_invitation(
        self, *, org_id: uuid.UUID, email: str, now: datetime
    ) -> bool:
        for inv_id, inv in list(self._auth.invitations.items()):
            if inv.org_id == org_id and inv.email == email and inv.status == "pending":
                if inv.expires_at <= now:
                    self._auth.invitations[inv_id] = replace(inv, status="revoked")
                else:
                    return True
        return False

    async def create_invitation(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        role_name: str,
        token_hash: str,
        invited_by: uuid.UUID,
        expires_at: datetime,
    ) -> InvitationRecord:
        org = self._auth.orgs[org_id]
        inv = InvitationRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            organization_name=org.name,
            email=email,
            role_id=uuid.uuid4(),
            role=role_name,
            token_hash=token_hash,
            status="pending",
            invited_by=invited_by,
            expires_at=expires_at,
            accepted_at=None,
            created_at=datetime.now(UTC),
        )
        self._auth.invitations[inv.id] = inv
        return inv

    async def revoke_invitation(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        inv = self._auth.invitations.get(invitation_id)
        if inv is None or inv.org_id != org_id or inv.status != "pending":
            return None
        updated = replace(inv, status="revoked")
        self._auth.invitations[inv.id] = updated
        return updated

    async def lookup_invitation_by_token_hash(
        self, token_hash: str
    ) -> InvitationRecord | None:
        for inv in self._auth.invitations.values():
            if inv.token_hash == token_hash:
                return inv
        return None

    async def claim_invitation_acceptance(
        self,
        *,
        org_id: uuid.UUID,
        token_hash: str,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        invited_by: uuid.UUID | None,
        now: datetime,
    ) -> bool:
        _ = role_id, invited_by
        for inv_id, inv in list(self._auth.invitations.items()):
            if (
                inv.org_id == org_id
                and inv.token_hash == token_hash
                and inv.status == "pending"
                and inv.expires_at > now
            ):
                self._auth.invitations[inv_id] = replace(
                    inv, status="accepted", accepted_at=now
                )
                for m in self._auth.memberships:
                    if m.org_id == org_id and m.user_id == user_id:
                        m.role = inv.role
                        m.status = "active"
                        m.updated_at = now
                        return True
                self._auth.memberships.append(
                    InMemoryMembership(
                        id=uuid.uuid4(),
                        org_id=org_id,
                        user_id=user_id,
                        role=inv.role,
                        status="active",
                        created_at=now,
                        updated_at=now,
                    )
                )
                return True
        return False

    async def claim_invitation_rejection(
        self, *, org_id: uuid.UUID, token_hash: str, now: datetime
    ) -> bool:
        for inv_id, inv in list(self._auth.invitations.items()):
            if (
                inv.org_id == org_id
                and inv.token_hash == token_hash
                and inv.status == "pending"
                and inv.expires_at > now
            ):
                self._auth.invitations[inv_id] = replace(inv, status="rejected")
                return True
        return False

    async def create_verified_user(
        self, *, email: str, password_hash: str, now: datetime
    ) -> uuid.UUID:
        uid = uuid.uuid4()
        self._auth.users[uid] = UserRecord(
            id=uid,
            email=email,
            password_hash=password_hash,
            email_verified_at=now,
            is_platform_admin=False,
        )
        return uid

    async def mark_user_verified_if_needed(self, *, user_id: uuid.UUID, now: datetime) -> None:
        u = self._auth.users.get(user_id)
        if u is not None and u.email_verified_at is None:
            self._auth.users[user_id] = replace(u, email_verified_at=now)

    async def rotate_session_for_org_switch(
        self,
        *,
        old_session_id: uuid.UUID,
        user_id: uuid.UUID,
        new_org_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_hash: str,
        expires_at: datetime,
        ip_hash: str | None,
        user_agent_hash: str | None,
        now: datetime,
        mfa_verified_at: datetime | None = None,
    ) -> datetime:
        await self._auth.revoke_session(old_session_id, now)
        sess = await self._auth.create_session(
            token_hash=new_token_hash,
            user_id=user_id,
            active_org_id=new_org_id,
            csrf_token_hash=new_csrf_hash,
            now=now,
            expires_at=expires_at,
            ip_hash=ip_hash,
            user_agent_hash=user_agent_hash,
            mfa_verified_at=mfa_verified_at,
        )
        return sess.expires_at

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._auth.record_audit_event(event)

    async def commit(self) -> None:
        await self._auth.commit()

    def expire_all_invitations(self) -> None:
        """Test helper simulating invitation expiry."""
        past = datetime(2020, 1, 1, tzinfo=UTC)
        for inv_id, inv in list(self._auth.invitations.items()):
            self._auth.invitations[inv_id] = replace(inv, expires_at=past)


@dataclass
class InMemoryAuditRepository:
    """In-memory AuditRepository double sharing audit_logs with InMemoryAuthRepository."""

    _auth: InMemoryAuthRepository
    _seq: int = 0
    _created_at_by_idx: dict[int, datetime] = field(default_factory=dict)

    async def append_event(self, event: AuditEventInput) -> int:
        await self._auth.record_audit_event(event)
        self._seq += 1
        idx = len(self._auth.audit_logs) - 1
        self._created_at_by_idx[idx] = datetime.now(UTC)
        return len(self._auth.audit_logs)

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
        matched: list[AuditRecord] = []
        for idx in range(len(self._auth.audit_logs) - 1, -1, -1):
            ev = self._auth.audit_logs[idx]
            row_id = idx + 1
            if ev.org_id != org_id:
                continue
            if action and ev.action != action.strip():
                continue
            if result is not None and ev.result != result:
                continue
            if actor_user_id is not None and ev.actor_user_id != actor_user_id:
                continue
            if before_id is not None and row_id >= before_id:
                continue
            matched.append(
                AuditRecord(
                    id=row_id,
                    org_id=ev.org_id,
                    actor_user_id=ev.actor_user_id,
                    action=ev.action,
                    target_type=ev.target_type,
                    target_id=ev.target_id,
                    result=ev.result,  # type: ignore[arg-type]
                    request_id=ev.request_id,
                    ip_hash=ev.ip_hash,
                    diff_summary=dict(ev.diff_summary),
                    created_at=self._created_at_by_idx.get(idx, datetime.now(UTC)),
                )
            )
        page_limit = max(1, min(limit, 100))
        has_more = len(matched) > page_limit
        items = matched[:page_limit]
        next_cursor = items[-1].id if has_more and items else None
        return items, next_cursor

    async def commit(self) -> None:
        await self._auth.commit()


@dataclass
class InMemoryMfaRepository:
    """In-memory MfaRepository double backed by InMemoryAuthRepository."""

    _auth: InMemoryAuthRepository

    async def get_credential_by_user(self, user_id: uuid.UUID) -> MfaCredentialRecord | None:
        return self._auth.mfa_credentials.get(user_id)

    async def upsert_pending_credential(
        self,
        *,
        user_id: uuid.UUID,
        secret_ciphertext: str,
        key_id: str,
        now: datetime,
    ) -> MfaCredentialRecord:
        existing = self._auth.mfa_credentials.get(user_id)
        rec = MfaCredentialRecord(
            id=existing.id if existing else uuid.uuid4(),
            user_id=user_id,
            secret_ciphertext=secret_ciphertext,
            key_id=key_id,
            recovery_code_hashes=(),
            last_totp_step=None,
            enabled_at=None,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._auth.mfa_credentials[user_id] = rec
        return rec

    async def confirm_credential(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        last_totp_step: int,
        now: datetime,
    ) -> MfaCredentialRecord:
        existing = self._auth.mfa_credentials[user_id]
        rec = replace(
            existing,
            recovery_code_hashes=tuple(recovery_code_hashes),
            last_totp_step=last_totp_step,
            enabled_at=now,
            updated_at=now,
        )
        self._auth.mfa_credentials[user_id] = rec
        return rec

    async def consume_totp_step(
        self,
        *,
        user_id: uuid.UUID,
        totp_step: int,
        now: datetime,
    ) -> bool:
        rec = self._auth.mfa_credentials.get(user_id)
        if rec is None or rec.enabled_at is None:
            return False
        if rec.last_totp_step is not None and rec.last_totp_step >= totp_step:
            return False
        self._auth.mfa_credentials[user_id] = replace(rec, last_totp_step=totp_step, updated_at=now)
        return True

    async def consume_recovery_code(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        now: datetime,
    ) -> bool:
        rec = self._auth.mfa_credentials.get(user_id)
        if rec is None or rec.enabled_at is None:
            return False
        hashes_list = list(rec.recovery_code_hashes)
        matched = next(
            (
                i
                for i, candidate in enumerate(hashes_list)
                if hmac.compare_digest(candidate, code_hash)
            ),
            None,
        )
        if matched is None:
            return False
        hashes_list.pop(matched)
        self._auth.mfa_credentials[user_id] = replace(
            rec, recovery_code_hashes=tuple(hashes_list), updated_at=now
        )
        return True

    async def replace_recovery_codes(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        now: datetime,
    ) -> None:
        rec = self._auth.mfa_credentials.get(user_id)
        if rec is not None and rec.enabled_at is not None:
            self._auth.mfa_credentials[user_id] = replace(
                rec, recovery_code_hashes=tuple(recovery_code_hashes), updated_at=now
            )

    async def delete_credential(self, user_id: uuid.UUID) -> None:
        self._auth.mfa_credentials.pop(user_id, None)

    async def complete_session_mfa(
        self,
        *,
        session_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_token_hash: str,
        now: datetime,
    ) -> None:
        sess = self._auth.sessions.get(session_id)
        if sess is not None:
            self._auth.sessions[session_id] = replace(
                sess,
                token_hash=new_token_hash,
                csrf_token_hash=new_csrf_token_hash,
                mfa_pending=False,
                mfa_verified_at=now,
                last_seen_at=now,
            )

    async def mark_session_step_up(self, *, session_id: uuid.UUID, now: datetime) -> None:
        sess = self._auth.sessions.get(session_id)
        if sess is not None:
            self._auth.sessions[session_id] = replace(sess, mfa_verified_at=now, last_seen_at=now)


class InMemoryTemplateRepository:
    """In-memory TemplateRepository double seeded with all 10 canonical templates."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo
        now = datetime.now(UTC)
        self.templates: dict[tuple[str, str], IndustryTemplateRecord] = {}
        for tpl in CANONICAL_TEMPLATES:
            self.templates[(tpl.slug, tpl.version)] = IndustryTemplateRecord(
                id=uuid.uuid4(),
                slug=tpl.slug,
                version=tpl.version,
                name=tpl.name,
                description=tpl.description,
                support_class=tpl.support_class,
                schema_version=tpl.schema_version,
                is_active=True,
                definition=tpl.model_dump(mode="json", by_alias=True),
                created_at=now,
                updated_at=now,
            )

    async def list_active_templates(self) -> list[IndustryTemplateRecord]:
        latest_by_slug: dict[str, IndustryTemplateRecord] = {}
        for row in self.templates.values():
            if not row.is_active:
                continue
            current = latest_by_slug.get(row.slug)
            if current is None or _parse_semver(row.version) > _parse_semver(current.version):
                latest_by_slug[row.slug] = row
        order_index = {tpl.slug: idx for idx, tpl in enumerate(CANONICAL_TEMPLATES)}
        return sorted(
            latest_by_slug.values(),
            key=lambda item: (order_index.get(item.slug, 999), item.slug),
        )

    async def get_template(
        self, slug: str, version: str | None = None
    ) -> IndustryTemplateRecord | None:
        cleaned = slug.strip().lower()
        matches = [
            row
            for row in self.templates.values()
            if row.slug == cleaned
            and row.is_active
            and (version is None or row.version == version.strip())
        ]
        if not matches:
            return None
        return max(matches, key=lambda r: _parse_semver(r.version))

    async def upsert_template(
        self,
        *,
        slug: str,
        version: str,
        name: str,
        description: str,
        support_class: str,
        schema_version: str,
        definition: dict[str, Any],
        now: datetime,
    ) -> IndustryTemplateRecord:
        existing = self.templates.get((slug, version))
        rec = IndustryTemplateRecord(
            id=existing.id if existing is not None else uuid.uuid4(),
            slug=slug,
            version=version,
            name=name,
            description=description,
            support_class=support_class,
            schema_version=schema_version,
            is_active=True,
            definition=dict(definition),
            created_at=existing.created_at if existing is not None else now,
            updated_at=now,
        )
        self.templates[(slug, version)] = rec
        return rec

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None:
        return self._auth.org_settings.get(org_id)

    async def ensure_org_settings(
        self, *, org_id: uuid.UUID, default_industry: str, now: datetime
    ) -> OrgSettingsRecord:
        existing = self._auth.org_settings.get(org_id)
        if existing is not None:
            return existing
        defaults = build_default_org_settings_payload(default_industry)
        created = OrgSettingsRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            template_slug=defaults["template_slug"],
            template_version=defaults["template_version"],
            template_snapshot=defaults["template_snapshot"],
            custom_overrides={},
            business_profile={},
            ai_settings={"cloud_opt_in": False},
            enabled_modules=[],
            setup_state={"completed_steps": []},
            created_at=now,
            updated_at=now,
        )
        self._auth.org_settings[org_id] = created
        return created

    async def update_org_template_snapshot(
        self,
        *,
        org_id: uuid.UUID,
        template_slug: str,
        template_version: str,
        template_snapshot: dict[str, Any],
        custom_overrides: dict[str, Any],
        now: datetime,
    ) -> OrgSettingsRecord:
        existing = self._auth.org_settings.get(org_id)
        updated = OrgSettingsRecord(
            id=existing.id if existing is not None else uuid.uuid4(),
            org_id=org_id,
            template_slug=template_slug,
            template_version=template_version,
            template_snapshot=dict(template_snapshot),
            custom_overrides=dict(custom_overrides),
            business_profile=dict(existing.business_profile) if existing is not None else {},
            ai_settings=(
                dict(existing.ai_settings)
                if existing is not None
                else {"cloud_opt_in": False}
            ),
            enabled_modules=list(existing.enabled_modules) if existing is not None else [],
            setup_state=(
                dict(existing.setup_state)
                if existing is not None
                else {"completed_steps": []}
            ),
            created_at=existing.created_at if existing is not None else now,
            updated_at=now,
        )
        self._auth.org_settings[org_id] = updated
        org = self._auth.orgs.get(org_id)
        if org is not None:
            org.industry = template_slug
            org.updated_at = now
        return updated

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth.commits += 1


class InMemoryCatalogRepository:
    """In-memory CatalogRepository enforcing tenant scoping & unique SKUs for tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def list_products(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None,
        kind: str | None,
        status_filter: str | None,
        sort: ProductSort,
        limit: int,
        offset: int,
    ) -> tuple[list[ProductRecord], int]:
        rows = [p for p in self._auth.products.values() if p.org_id == org_id]
        if q and q.strip():
            term = q.strip().lower()
            rows = [
                p
                for p in rows
                if term in p.name.lower() or term in p.sku.lower() or term in p.description.lower()
            ]
        if kind is not None:
            rows = [p for p in rows if p.kind == kind]
        if status_filter is not None:
            rows = [p for p in rows if p.status == status_filter]
        if sort == "name_asc":
            rows.sort(key=lambda p: p.name.lower())
        elif sort == "price_asc":
            rows.sort(key=lambda p: p.price)
        elif sort == "price_desc":
            rows.sort(key=lambda p: p.price, reverse=True)
        else:
            rows.sort(key=lambda p: (p.created_at, p.id), reverse=True)
        total = len(rows)
        return rows[offset : offset + limit], total

    async def get_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> ProductRecord | None:
        rec = self._auth.products.get(product_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def get_product_by_sku(self, org_id: uuid.UUID, sku: str) -> ProductRecord | None:
        for rec in self._auth.products.values():
            if rec.org_id == org_id and rec.sku == sku:
                return rec
        return None

    async def create_product(
        self,
        *,
        org_id: uuid.UUID,
        kind: str,
        sku: str,
        name: str,
        description: str,
        attributes: dict[str, Any],
        price: Decimal,
        currency: str,
        product_status: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> ProductRecord:
        if await self.get_product_by_sku(org_id, sku) is not None:
            raise DuplicateSkuError(sku)
        rec = ProductRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            kind=kind,
            sku=sku,
            name=name,
            description=description,
            attributes=dict(attributes),
            price=price,
            currency=currency,
            status=product_status,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._auth.products[rec.id] = rec
        return rec

    async def update_product(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> ProductRecord | None:
        rec = await self.get_product(org_id, product_id)
        if rec is None:
            return None
        new_sku = fields.get("sku", rec.sku)
        if new_sku != rec.sku and await self.get_product_by_sku(org_id, new_sku) is not None:
            raise DuplicateSkuError(new_sku)
        updated = replace(
            rec,
            kind=fields.get("kind", rec.kind),
            sku=new_sku,
            name=fields.get("name", rec.name),
            description=fields.get("description", rec.description),
            attributes=dict(fields.get("attributes", rec.attributes)),
            price=fields.get("price", rec.price),
            currency=fields.get("currency", rec.currency),
            status=fields.get("status", rec.status),
            updated_at=now,
        )
        self._auth.products[product_id] = updated
        return updated

    async def delete_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> bool:
        rec = await self.get_product(org_id, product_id)
        if rec is None:
            return False
        del self._auth.products[product_id]
        for offer_id, offer in list(self._auth.offers.items()):
            if offer.org_id == org_id and offer.product_id == product_id:
                del self._auth.offers[offer_id]
        return True

    async def list_offers(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        active_only: bool,
        now: datetime,
    ) -> list[OfferRecord]:
        rows = [o for o in self._auth.offers.values() if o.org_id == org_id]
        if product_id is not None:
            rows = [o for o in rows if o.product_id == product_id]
        if active_only:
            rows = [o for o in rows if o.is_active and o.valid_from <= now < o.valid_until]
        rows.sort(key=lambda o: (o.valid_until, o.created_at), reverse=True)
        return rows

    async def get_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> OfferRecord | None:
        rec = self._auth.offers.get(offer_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def create_offer(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        title: str,
        description: str,
        discount_type: str,
        discount_value: Decimal,
        valid_from: datetime,
        valid_until: datetime,
        conditions: dict[str, Any],
        is_active: bool,
        now: datetime,
    ) -> OfferRecord:
        rec = OfferRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            product_id=product_id,
            title=title,
            description=description,
            discount_type=discount_type,
            discount_value=discount_value,
            valid_from=valid_from,
            valid_until=valid_until,
            conditions=dict(conditions),
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        self._auth.offers[rec.id] = rec
        return rec

    async def update_offer(
        self,
        *,
        org_id: uuid.UUID,
        offer_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> OfferRecord | None:
        rec = await self.get_offer(org_id, offer_id)
        if rec is None:
            return None
        updated = replace(
            rec,
            title=fields.get("title", rec.title),
            description=fields.get("description", rec.description),
            discount_type=fields.get("discount_type", rec.discount_type),
            discount_value=fields.get("discount_value", rec.discount_value),
            valid_from=fields.get("valid_from", rec.valid_from),
            valid_until=fields.get("valid_until", rec.valid_until),
            conditions=dict(fields.get("conditions", rec.conditions)),
            is_active=fields.get("is_active", rec.is_active),
            updated_at=now,
        )
        self._auth.offers[offer_id] = updated
        return updated

    async def delete_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> bool:
        rec = await self.get_offer(org_id, offer_id)
        if rec is None:
            return False
        del self._auth.offers[offer_id]
        return True

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth.commits += 1


@dataclass
class StubClock:
    """Mutable UTC test clock avoiding flaky real-time sleeps in rate-limit tests."""

    current: datetime = field(default_factory=lambda: datetime.now(UTC))

    def now(self) -> datetime:
        """Return current simulated UTC timestamp."""
        return self.current

    def advance(self, seconds: float) -> datetime:
        """Advance simulated clock by seconds."""
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


@dataclass
class AuthTestHarness:
    """Bundled TestClient, in-memory repos, rate-limit double, clock, delays, and settings."""

    client: TestClient
    repo: InMemoryAuthRepository
    rate_limits: InMemoryRateLimitBackend
    email_sink: ConsoleEmailSink
    settings: Settings
    password_service: PasswordService
    clock: StubClock
    recorded_delays: list[float]
    org_repo: InMemoryOrgRepository
    audit_repo: InMemoryAuditRepository
    mfa_repo: InMemoryMfaRepository
    template_repo: InMemoryTemplateRepository
    catalog_repo: InMemoryCatalogRepository

    def new_client(self, *, cookies: dict[str, str] | None = None) -> TestClient:
        """Create a separate HTTPS TestClient sharing app state and repos cleanly."""
        return TestClient(self.client.app, base_url="https://testserver", cookies=cookies)


def _noop_delay_recorder(bucket: list[float]) -> Callable[[float], Awaitable[None]]:
    async def _record(seconds: float) -> None:
        bucket.append(seconds)

    return _record


@pytest.fixture
def auth_harness() -> AuthTestHarness:
    """Construct an HTTPS TestClient backed by in-memory repo & shared rate-limit doubles."""
    import secrets

    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        secret_key=secrets.token_hex(32),
    )
    app = create_app(settings)
    repo = InMemoryAuthRepository()
    org_repo = InMemoryOrgRepository(repo)
    audit_repo = InMemoryAuditRepository(repo)
    mfa_repo = InMemoryMfaRepository(repo)
    template_repo = InMemoryTemplateRepository(repo)
    catalog_repo = InMemoryCatalogRepository(repo)
    rate_limits = InMemoryRateLimitBackend()
    email_sink = ConsoleEmailSink()
    password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)
    clock = StubClock()
    recorded_delays: list[float] = []

    app.state.email_sender = email_sink
    app.state.password_service = password_service
    app.state.rate_limit_clock = clock.now
    app.state.rate_limit_delay_fn = _noop_delay_recorder(recorded_delays)
    app.dependency_overrides[get_auth_repository] = lambda: repo
    app.dependency_overrides[get_org_repository] = lambda: org_repo
    app.dependency_overrides[get_audit_repository] = lambda: audit_repo
    app.dependency_overrides[get_mfa_repository] = lambda: mfa_repo
    app.dependency_overrides[get_template_repository] = lambda: template_repo
    app.dependency_overrides[get_catalog_repository] = lambda: catalog_repo
    app.dependency_overrides[get_rate_limit_backend] = lambda: rate_limits

    client = TestClient(app, base_url="https://testserver")
    return AuthTestHarness(
        client=client,
        repo=repo,
        org_repo=org_repo,
        audit_repo=audit_repo,
        mfa_repo=mfa_repo,
        template_repo=template_repo,
        catalog_repo=catalog_repo,
        rate_limits=rate_limits,
        email_sink=email_sink,
        settings=settings,
        password_service=password_service,
        clock=clock,
        recorded_delays=recorded_delays,
    )
