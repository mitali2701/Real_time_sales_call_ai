"""Test fixtures and in-memory doubles for offline auth and rate-limit API tests."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.email import ConsoleEmailSink
from app.auth.repository import AuditEventInput, SessionRecord, UserRecord
from app.auth.router import get_auth_repository
from app.auth.security import PasswordService
from app.config import Settings
from app.core.rate_limit import (
    RateLimitDecision,
    RateLimitPolicy,
    _compute_progressive_delay,
    _seconds_until,
    get_rate_limit_backend,
)
from app.main import create_app


@dataclass
class InMemoryOrg:
    """In-memory organization row matching CNV-007 schema defaults."""

    id: uuid.UUID
    name: str
    industry: str
    status: str = "active"


@dataclass
class InMemoryMembership:
    """In-memory organization membership row."""

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    status: str = "active"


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
    sessions: dict[uuid.UUID, SessionRecord] = field(default_factory=dict)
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
        self.orgs[org_id] = InMemoryOrg(id=org_id, name=org_name, industry=industry)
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
        )
        self.sessions[record.id] = record
        return record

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
        self.audit_logs.append(event)

    async def commit(self) -> None:
        self.commits += 1

    def expire_all_email_tokens(self) -> None:
        """Test helper simulating token expiration."""
        past = datetime(2020, 1, 1, tzinfo=UTC)
        for token in self.email_tokens.values():
            token.expires_at = past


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
    """Bundled TestClient, in-memory repo, rate-limit double, clock, delays, and settings."""

    client: TestClient
    repo: InMemoryAuthRepository
    rate_limits: InMemoryRateLimitBackend
    email_sink: ConsoleEmailSink
    settings: Settings
    password_service: PasswordService
    clock: StubClock
    recorded_delays: list[float]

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
    app.dependency_overrides[get_rate_limit_backend] = lambda: rate_limits

    client = TestClient(app, base_url="https://testserver")
    return AuthTestHarness(
        client=client,
        repo=repo,
        rate_limits=rate_limits,
        email_sink=email_sink,
        settings=settings,
        password_service=password_service,
        clock=clock,
        recorded_delays=recorded_delays,
    )
