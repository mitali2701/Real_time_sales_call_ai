"""Test fixtures and in-memory AuthRepository fake for offline auth API tests."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.auth.email import ConsoleEmailSink
from app.auth.repository import AuditEventInput, SessionRecord, UserRecord
from app.auth.router import get_auth_repository
from app.auth.security import PasswordService
from app.config import Settings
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
    """In-memory email verification token row."""

    id: uuid.UUID
    user_id: uuid.UUID
    token_hash: str
    purpose: str
    expires_at: datetime
    used_at: datetime | None = None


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

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self.audit_logs.append(event)

    async def commit(self) -> None:
        self.commits += 1

    def expire_all_email_tokens(self) -> None:
        """Test helper simulating token expiration beyond 24 hours."""
        past = datetime(2020, 1, 1, tzinfo=UTC)
        for token in self.email_tokens.values():
            token.expires_at = past


@dataclass
class AuthTestHarness:
    """Bundled TestClient, in-memory repository, email sink, and settings."""

    client: TestClient
    repo: InMemoryAuthRepository
    email_sink: ConsoleEmailSink
    settings: Settings
    password_service: PasswordService


@pytest.fixture
def auth_harness() -> AuthTestHarness:
    """Construct an HTTPS TestClient backed by an in-memory repository and console sink."""
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        secret_key="test-secret-key-for-auth-suite-32bytes-min",
    )
    app = create_app(settings)
    repo = InMemoryAuthRepository()
    email_sink = ConsoleEmailSink()
    password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)

    app.state.email_sender = email_sink
    app.state.password_service = password_service
    app.dependency_overrides[get_auth_repository] = lambda: repo

    client = TestClient(app, base_url="https://testserver")
    return AuthTestHarness(
        client=client,
        repo=repo,
        email_sink=email_sink,
        settings=settings,
        password_service=password_service,
    )
