"""Test fixtures and in-memory doubles for offline auth and rate-limit API tests."""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.adapters.base import (
    LLMAdapter,
    LLMAdapterError,
    LLMGenerateRequest,
    LLMGenerateResult,
)
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import InMemoryAiUsageRepository, ModelRouter
from app.ai.schemas.tasks import ConversationAnalysisV1Out
from app.analytics.repository import InMemoryAnalyticsRepository, get_analytics_repository
from app.auth.email import ConsoleEmailSink
from app.auth.mfa import MfaCredentialRecord, get_mfa_repository
from app.auth.repository import (
    AuditEventInput,
    OAuthIdentityRecord,
    OAuthStateRecord,
    SessionRecord,
    UserRecord,
)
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
from app.consent.repository import (
    ConsentRecordItem,
    ConsentType,
    ConversationRecord,
    CustomerRecord,
    LawfulBasis,
    RetentionBounds,
)
from app.consent.router import get_consent_repository
from app.conversations.analysis import (
    ConversationAnalysisRecord,
    get_conversation_analysis_repository,
    get_model_router,
)
from app.core.audit import (
    AuditRecord,
    AuditResult,
    get_audit_repository,
    sanitize_audit_diff,
)
from app.core.jobs import JobRecord, get_job_repository
from app.core.rate_limit import (
    RateLimitDecision,
    RateLimitPolicy,
    _compute_progressive_delay,
    _seconds_until,
    get_rate_limit_backend,
)
from app.crm.repository import InMemoryCrmRepository, get_crm_repository
from app.knowledge.chunker import ChunkDraft
from app.knowledge.repository import (
    DocumentChunkRecord,
    DocumentVersionRecord,
    FileObjectRecord,
    KnowledgeDocumentRecord,
)
from app.knowledge.retrieval import (
    _STOPWORDS,
    RankedCandidate,
    cosine_similarity,
    get_retrieval_repository,
)
from app.knowledge.router import get_file_storage_backend, get_knowledge_repository
from app.knowledge.storage import LocalFileStorageBackend
from app.main import create_app
from app.orgs.repository import (
    InvitationRecord,
    OrgMemberRecord,
    OrgRecord,
    UserOrgMembershipRecord,
)
from app.orgs.router import get_org_repository
from app.orgs.setup import (
    BranchRecord,
    DuplicateBranchError,
    RetentionPolicyRecord,
    SetupRepository,
    SetupResourceCounts,
    get_setup_repository,
)
from app.speech.diarization import (
    ParticipantRecord,
    SpeakerRole,
    get_participant_repository,
)
from app.speech.repository import ConversationSegmentRecord
from app.speech.router import get_speech_repository
from app.speech.transcriber import TranscribedSegment
from app.support.repository import InMemorySupportRepository, get_support_repository
from app.workflows.repository import InMemoryWorkflowRepository, get_workflow_repository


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
            if row.window_expires_at < now and (row.locked_until is None or row.locked_until < now)
        ][:batch_limit]
        for key in expired:
            del self.buckets[key]
        return len(expired)


@dataclass
class InMemoryAuthRepository:
    """Deterministic in-memory AuthRepository double for fast offline tests."""

    orgs: dict[uuid.UUID, InMemoryOrg] = field(default_factory=dict)
    users: dict[uuid.UUID, UserRecord] = field(default_factory=dict)
    oauth_identities: list[OAuthIdentityRecord] = field(default_factory=list)
    oauth_states: dict[uuid.UUID, OAuthStateRecord] = field(default_factory=dict)
    memberships: list[InMemoryMembership] = field(default_factory=list)
    email_tokens: dict[str, InMemoryEmailToken] = field(default_factory=dict)
    invitations: dict[uuid.UUID, InvitationRecord] = field(default_factory=dict)
    sessions: dict[uuid.UUID, SessionRecord] = field(default_factory=dict)
    mfa_credentials: dict[uuid.UUID, MfaCredentialRecord] = field(default_factory=dict)
    org_settings: dict[uuid.UUID, OrgSettingsRecord] = field(default_factory=dict)
    products: dict[uuid.UUID, ProductRecord] = field(default_factory=dict)
    offers: dict[uuid.UUID, OfferRecord] = field(default_factory=dict)
    file_objects: dict[uuid.UUID, FileObjectRecord] = field(default_factory=dict)
    knowledge_docs: dict[uuid.UUID, KnowledgeDocumentRecord] = field(default_factory=dict)
    document_versions: dict[uuid.UUID, DocumentVersionRecord] = field(default_factory=dict)
    document_chunks: dict[uuid.UUID, DocumentChunkRecord] = field(default_factory=dict)
    chunk_embeddings: dict[uuid.UUID, tuple[str, list[float]]] = field(default_factory=dict)
    jobs: dict[uuid.UUID, JobRecord] = field(default_factory=dict)
    branches: dict[uuid.UUID, BranchRecord] = field(default_factory=dict)
    retention_policies: dict[uuid.UUID, RetentionPolicyRecord] = field(default_factory=dict)
    audit_logs: list[AuditEventInput] = field(default_factory=list)
    commits: int = 0
    rollbacks: int = 0
    _pending_kb_snapshot: (
        tuple[
            dict[uuid.UUID, KnowledgeDocumentRecord],
            dict[uuid.UUID, DocumentVersionRecord],
            dict[uuid.UUID, DocumentChunkRecord],
        ]
        | None
    ) = None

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

    async def replace_email_verification_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        for tok in self.email_tokens.values():
            if tok.user_id == user_id and tok.purpose == "verify_email" and tok.used_at is None:
                tok.used_at = now
        self.email_tokens[token_hash] = InMemoryEmailToken(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            purpose="verify_email",
            expires_at=expires_at,
        )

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

    async def get_oauth_identity(
        self,
        *,
        provider: str,
        provider_user_id: str,
    ) -> OAuthIdentityRecord | None:
        for row in self.oauth_identities:
            if row.provider == provider and row.provider_user_id == provider_user_id:
                return row
        return None

    async def list_user_oauth_identities(self, user_id: uuid.UUID) -> list[OAuthIdentityRecord]:
        return [row for row in self.oauth_identities if row.user_id == user_id]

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
        uid = uuid.uuid4()
        user = UserRecord(
            id=uid,
            email=email,
            password_hash=password_hash,
            email_verified_at=now,
            is_platform_admin=False,
        )
        self.users[uid] = user
        self.oauth_identities.append(
            OAuthIdentityRecord(
                id=uuid.uuid4(),
                user_id=uid,
                provider=provider,
                provider_user_id=provider_user_id,
                provider_login=provider_login,
                verified_email=email,
                created_at=now,
                updated_at=now,
            )
        )
        return user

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
        for idx, row in enumerate(self.oauth_identities):
            if row.user_id == user_id and row.provider == provider:
                updated = OAuthIdentityRecord(
                    id=row.id,
                    user_id=user_id,
                    provider=provider,
                    provider_user_id=provider_user_id,
                    provider_login=provider_login,
                    verified_email=verified_email,
                    created_at=row.created_at,
                    updated_at=now,
                )
                self.oauth_identities[idx] = updated
                return updated
        created = OAuthIdentityRecord(
            id=uuid.uuid4(),
            user_id=user_id,
            provider=provider,
            provider_user_id=provider_user_id,
            provider_login=provider_login,
            verified_email=verified_email,
            created_at=now,
            updated_at=now,
        )
        self.oauth_identities.append(created)
        return created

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
        rec = OAuthStateRecord(
            id=uuid.uuid4(),
            cookie_hash=cookie_hash,
            state_hash=state_hash,
            code_verifier=code_verifier,
            next_path=next_path,
            mode=mode,
            link_user_id=link_user_id,
            expires_at=expires_at,
            consumed_at=None,
            created_at=now,
        )
        self.oauth_states[rec.id] = rec
        return rec

    async def consume_oauth_state(
        self,
        *,
        cookie_hash: str,
        state_hash: str,
        now: datetime,
    ) -> OAuthStateRecord | None:
        for sid, row in self.oauth_states.items():
            if (
                hmac.compare_digest(row.cookie_hash, cookie_hash)
                and hmac.compare_digest(row.state_hash, state_hash)
                and row.consumed_at is None
                and row.expires_at > now
            ):
                updated = replace(row, consumed_at=now)
                self.oauth_states[sid] = updated
                return updated
        return None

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

    async def count_user_owned_orgs(self, user_id: uuid.UUID) -> int:
        owned = 0
        for m in self._auth.memberships:
            if m.user_id != user_id or m.role != "owner" or m.status != "active":
                continue
            org = self._auth.orgs.get(m.org_id)
            if org is not None and org.status == "active":
                owned += 1
        return owned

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

    async def has_pending_invitation(self, *, org_id: uuid.UUID, email: str, now: datetime) -> bool:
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

    async def lookup_invitation_by_token_hash(self, token_hash: str) -> InvitationRecord | None:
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
                self._auth.invitations[inv_id] = replace(inv, status="accepted", accepted_at=now)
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
                dict(existing.ai_settings) if existing is not None else {"cloud_opt_in": False}
            ),
            enabled_modules=list(existing.enabled_modules) if existing is not None else [],
            setup_state=(
                dict(existing.setup_state) if existing is not None else {"completed_steps": []}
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
        self._auth._pending_kb_snapshot = None
        self._auth.commits += 1

    async def rollback(self) -> None:
        snap = self._auth._pending_kb_snapshot
        if snap is not None:
            docs_snap, vers_snap, chunks_snap = snap
            self._auth.knowledge_docs = dict(docs_snap)
            self._auth.document_versions = dict(vers_snap)
            self._auth.document_chunks = dict(chunks_snap)
            self._auth._pending_kb_snapshot = None
        self._auth.rollbacks += 1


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
        self._auth._pending_kb_snapshot = None
        self._auth.commits += 1

    async def rollback(self) -> None:
        snap = self._auth._pending_kb_snapshot
        if snap is not None:
            docs_snap, vers_snap, chunks_snap = snap
            self._auth.knowledge_docs = dict(docs_snap)
            self._auth.document_versions = dict(vers_snap)
            self._auth.document_chunks = dict(chunks_snap)
            self._auth._pending_kb_snapshot = None
        self._auth.rollbacks += 1


class InMemoryJobQueueRepository:
    """In-memory JobQueueRepository double for CNV-019 unit/API tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def enqueue_job(
        self,
        *,
        org_id: uuid.UUID,
        job_type: str,
        resource_type: str,
        resource_id: uuid.UUID,
        payload: dict[str, Any],
        max_attempts: int,
        now: datetime,
    ) -> JobRecord:
        rec = JobRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            job_type=job_type,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=dict(payload),
            state="queued",
            attempts=0,
            max_attempts=max_attempts,
            run_after=now,
            locked_at=None,
            locked_by=None,
            last_error=None,
            created_at=now,
            updated_at=now,
            finished_at=None,
        )
        self._auth.jobs[rec.id] = rec
        return rec

    async def get_job(self, org_id: uuid.UUID, job_id: uuid.UUID) -> JobRecord | None:
        rec = self._auth.jobs.get(job_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def claim_job_by_id(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        worker_id: str,
        now: datetime,
    ) -> JobRecord | None:
        j = self._auth.jobs.get(job_id)
        if j is None or j.org_id != org_id or j.state != "queued" or j.attempts >= j.max_attempts:
            return None
        updated = replace(
            j,
            state="running",
            attempts=j.attempts + 1,
            locked_at=now,
            locked_by=worker_id,
            updated_at=now,
        )
        self._auth.jobs[job_id] = updated
        return updated

    async def claim_next_jobs(
        self,
        *,
        job_type: str | None,
        worker_id: str,
        limit: int,
        stale_seconds: int,
        now: datetime,
    ) -> list[JobRecord]:
        stale_cutoff = now - timedelta(seconds=stale_seconds)
        candidates = [
            j
            for j in self._auth.jobs.values()
            if (job_type is None or j.job_type == job_type)
            and (
                (j.state == "queued" and j.run_after <= now)
                or (j.state == "running" and j.locked_at is not None and j.locked_at < stale_cutoff)
            )
            and j.attempts < j.max_attempts
        ]
        candidates.sort(key=lambda j: (j.run_after, j.created_at))
        claimed: list[JobRecord] = []
        for j in candidates[:limit]:
            updated = replace(
                j,
                state="running",
                attempts=j.attempts + 1,
                locked_at=now,
                locked_by=worker_id,
                updated_at=now,
            )
            self._auth.jobs[j.id] = updated
            claimed.append(updated)
        return claimed

    async def mark_succeeded(
        self, *, org_id: uuid.UUID, job_id: uuid.UUID, now: datetime
    ) -> JobRecord | None:
        rec = await self.get_job(org_id, job_id)
        if rec is None:
            return None
        updated = replace(
            rec,
            state="succeeded",
            last_error=None,
            locked_at=None,
            locked_by=None,
            updated_at=now,
            finished_at=now,
        )
        self._auth.jobs[job_id] = updated
        return updated

    async def mark_failed_or_retry(
        self,
        *,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
        error_message: str,
        retryable: bool,
        now: datetime,
    ) -> JobRecord | None:
        rec = await self.get_job(org_id, job_id)
        if rec is None:
            return None
        safe_err = error_message.strip()[:500]
        if retryable and rec.attempts < rec.max_attempts:
            delay_seconds = min(300, 2 ** max(0, rec.attempts))
            updated = replace(
                rec,
                state="queued",
                run_after=now + timedelta(seconds=delay_seconds),
                last_error=safe_err,
                locked_at=None,
                locked_by=None,
                updated_at=now,
            )
        else:
            updated = replace(
                rec,
                state="dead_letter" if rec.attempts >= rec.max_attempts else "failed",
                last_error=safe_err,
                locked_at=None,
                locked_by=None,
                updated_at=now,
                finished_at=now,
            )
        self._auth.jobs[job_id] = updated
        return updated


class InMemoryKnowledgeRepository:
    """In-memory KnowledgeRepository double for CNV-019/020/022 offline tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def create_file_and_document_version(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID | None,
        title: str,
        kind: str,
        language: str,
        branch_id: uuid.UUID | None,
        storage_key: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> tuple[FileObjectRecord, KnowledgeDocumentRecord, DocumentVersionRecord]:
        file_rec = FileObjectRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            storage_key=storage_key,
            original_filename=original_filename,
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
            created_by=created_by,
            created_at=now,
        )
        self._auth.file_objects[file_rec.id] = file_rec

        if document_id is None:
            doc_rec = KnowledgeDocumentRecord(
                id=uuid.uuid4(),
                org_id=org_id,
                title=title,
                kind=kind,
                language=language,
                branch_id=branch_id,
                active_version_id=None,
                status="pending",
                failure_reason=None,
                warning_flags=(),
                created_by=created_by,
                created_at=now,
                updated_at=now,
            )
            self._auth.knowledge_docs[doc_rec.id] = doc_rec
            next_version = 1
        else:
            existing = self._auth.knowledge_docs.get(document_id)
            if existing is None or existing.org_id != org_id:
                raise LookupError("Target document does not exist in active organization.")
            doc_rec = replace(existing, title=title, kind=kind, language=language, updated_at=now)
            self._auth.knowledge_docs[doc_rec.id] = doc_rec
            prior = [
                v.version_number
                for v in self._auth.document_versions.values()
                if v.org_id == org_id and v.document_id == document_id
            ]
            next_version = (max(prior) if prior else 0) + 1

        ver_rec = DocumentVersionRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            document_id=doc_rec.id,
            version_number=next_version,
            file_object_id=file_rec.id,
            status="pending",
            is_active=False,
            failure_reason=None,
            warning_flags=(),
            page_count=None,
            chunk_count=0,
            created_at=now,
            activated_at=None,
        )
        self._auth.document_versions[ver_rec.id] = ver_rec
        return file_rec, doc_rec, ver_rec

    async def list_documents(self, org_id: uuid.UUID) -> list[KnowledgeDocumentRecord]:
        rows = [d for d in self._auth.knowledge_docs.values() if d.org_id == org_id]
        rows.sort(key=lambda d: d.updated_at, reverse=True)
        return rows

    async def get_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> KnowledgeDocumentRecord | None:
        doc = self._auth.knowledge_docs.get(document_id)
        if doc is None or doc.org_id != org_id:
            return None
        return doc

    async def list_versions(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[DocumentVersionRecord]:
        rows = [
            v
            for v in self._auth.document_versions.values()
            if v.org_id == org_id and v.document_id == document_id
        ]
        rows.sort(key=lambda v: v.version_number, reverse=True)
        return rows

    async def get_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> DocumentVersionRecord | None:
        ver = self._auth.document_versions.get(version_id)
        if ver is None or ver.org_id != org_id:
            return None
        return ver

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        rec = self._auth.file_objects.get(file_object_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def list_file_keys_for_document(
        self, org_id: uuid.UUID, document_id: uuid.UUID
    ) -> list[str]:
        f_ids = {
            v.file_object_id
            for v in self._auth.document_versions.values()
            if v.org_id == org_id and v.document_id == document_id
        }
        return [
            self._auth.file_objects[f_id].storage_key
            for f_id in f_ids
            if f_id in self._auth.file_objects
        ]

    async def mark_version_processing(
        self, *, org_id: uuid.UUID, version_id: uuid.UUID, now: datetime
    ) -> None:
        ver = self._auth.document_versions.get(version_id)
        if ver is not None and ver.org_id == org_id:
            self._auth.document_versions[version_id] = replace(ver, status="processing")

    async def activate_version_with_chunks(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        page_count: int | None,
        warning_flags: list[str],
        chunks: list[ChunkDraft],
        now: datetime,
    ) -> list[DocumentChunkRecord]:
        doc = self._auth.knowledge_docs.get(document_id)
        ver = self._auth.document_versions.get(version_id)
        if doc is None or doc.org_id != org_id or ver is None or ver.org_id != org_id:
            return []

        if self._auth._pending_kb_snapshot is None:
            self._auth._pending_kb_snapshot = (
                dict(self._auth.knowledge_docs),
                dict(self._auth.document_versions),
                dict(self._auth.document_chunks),
            )

        for cid, ch in list(self._auth.document_chunks.items()):
            if ch.org_id == org_id and ch.version_id == version_id:
                del self._auth.document_chunks[cid]
            elif ch.org_id == org_id and ch.document_id == document_id and ch.is_active:
                self._auth.document_chunks[cid] = replace(ch, is_active=False)

        for vid, v in list(self._auth.document_versions.items()):
            if v.org_id == org_id and v.document_id == document_id and v.is_active:
                self._auth.document_versions[vid] = replace(v, is_active=False)

        inserted: list[DocumentChunkRecord] = []
        for draft in chunks:
            c_rec = DocumentChunkRecord(
                id=uuid.uuid4(),
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                version_number=ver.version_number,
                chunk_index=draft.chunk_index,
                kind=doc.kind,
                section=draft.section,
                page_number=draft.page_number,
                language=doc.language,
                branch_id=doc.branch_id,
                content=draft.content,
                token_count=draft.token_count,
                is_active=True,
                chunk_metadata=dict(draft.chunk_metadata),
            )
            self._auth.document_chunks[c_rec.id] = c_rec
            inserted.append(c_rec)

        self._auth.document_versions[version_id] = replace(
            ver,
            status="indexed",
            is_active=True,
            failure_reason=None,
            warning_flags=tuple(warning_flags),
            page_count=page_count,
            chunk_count=len(inserted),
            activated_at=now,
        )
        self._auth.knowledge_docs[document_id] = replace(
            doc,
            active_version_id=version_id,
            status="indexed",
            failure_reason=None,
            warning_flags=tuple(warning_flags),
            updated_at=now,
        )
        return inserted

    async def mark_version_pending_retry(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        retry_reason: str,
        now: datetime,
    ) -> None:
        ver = self._auth.document_versions.get(version_id)
        if ver is not None and ver.org_id == org_id:
            self._auth.document_versions[version_id] = replace(
                ver,
                status="pending",
                is_active=False,
                failure_reason=retry_reason[:500],
            )
        doc = self._auth.knowledge_docs.get(document_id)
        if doc is not None and doc.org_id == org_id:
            self._auth.knowledge_docs[document_id] = replace(
                doc,
                status="pending" if doc.active_version_id is None else doc.status,
                failure_reason=retry_reason[:500],
                updated_at=now,
            )

    async def mark_version_failed(
        self,
        *,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        failure_reason: str,
        warning_flags: list[str],
        now: datetime,
    ) -> None:
        ver = self._auth.document_versions.get(version_id)
        if ver is not None and ver.org_id == org_id:
            self._auth.document_versions[version_id] = replace(
                ver,
                status="failed",
                is_active=False,
                failure_reason=failure_reason[:500],
                warning_flags=tuple(warning_flags),
            )
        doc = self._auth.knowledge_docs.get(document_id)
        if doc is not None and doc.org_id == org_id:
            self._auth.knowledge_docs[document_id] = replace(
                doc,
                status="failed" if doc.active_version_id is None else doc.status,
                failure_reason=failure_reason[:500],
                warning_flags=tuple(warning_flags),
                updated_at=now,
            )

    async def list_chunks_for_version(
        self, org_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[DocumentChunkRecord]:
        rows = [
            c
            for c in self._auth.document_chunks.values()
            if c.org_id == org_id and c.version_id == version_id
        ]
        rows.sort(key=lambda c: c.chunk_index)
        return rows

    async def delete_document(self, org_id: uuid.UUID, document_id: uuid.UUID) -> bool:
        doc = self._auth.knowledge_docs.get(document_id)
        if doc is None or doc.org_id != org_id:
            return False
        f_ids = {
            v.file_object_id
            for v in self._auth.document_versions.values()
            if v.org_id == org_id and v.document_id == document_id
        }
        for cid in [
            c_id
            for c_id, ch in self._auth.document_chunks.items()
            if ch.org_id == org_id and ch.document_id == document_id
        ]:
            del self._auth.document_chunks[cid]
        v_ids = [
            v_id
            for v_id, ver in self._auth.document_versions.items()
            if ver.org_id == org_id and ver.document_id == document_id
        ]
        for vid in v_ids:
            del self._auth.document_versions[vid]
        if v_ids:
            v_id_set = set(v_ids)
            for jid in [
                j_id
                for j_id, job in self._auth.jobs.items()
                if job.org_id == org_id
                and job.resource_type == "document_version"
                and job.resource_id in v_id_set
                and job.state == "queued"
            ]:
                del self._auth.jobs[jid]
        for fid in f_ids:
            self._auth.file_objects.pop(fid, None)
        del self._auth.knowledge_docs[document_id]
        return True

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth._pending_kb_snapshot = None
        self._auth.commits += 1

    async def rollback(self) -> None:
        snap = self._auth._pending_kb_snapshot
        if snap is not None:
            docs_snap, vers_snap, chunks_snap = snap
            self._auth.knowledge_docs = dict(docs_snap)
            self._auth.document_versions = dict(vers_snap)
            self._auth.document_chunks = dict(chunks_snap)
            self._auth._pending_kb_snapshot = None
        self._auth.rollbacks += 1


class InMemoryRetrievalRepository:
    """In-memory hybrid vector + keyword retrieval double for offline CNV-020 tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def store_chunk_embeddings(
        self,
        *,
        org_id: uuid.UUID,
        model_name: str,
        chunk_embeddings: dict[uuid.UUID, list[float]],
    ) -> None:
        from app.knowledge.retrieval import EmbeddingError

        for cid, vec in chunk_embeddings.items():
            if len(vec) != 1024:
                raise EmbeddingError(f"Expected 1024-dim vector, received {len(vec)}.")
            ch = self._auth.document_chunks.get(cid)
            if ch is not None and ch.org_id == org_id:
                self._auth.chunk_embeddings[cid] = (model_name, list(vec))

    def _active_chunks(
        self,
        *,
        org_id: uuid.UUID,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
    ) -> list[DocumentChunkRecord]:
        return [
            c
            for c in self._auth.document_chunks.values()
            if c.org_id == org_id
            and c.is_active
            and (kind is None or c.kind == kind)
            and (branch_id is None or c.branch_id == branch_id)
            and (language is None or c.language == language)
        ]

    async def search_vector(
        self,
        *,
        org_id: uuid.UUID,
        query_embedding: list[float],
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
        embedding_model: str | None = None,
    ) -> list[RankedCandidate]:
        from app.knowledge.retrieval import EmbeddingError

        if len(query_embedding) != 1024:
            raise EmbeddingError(f"Expected 1024-dim vector, received {len(query_embedding)}.")
        scored: list[tuple[float, DocumentChunkRecord]] = []
        for ch in self._active_chunks(
            org_id=org_id, kind=kind, branch_id=branch_id, language=language
        ):
            stored = self._auth.chunk_embeddings.get(ch.id)
            if stored is None:
                continue
            if embedding_model is not None and stored[0] != embedding_model:
                continue
            sim = cosine_similarity(query_embedding, stored[1])
            scored.append((sim, ch))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        out: list[RankedCandidate] = []
        for rank, (sim, ch) in enumerate(scored[:limit], start=1):
            doc = self._auth.knowledge_docs.get(ch.document_id)
            out.append(
                RankedCandidate(
                    chunk_id=ch.id,
                    org_id=ch.org_id,
                    document_id=ch.document_id,
                    document_title=doc.title if doc else "Document",
                    version_number=ch.version_number,
                    kind=ch.kind,
                    section=ch.section,
                    page_number=ch.page_number,
                    language=ch.language,
                    branch_id=ch.branch_id,
                    content=ch.content,
                    rank=rank,
                    raw_score=sim,
                )
            )
        return out

    async def search_keyword(
        self,
        *,
        org_id: uuid.UUID,
        query: str,
        limit: int,
        kind: str | None,
        branch_id: uuid.UUID | None,
        language: str | None,
    ) -> list[RankedCandidate]:
        import re

        q_terms = {t for t in re.findall(r"[a-z0-9]{2,}", query.lower()) if t not in _STOPWORDS}
        if not q_terms:
            return []
        scored: list[tuple[float, DocumentChunkRecord]] = []
        for ch in self._active_chunks(
            org_id=org_id, kind=kind, branch_id=branch_id, language=language
        ):
            c_terms = set(re.findall(r"[a-z0-9]{2,}", ch.content.lower()))
            overlap = len(q_terms & c_terms)
            if overlap == 0:
                continue
            score = overlap / len(q_terms)
            scored.append((score, ch))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        out: list[RankedCandidate] = []
        for rank, (score, ch) in enumerate(scored[:limit], start=1):
            doc = self._auth.knowledge_docs.get(ch.document_id)
            out.append(
                RankedCandidate(
                    chunk_id=ch.id,
                    org_id=ch.org_id,
                    document_id=ch.document_id,
                    document_title=doc.title if doc else "Document",
                    version_number=ch.version_number,
                    kind=ch.kind,
                    section=ch.section,
                    page_number=ch.page_number,
                    language=ch.language,
                    branch_id=ch.branch_id,
                    content=ch.content,
                    rank=rank,
                    raw_score=score,
                )
            )
        return out

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth.commits += 1


class InMemorySetupRepository(SetupRepository):
    """In-memory SetupRepository double for CNV-017 offline tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo

    async def get_org_name_industry(self, org_id: uuid.UUID) -> tuple[str, str] | None:
        org = self._auth.orgs.get(org_id)
        return (org.name, org.industry) if org is not None else None

    async def update_org_name(self, org_id: uuid.UUID, name: str, now: datetime) -> None:
        org = self._auth.orgs.get(org_id)
        if org is not None:
            org.name = name
            org.updated_at = now

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None:
        rec = self._auth.org_settings.get(org_id)
        if rec is None:
            tpl_repo = InMemoryTemplateRepository(self._auth)
            return await tpl_repo.get_org_settings(org_id)
        return rec

    async def update_business_profile(
        self, org_id: uuid.UUID, business_profile: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        cur = await self.get_org_settings(org_id)
        if cur is None:
            return None
        updated = replace(cur, business_profile=dict(business_profile), updated_at=now)
        self._auth.org_settings[org_id] = updated
        return updated

    async def update_ai_settings(
        self, org_id: uuid.UUID, ai_settings: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        cur = await self.get_org_settings(org_id)
        if cur is None:
            return None
        updated = replace(cur, ai_settings=dict(ai_settings), updated_at=now)
        self._auth.org_settings[org_id] = updated
        return updated

    async def update_setup_state(
        self, org_id: uuid.UUID, setup_state: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        cur = await self.get_org_settings(org_id)
        if cur is None:
            return None
        updated = replace(cur, setup_state=dict(setup_state), updated_at=now)
        self._auth.org_settings[org_id] = updated
        return updated

    async def list_branches(self, org_id: uuid.UUID) -> list[BranchRecord]:
        rows = [b for b in self._auth.branches.values() if b.org_id == org_id]
        rows.sort(key=lambda b: b.created_at)
        return rows

    async def create_branch(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        city: str,
        address: str,
        phone: str,
        operating_hours: dict[str, str],
        is_active: bool,
        now: datetime,
    ) -> BranchRecord:
        if any(
            b.org_id == org_id and b.name.lower() == name.lower()
            for b in self._auth.branches.values()
        ):
            raise DuplicateBranchError("Duplicate branch name.")
        rec = BranchRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            name=name,
            city=city,
            address=address,
            phone=phone,
            operating_hours=dict(operating_hours),
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        self._auth.branches[rec.id] = rec
        return rec

    async def get_retention_policy(self, org_id: uuid.UUID) -> RetentionPolicyRecord | None:
        return self._auth.retention_policies.get(org_id)

    async def upsert_retention_policy(
        self,
        *,
        org_id: uuid.UUID,
        transcript_days: int,
        audit_days: int,
        audio_retention_enabled: bool,
        audio_days: int,
        consent_notice: str,
        updated_by: uuid.UUID,
        now: datetime,
    ) -> RetentionPolicyRecord:
        prev = self._auth.retention_policies.get(org_id)
        rec = RetentionPolicyRecord(
            id=prev.id if prev is not None else uuid.uuid4(),
            org_id=org_id,
            transcript_days=transcript_days,
            audit_days=audit_days,
            audio_retention_enabled=audio_retention_enabled,
            audio_days=audio_days,
            consent_notice=consent_notice,
            updated_by=updated_by,
            updated_at=now,
        )
        self._auth.retention_policies[org_id] = rec
        return rec

    async def count_resources(self, org_id: uuid.UUID) -> SetupResourceCounts:
        branches = sum(1 for b in self._auth.branches.values() if b.org_id == org_id)
        products = sum(1 for p in self._auth.products.values() if p.org_id == org_id)
        kb_docs = sum(1 for d in self._auth.knowledge_docs.values() if d.org_id == org_id)
        members = sum(
            1 for m in self._auth.memberships if m.org_id == org_id and m.status == "active"
        )
        invites = sum(
            1
            for inv in self._auth.invitations.values()
            if inv.org_id == org_id and inv.status == "pending"
        )
        return SetupResourceCounts(
            branches=branches,
            products=products,
            knowledge_documents=kb_docs,
            members_and_invites=members + invites,
        )

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth.commits += 1


class InMemoryConsentRepository:
    """In-memory ConsentRepository sharing retention/files/audit state for offline M3 tests."""

    def __init__(
        self,
        *,
        auth: InMemoryAuthRepository,
        setup: InMemorySetupRepository,
        knowledge: InMemoryKnowledgeRepository,
        crm: InMemoryCrmRepository | None = None,
    ) -> None:
        self._auth = auth
        self._setup = setup
        self._knowledge = knowledge
        self._crm = crm
        self.customers: dict[uuid.UUID, CustomerRecord] = {}
        self.conversations: dict[uuid.UUID, ConversationRecord] = {}
        self.consent_records: list[ConsentRecordItem] = []

    async def record_audit_event(self, event: AuditEventInput) -> None:
        self._auth.audit_logs.append(event)

    async def commit(self) -> None:
        self._auth.commits += 1

    async def get_retention_bounds(self, org_id: uuid.UUID) -> RetentionBounds:
        rec = self._auth.retention_policies.get(org_id)
        if rec is None:
            return RetentionBounds(
                transcript_days=365,
                audit_days=730,
                audio_retention_enabled=False,
                audio_days=30,
                consent_notice=(
                    "This call may be transcribed to assist our team during your conversation. "
                    "No audio is retained unless explicitly enabled."
                ),
            )
        return RetentionBounds(
            transcript_days=rec.transcript_days,
            audit_days=rec.audit_days,
            audio_retention_enabled=rec.audio_retention_enabled,
            audio_days=rec.audio_days,
            consent_notice=rec.consent_notice,
        )

    async def create_customer(
        self,
        *,
        org_id: uuid.UUID,
        full_name: str,
        email: str,
        phone: str,
        source: str,
        owner_user_id: uuid.UUID | None,
        now: datetime,
    ) -> CustomerRecord:
        rec = CustomerRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            full_name=full_name,
            email=email,
            phone=phone,
            source=source,
            owner_user_id=owner_user_id,
            preferences={},
            created_at=now,
            updated_at=now,
        )
        self.customers[rec.id] = rec
        return rec

    async def get_customer(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerRecord | None:
        rec = self.customers.get(customer_id)
        if rec is not None and rec.org_id == org_id:
            return rec
        if self._crm is not None:
            crm_rec = self._crm.customers.get(customer_id)
            if crm_rec is not None and crm_rec.org_id == org_id:
                return CustomerRecord(
                    id=crm_rec.id,
                    org_id=crm_rec.org_id,
                    full_name=crm_rec.full_name,
                    email=crm_rec.email,
                    phone=crm_rec.phone,
                    source=crm_rec.source,
                    owner_user_id=crm_rec.owner_user_id,
                    preferences=crm_rec.preferences,
                    created_at=crm_rec.created_at,
                    updated_at=crm_rec.updated_at,
                )
        return None

    async def create_conversation(
        self,
        *,
        org_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        owner_user_id: uuid.UUID | None,
        channel: str,
        title: str,
        language: str,
        expires_at: datetime | None,
        now: datetime,
    ) -> ConversationRecord:
        rec = ConversationRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            customer_id=customer_id,
            branch_id=branch_id,
            owner_user_id=owner_user_id,
            channel=channel,
            title=title,
            language=language,
            duration_seconds=None,
            status="created",
            audio_file_object_id=None,
            handoff_required=False,
            handoff_reason="",
            handoff_assignee_id=None,
            started_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        self.conversations[rec.id] = rec
        return rec

    async def get_conversation(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> ConversationRecord | None:
        rec = self.conversations.get(conversation_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def list_conversations(
        self,
        *,
        org_id: uuid.UUID,
        owner_user_id: uuid.UUID | None,
        status_filter: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ConversationRecord]:
        items = [
            c
            for c in self.conversations.values()
            if c.org_id == org_id
            and (owner_user_id is None or c.owner_user_id == owner_user_id)
            and (not status_filter or c.status == status_filter)
            and (not search or search.strip().lower() in c.title.lower())
        ]
        items.sort(key=lambda c: c.created_at, reverse=True)
        return items[max(0, offset) : max(0, offset) + limit]

    async def flag_handoff(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ConversationRecord | None:
        cur = await self.get_conversation(org_id, conversation_id)
        if cur is None:
            return None
        updated = replace(
            cur,
            handoff_required=True,
            handoff_reason=reason.strip()[:500],
            updated_at=now,
        )
        self.conversations[conversation_id] = updated
        return updated

    async def update_conversation_audio(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        audio_file_object_id: uuid.UUID | None,
        duration_seconds: int | None,
        status: str,
        now: datetime,
    ) -> ConversationRecord | None:
        cur = await self.get_conversation(org_id, conversation_id)
        if cur is None:
            return None
        updated = replace(
            cur,
            audio_file_object_id=audio_file_object_id,
            duration_seconds=(
                duration_seconds if duration_seconds is not None else cur.duration_seconds
            ),
            status=status,
            updated_at=now,
        )
        self.conversations[cur.id] = updated
        return updated

    async def append_consent_record(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        consent_type: ConsentType,
        granted: bool,
        notice_version: str,
        notice_text: str,
        lawful_basis: LawfulBasis,
        captured_by: uuid.UUID | None,
        now: datetime,
        withdrawn_at: datetime | None,
    ) -> ConsentRecordItem:
        rec = ConsentRecordItem(
            id=uuid.uuid4(),
            org_id=org_id,
            conversation_id=conversation_id,
            customer_id=customer_id,
            consent_type=consent_type,
            granted=granted,
            notice_version=notice_version,
            notice_text=notice_text,
            lawful_basis=lawful_basis,
            captured_by=captured_by,
            captured_at=now,
            withdrawn_at=withdrawn_at,
        )
        self.consent_records.append(rec)
        return rec

    async def list_consent_history(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConsentRecordItem]:
        items = [
            c
            for c in self.consent_records
            if c.org_id == org_id and c.conversation_id == conversation_id
        ]
        items.sort(key=lambda c: c.captured_at)
        return items

    async def delete_conversation_cascade(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> tuple[bool, list[str]]:
        conv = await self.get_conversation(org_id, conversation_id)
        if conv is None:
            return False, []
        blob_keys: list[str] = []
        if conv.audio_file_object_id is not None:
            f = self._auth.file_objects.pop(conv.audio_file_object_id, None)
            if f is not None and f.org_id == org_id:
                blob_keys.append(f.storage_key)
        self.conversations.pop(conversation_id, None)
        self.consent_records = [
            c
            for c in self.consent_records
            if not (c.org_id == org_id and c.conversation_id == conversation_id)
        ]
        return True, blob_keys

    async def delete_customer_cascade(
        self, org_id: uuid.UUID, customer_id: uuid.UUID
    ) -> tuple[bool, int, list[str]]:
        cust = await self.get_customer(org_id, customer_id)
        if cust is None:
            return False, 0, []
        convs = [
            c
            for c in self.conversations.values()
            if c.org_id == org_id and c.customer_id == customer_id
        ]
        all_keys: list[str] = []
        for conv in convs:
            _, keys = await self.delete_conversation_cascade(org_id, conv.id)
            all_keys.extend(keys)
        self.customers.pop(customer_id, None)
        return True, len(convs), all_keys

    async def purge_expired_data(
        self, *, org_id: uuid.UUID, now: datetime
    ) -> tuple[int, int, list[str]]:
        bounds = await self.get_retention_bounds(org_id)
        transcript_cutoff = now - timedelta(days=bounds.transcript_days)
        audio_cutoff = now - timedelta(days=bounds.audio_days)
        expired_convs = [
            c
            for c in list(self.conversations.values())
            if c.org_id == org_id
            and (
                (c.expires_at is not None and c.expires_at <= now)
                or c.created_at <= transcript_cutoff
            )
        ]
        blob_keys: list[str] = []
        for conv in expired_convs:
            _, keys = await self.delete_conversation_cascade(org_id, conv.id)
            blob_keys.extend(keys)

        kb_file_ids = {
            v.file_object_id
            for v in self._auth.document_versions.values()
            if v.org_id == org_id
        }
        expired_files = [
            f
            for f in list(self._auth.file_objects.values())
            if f.org_id == org_id
            and f.id not in kb_file_ids
            and (
                (f.expires_at is not None and f.expires_at <= now)
                or (f.content_type.startswith("audio/") and f.created_at <= audio_cutoff)
            )
        ]
        for f in expired_files:
            self._auth.file_objects.pop(f.id, None)
            if f.storage_key not in blob_keys:
                blob_keys.append(f.storage_key)
        return len(expired_convs), len(expired_files), blob_keys


class InMemorySpeechRepository:
    """In-memory SpeechRepository double sharing file_objects with InMemoryAuthRepository."""

    def __init__(self, auth: InMemoryAuthRepository) -> None:
        self._auth = auth
        self.segments: dict[uuid.UUID, list[ConversationSegmentRecord]] = {}

    async def create_temp_audio_file(
        self,
        *,
        org_id: uuid.UUID,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        created_by: uuid.UUID | None,
        expires_at: datetime,
        now: datetime,
    ) -> FileObjectRecord:
        rec = FileObjectRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            storage_key=storage_key,
            original_filename="audio_upload",
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
            created_by=created_by,
            created_at=now,
            expires_at=expires_at,
        )
        self._auth.file_objects[rec.id] = rec
        return rec

    async def get_file_object(
        self, org_id: uuid.UUID, file_object_id: uuid.UUID
    ) -> FileObjectRecord | None:
        rec = self._auth.file_objects.get(file_object_id)
        if rec is None or rec.org_id != org_id:
            return None
        return rec

    async def delete_file_object(self, org_id: uuid.UUID, file_object_id: uuid.UUID) -> str | None:
        rec = self._auth.file_objects.get(file_object_id)
        if rec is None or rec.org_id != org_id:
            return None
        self._auth.file_objects.pop(file_object_id, None)
        return rec.storage_key

    async def list_expired_temp_audio_files(
        self, *, org_id: uuid.UUID, now: datetime
    ) -> list[FileObjectRecord]:
        return [
            f
            for f in self._auth.file_objects.values()
            if f.org_id == org_id and f.expires_at is not None and f.expires_at <= now
        ]

    async def replace_segments(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        segments: list[TranscribedSegment],
        append: bool,
        now: datetime,
    ) -> list[ConversationSegmentRecord]:
        existing = list(self.segments.get(conversation_id, [])) if append else []
        base_idx = len(existing)
        created: list[ConversationSegmentRecord] = []
        for offset, seg in enumerate(segments):
            rec = ConversationSegmentRecord(
                id=uuid.uuid4(),
                org_id=org_id,
                conversation_id=conversation_id,
                segment_index=base_idx + offset,
                speaker_label=seg.speaker_label,
                speaker_role=seg.speaker_role,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                text=seg.text,
                confidence=round(seg.confidence, 3),
                words=[
                    {
                        "word": w.word,
                        "start_ms": w.start_ms,
                        "end_ms": w.end_ms,
                        "probability": w.probability,
                    }
                    for w in seg.words
                ],
                created_at=now,
            )
            created.append(rec)
        self.segments[conversation_id] = [*existing, *created]
        return created

    async def list_segments(
        self, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ConversationSegmentRecord]:
        return [s for s in self.segments.get(conversation_id, []) if s.org_id == org_id]

    async def commit(self) -> None:
        self._auth.commits += 1


class InMemoryConversationAnalysisRepository:
    """In-memory ConversationAnalysisRepository double for CNV-028/029 offline tests."""

    def __init__(self, auth_repo: InMemoryAuthRepository) -> None:
        self._auth = auth_repo
        self.analyses: dict[tuple[uuid.UUID, uuid.UUID], ConversationAnalysisRecord] = {}

    async def upsert_analysis(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        analysis: ConversationAnalysisV1Out,
        now: datetime,
    ) -> ConversationAnalysisRecord:
        existing = self.analyses.get((org_id, conversation_id))
        rec = ConversationAnalysisRecord(
            id=existing.id if existing else uuid.uuid4(),
            org_id=org_id,
            conversation_id=conversation_id,
            schema_version=analysis.schema_version,
            intent=analysis.intent,
            sentiment_label=analysis.sentiment.label,
            sentiment_score=float(analysis.sentiment.score),
            entities=analysis.entities.model_dump(mode="json"),
            requirements=list(analysis.requirements),
            objections=list(analysis.objections),
            summary=analysis.summary,
            analysis_payload=analysis.model_dump(mode="json"),
            provenance=analysis.provenance.model_dump(mode="json"),
            model_name=analysis.provenance.model,
            model_digest=analysis.provenance.digest,
            fallback_tier=analysis.provenance.tier,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self.analyses[(org_id, conversation_id)] = rec
        return rec

    async def get_analysis_for_conversation(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> ConversationAnalysisRecord | None:
        return self.analyses.get((org_id, conversation_id))

    async def commit(self) -> None:
        self._auth.commits += 1


class InMemoryParticipantRepository:
    """In-memory ParticipantRepository double for CNV-030 offline tests."""

    def __init__(self, speech_repo: InMemorySpeechRepository) -> None:
        self._speech = speech_repo
        self.participants: dict[tuple[uuid.UUID, uuid.UUID, str], ParticipantRecord] = {}
        self.commits: int = 0

    async def list_participants(
        self, *, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ParticipantRecord]:
        items = [
            p
            for p in self.participants.values()
            if p.org_id == org_id and p.conversation_id == conversation_id
        ]
        items.sort(key=lambda p: p.speaker_label)
        return items

    async def upsert_participant_roles(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        updates: list[tuple[str, SpeakerRole, bool, uuid.UUID | None, uuid.UUID | None]],
        now: datetime,
    ) -> list[ParticipantRecord]:
        for label, role, is_confirmed, user_id, customer_id in updates:
            key = (org_id, conversation_id, label)
            existing = self.participants.get(key)
            self.participants[key] = ParticipantRecord(
                id=existing.id if existing else uuid.uuid4(),
                org_id=org_id,
                conversation_id=conversation_id,
                speaker_label=label,
                role=role,
                confidence=1.0 if is_confirmed else 0.85,
                is_user_confirmed=is_confirmed,
                mapped_user_id=user_id,
                mapped_customer_id=customer_id,
                created_at=existing.created_at if existing else now,
                updated_at=now,
            )
            segs = self._speech.segments.get(conversation_id, [])
            self._speech.segments[conversation_id] = [
                replace(s, speaker_role=role)
                if s.org_id == org_id and s.speaker_label == label
                else s
                for s in segs
            ]
        return await self.list_participants(org_id=org_id, conversation_id=conversation_id)

    async def commit(self) -> None:
        self.commits += 1


class _OfflineStubLLMAdapter:
    """Default offline LLM adapter double in tests; triggers deterministic fallback cleanly."""

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        raise LLMAdapterError("Ollama is offline in unit test harness.")

    async def health(self) -> Any:
        raise LLMAdapterError("Ollama is offline in unit test harness.")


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
    job_repo: InMemoryJobQueueRepository
    knowledge_repo: InMemoryKnowledgeRepository
    retrieval_repo: InMemoryRetrievalRepository
    setup_repo: InMemorySetupRepository
    consent_repo: InMemoryConsentRepository
    speech_repo: InMemorySpeechRepository
    analysis_repo: InMemoryConversationAnalysisRepository
    participant_repo: InMemoryParticipantRepository
    ai_usage_repo: InMemoryAiUsageRepository
    crm_repo: InMemoryCrmRepository
    analytics_repo: InMemoryAnalyticsRepository
    support_repo: InMemorySupportRepository
    workflow_repo: InMemoryWorkflowRepository
    storage: LocalFileStorageBackend

    def new_client(self, *, cookies: dict[str, str] | None = None) -> TestClient:
        """Create a separate HTTPS TestClient sharing app state and repos cleanly."""
        return TestClient(self.client.app, base_url="https://testserver", cookies=cookies)


def _noop_delay_recorder(bucket: list[float]) -> Callable[[float], Awaitable[None]]:
    async def _record(seconds: float) -> None:
        bucket.append(seconds)

    return _record


@pytest.fixture
def auth_harness(tmp_path: Path) -> AuthTestHarness:
    """Construct an HTTPS TestClient backed by in-memory repo & shared rate-limit doubles."""
    import secrets

    storage_dir = tmp_path / "kb_storage"
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        secret_key=secrets.token_hex(32),
        storage_url=f"file://{storage_dir.as_posix()}",
    )
    app = create_app(settings)
    repo = InMemoryAuthRepository()
    org_repo = InMemoryOrgRepository(repo)
    audit_repo = InMemoryAuditRepository(repo)
    mfa_repo = InMemoryMfaRepository(repo)
    template_repo = InMemoryTemplateRepository(repo)
    catalog_repo = InMemoryCatalogRepository(repo)
    job_repo = InMemoryJobQueueRepository(repo)
    knowledge_repo = InMemoryKnowledgeRepository(repo)
    retrieval_repo = InMemoryRetrievalRepository(repo)
    setup_repo = InMemorySetupRepository(repo)
    crm_repo = InMemoryCrmRepository()
    consent_repo = InMemoryConsentRepository(
        auth=repo, setup=setup_repo, knowledge=knowledge_repo, crm=crm_repo
    )
    speech_repo = InMemorySpeechRepository(repo)
    analysis_repo = InMemoryConversationAnalysisRepository(repo)
    participant_repo = InMemoryParticipantRepository(speech_repo)
    ai_usage_repo = InMemoryAiUsageRepository()
    support_repo = InMemorySupportRepository()
    workflow_repo = InMemoryWorkflowRepository()
    analytics_repo = InMemoryAnalyticsRepository(
        consent_repo=consent_repo,
        crm_repo=crm_repo,
        support_repo=support_repo,
        analysis_repo=analysis_repo,
        catalog_repo=catalog_repo,
    )
    offline_adapter: LLMAdapter = _OfflineStubLLMAdapter()  # type: ignore[assignment]
    default_model_router = ModelRouter(
        settings=settings,
        primary_adapter=offline_adapter,
        secondary_adapter=offline_adapter,
        config_repo=StaticModelConfigRepository(settings=settings),
        usage_repo=ai_usage_repo,
    )
    storage = LocalFileStorageBackend(storage_dir)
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
    app.dependency_overrides[get_job_repository] = lambda: job_repo
    app.dependency_overrides[get_knowledge_repository] = lambda: knowledge_repo
    app.dependency_overrides[get_retrieval_repository] = lambda: retrieval_repo
    app.dependency_overrides[get_setup_repository] = lambda: setup_repo
    app.dependency_overrides[get_consent_repository] = lambda: consent_repo
    app.dependency_overrides[get_speech_repository] = lambda: speech_repo
    app.dependency_overrides[get_conversation_analysis_repository] = lambda: analysis_repo
    app.dependency_overrides[get_participant_repository] = lambda: participant_repo
    app.dependency_overrides[get_model_router] = lambda: (
        getattr(app.state, "model_router", None) or default_model_router
    )
    app.dependency_overrides[get_crm_repository] = lambda: crm_repo
    app.dependency_overrides[get_support_repository] = lambda: support_repo
    app.dependency_overrides[get_workflow_repository] = lambda: workflow_repo
    app.dependency_overrides[get_analytics_repository] = lambda: analytics_repo
    app.dependency_overrides[get_file_storage_backend] = lambda: storage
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
        job_repo=job_repo,
        knowledge_repo=knowledge_repo,
        retrieval_repo=retrieval_repo,
        setup_repo=setup_repo,
        consent_repo=consent_repo,
        speech_repo=speech_repo,
        analysis_repo=analysis_repo,
        participant_repo=participant_repo,
        ai_usage_repo=ai_usage_repo,
        crm_repo=crm_repo,
        analytics_repo=analytics_repo,
        support_repo=support_repo,
        workflow_repo=workflow_repo,
        storage=storage,
        rate_limits=rate_limits,
        email_sink=email_sink,
        settings=settings,
        password_service=password_service,
        clock=clock,
        recorded_delays=recorded_delays,
    )
