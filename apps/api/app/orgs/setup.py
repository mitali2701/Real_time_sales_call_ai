"""Seven-step onboarding setup, branches, AI settings, and privacy retention API (CNV-017)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.auth.router import _resolved_ip
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import OrgSettingsRecord, TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.schema import assert_safe_template_content
from app.business.templates.service import TemplateService
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.db import set_tenant_context
from app.core.models import (
    Branch,
    Invitation,
    KnowledgeDocument,
    Organization,
    OrganizationMembership,
    OrganizationSettings,
    Product,
    RetentionPolicy,
)
from app.core.permissions import require_permission
from app.core.tenancy import TenantScopedRepository
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError

setup_router = APIRouter(prefix="/org", tags=["onboarding-setup"])

ONBOARDING_STEPS: tuple[str, ...] = (
    "organization",
    "business_profile",
    "products",
    "knowledge",
    "team",
    "ai_settings",
    "privacy",
)
OnboardingStepName = Literal[
    "organization",
    "business_profile",
    "products",
    "knowledge",
    "team",
    "ai_settings",
    "privacy",
]

CLOUD_OPT_IN_CONFIRMATION = "ENABLE CLOUD INFERENCE"
AiToneName = Literal["professional", "friendly", "concise", "consultative"]
WEEKDAY_KEYS: frozenset[str] = frozenset({"mon", "tue", "wed", "thu", "fri", "sat", "sun"})
DEFAULT_CONSENT_NOTICE = (
    "This call may be transcribed to assist our team during your conversation. "
    "No audio is retained unless explicitly enabled."
)


class DuplicateBranchError(Exception):
    """Raised when creating a branch whose name already exists inside the organization."""


@dataclass(frozen=True, slots=True)
class BranchRecord:
    """Domain projection of a tenant-scoped branch."""

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    city: str
    address: str
    phone: str
    operating_hours: dict[str, str]
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class RetentionPolicyRecord:
    """Domain projection of tenant data retention & consent settings."""

    id: uuid.UUID | None
    org_id: uuid.UUID
    transcript_days: int
    audit_days: int
    audio_retention_enabled: bool
    audio_days: int
    consent_notice: str
    updated_by: uuid.UUID | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SetupResourceCounts:
    """Server-counted readiness counts across onboarding steps 2-5."""

    branches: int
    products: int
    knowledge_documents: int
    members_and_invites: int


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BusinessProfileIn(_StrictModel):
    """Step 2 business profile configuration."""

    timezone: str = Field(min_length=2, max_length=64)
    default_language: str = Field(default="en", min_length=2, max_length=16)
    supported_languages: list[str] = Field(
        default_factory=lambda: ["en"], min_length=1, max_length=12
    )
    phone_format: str = Field(default="+1", min_length=1, max_length=32)
    description: str = Field(default="", max_length=1000)
    website_url: str = Field(default="", max_length=300)
    operating_hours: dict[str, str] = Field(default_factory=dict)

    @field_validator("timezone")
    @classmethod
    def _validate_tz(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise ValueError(f"Unknown IANA timezone '{cleaned}'.") from exc
        return cleaned

    @field_validator("website_url")
    @classmethod
    def _validate_website(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and not cleaned.startswith("https://"):
            raise ValueError("website_url must start with https:// when provided.")
        return cleaned

    @field_validator("operating_hours")
    @classmethod
    def _validate_hours(cls, value: dict[str, str]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for day, window in value.items():
            key = day.strip().lower()
            if key not in WEEKDAY_KEYS:
                raise ValueError(f"Operating hours day '{day}' must be one of mon..sun.")
            cleaned_win = window.strip()
            if len(cleaned_win) > 64:
                raise ValueError("Operating hours window exceeds 64 characters.")
            normalized[key] = cleaned_win
        return normalized


class AiSettingsUpdateIn(_StrictModel):
    """Step 6 AI assistant behavior and explicit cloud inference opt-in."""

    tone: AiToneName = "professional"
    response_language: str = Field(default="en", min_length=2, max_length=16)
    escalation_rules: list[str] = Field(default_factory=list, max_length=20)
    cloud_opt_in: bool = False
    cloud_opt_in_confirmation: str | None = Field(default=None, max_length=64)

    @field_validator("response_language")
    @classmethod
    def _clean_language(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("response_language must be at least 2 characters.")
        return cleaned


class RetentionPolicyUpdateIn(_StrictModel):
    """Step 7 privacy, retention bounds, audio recording switch, & consent copy."""

    transcript_days: int = Field(ge=7, le=3650)
    audit_days: int = Field(ge=30, le=3650)
    audio_retention_enabled: bool = False
    audio_days: int = Field(default=30, ge=1, le=365)
    consent_notice: str = Field(min_length=10, max_length=1000)

    @field_validator("consent_notice")
    @classmethod
    def _clean_notice(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("consent_notice must be at least 10 non-whitespace characters.")
        return cleaned


class BranchCreateIn(_StrictModel):
    """Create a physical or regional business branch within active organization."""

    name: str = Field(min_length=2, max_length=120)
    city: str = Field(default="", max_length=120)
    address: str = Field(default="", max_length=500)
    phone: str = Field(default="", max_length=32)
    operating_hours: dict[str, str] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _clean_branch_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Branch name must be at least 2 non-whitespace characters.")
        return cleaned


class BranchOut(_StrictModel):
    """Public branch projection."""

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    city: str
    address: str
    phone: str
    operating_hours: dict[str, str]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AiSettingsOut(_StrictModel):
    """Public organization AI behavior settings (cloud_opt_in defaults to False)."""

    tone: str
    response_language: str
    escalation_rules: list[str]
    cloud_opt_in: bool
    required_confirmation_phrase: str = CLOUD_OPT_IN_CONFIRMATION


class RetentionPolicyOut(_StrictModel):
    """Public organization data retention and consent configuration."""

    transcript_days: int
    audit_days: int
    audio_retention_enabled: bool
    audio_days: int
    consent_notice: str
    updated_at: datetime


class OrgSetupStepIn(_StrictModel):
    """Persisted step submission for POST/PUT /org/setup."""

    step: OnboardingStepName
    organization_name: str | None = Field(default=None, min_length=2, max_length=120)
    template_slug: str | None = Field(default=None, min_length=2, max_length=64)
    preserve_overrides: bool = True
    business_profile: BusinessProfileIn | None = None
    ai_settings: AiSettingsUpdateIn | None = None
    retention: RetentionPolicyUpdateIn | None = None

    @field_validator("organization_name")
    @classmethod
    def _clean_org_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("organization_name must be at least 2 non-whitespace characters.")
        return cleaned


class OrgSetupStateOut(_StrictModel):
    """Complete resumable onboarding status across all seven Section 7.2 steps."""

    org_id: uuid.UUID
    organization_name: str
    industry: str
    template_slug: str
    template_version: str
    completed_steps: list[str]
    next_step: str | None
    is_completed: bool
    business_profile: dict[str, Any]
    ai_settings: AiSettingsOut
    retention: RetentionPolicyOut
    branches_count: int
    products_count: int
    knowledge_documents_count: int
    members_and_invites_count: int
    updated_at: datetime


def _branch_to_rec(row: Branch) -> BranchRecord:
    return BranchRecord(
        id=row.id,
        org_id=row.org_id,
        name=row.name,
        city=row.city,
        address=row.address,
        phone=row.phone,
        operating_hours={str(k): str(v) for k, v in (row.operating_hours or {}).items()},
        is_active=bool(row.is_active),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _branch_to_out(rec: BranchRecord) -> BranchOut:
    return BranchOut(
        id=rec.id,
        org_id=rec.org_id,
        name=rec.name,
        city=rec.city,
        address=rec.address,
        phone=rec.phone,
        operating_hours=dict(rec.operating_hours),
        is_active=rec.is_active,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _retention_to_out(rec: RetentionPolicyRecord) -> RetentionPolicyOut:
    return RetentionPolicyOut(
        transcript_days=rec.transcript_days,
        audit_days=rec.audit_days,
        audio_retention_enabled=rec.audio_retention_enabled,
        audio_days=rec.audio_days,
        consent_notice=rec.consent_notice,
        updated_at=rec.updated_at,
    )


def _ai_to_out(ai_dict: dict[str, Any]) -> AiSettingsOut:
    raw_rules = ai_dict.get("escalation_rules", [])
    rules = [str(r) for r in raw_rules] if isinstance(raw_rules, list) else []
    return AiSettingsOut(
        tone=str(ai_dict.get("tone", "professional")),
        response_language=str(ai_dict.get("response_language", "en")),
        escalation_rules=rules,
        cloud_opt_in=bool(ai_dict.get("cloud_opt_in", False)),
    )


class SetupRepository(Protocol):
    """Protocol for CNV-017 setup, branches, AI, and privacy retention persistence."""

    async def get_org_name_industry(self, org_id: uuid.UUID) -> tuple[str, str] | None: ...

    async def update_org_name(self, org_id: uuid.UUID, name: str, now: datetime) -> None: ...

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None: ...

    async def update_business_profile(
        self, org_id: uuid.UUID, business_profile: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None: ...

    async def update_ai_settings(
        self, org_id: uuid.UUID, ai_settings: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None: ...

    async def update_setup_state(
        self, org_id: uuid.UUID, setup_state: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None: ...

    async def list_branches(self, org_id: uuid.UUID) -> list[BranchRecord]: ...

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
    ) -> BranchRecord: ...

    async def get_retention_policy(self, org_id: uuid.UUID) -> RetentionPolicyRecord | None: ...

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
    ) -> RetentionPolicyRecord: ...

    async def count_resources(self, org_id: uuid.UUID) -> SetupResourceCounts: ...

    async def record_audit_event(self, event: AuditEventInput) -> None: ...

    async def commit(self) -> None: ...


def _settings_to_rec(row: OrganizationSettings) -> OrgSettingsRecord:
    return OrgSettingsRecord(
        id=row.id,
        org_id=row.org_id,
        template_slug=row.template_slug,
        template_version=row.template_version,
        template_snapshot=dict(row.template_snapshot),
        custom_overrides=dict(row.custom_overrides),
        business_profile=dict(row.business_profile),
        ai_settings=dict(row.ai_settings),
        enabled_modules=list(row.enabled_modules),
        setup_state=dict(row.setup_state),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlSetupRepository:
    """PostgreSQL + FORCE RLS repository backing onboarding setup, branches, and retention."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = SqlAuthRepository(session)

    async def get_org_name_industry(self, org_id: uuid.UUID) -> tuple[str, str] | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(Organization.name, Organization.industry).where(Organization.id == org_id)
            )
        ).first()
        return (str(row[0]), str(row[1])) if row is not None else None

    async def update_org_name(self, org_id: uuid.UUID, name: str, now: datetime) -> None:
        await set_tenant_context(self._session, org_id)
        org = (
            await self._session.execute(select(Organization).where(Organization.id == org_id))
        ).scalar_one_or_none()
        if org is not None:
            org.name = name
            org.updated_at = now
            await self._session.flush()

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None:
        scoped = TenantScopedRepository[OrganizationSettings](self._session, org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(OrganizationSettings, select(OrganizationSettings))
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _settings_to_rec(row) if row is not None else None

    async def update_business_profile(
        self, org_id: uuid.UUID, business_profile: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        scoped = TenantScopedRepository[OrganizationSettings](self._session, org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(OrganizationSettings, select(OrganizationSettings))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.business_profile = dict(business_profile)
        row.updated_at = now
        await self._session.flush()
        return _settings_to_rec(row)

    async def update_ai_settings(
        self, org_id: uuid.UUID, ai_settings: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        scoped = TenantScopedRepository[OrganizationSettings](self._session, org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(OrganizationSettings, select(OrganizationSettings))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.ai_settings = dict(ai_settings)
        row.updated_at = now
        await self._session.flush()
        return _settings_to_rec(row)

    async def update_setup_state(
        self, org_id: uuid.UUID, setup_state: dict[str, Any], now: datetime
    ) -> OrgSettingsRecord | None:
        scoped = TenantScopedRepository[OrganizationSettings](self._session, org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(OrganizationSettings, select(OrganizationSettings))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.setup_state = dict(setup_state)
        row.updated_at = now
        await self._session.flush()
        return _settings_to_rec(row)

    async def list_branches(self, org_id: uuid.UUID) -> list[BranchRecord]:
        scoped = TenantScopedRepository[Branch](self._session, org_id)
        await scoped.ensure_rls_context()
        rows = (
            await self._session.execute(
                scoped.scope_query(Branch, select(Branch).order_by(Branch.created_at))
            )
        ).scalars().all()
        return [_branch_to_rec(r) for r in rows]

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
        scoped = TenantScopedRepository[Branch](self._session, org_id)
        row = Branch(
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
        try:
            async with self._session.begin_nested():
                await scoped.add_scoped(row)
        except IntegrityError as exc:
            raise DuplicateBranchError("A branch with this name already exists.") from exc
        return _branch_to_rec(row)

    async def get_retention_policy(self, org_id: uuid.UUID) -> RetentionPolicyRecord | None:
        scoped = TenantScopedRepository[RetentionPolicy](self._session, org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(RetentionPolicy, select(RetentionPolicy))
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return RetentionPolicyRecord(
            id=row.id,
            org_id=row.org_id,
            transcript_days=row.transcript_days,
            audit_days=row.audit_days,
            audio_retention_enabled=row.audio_retention_enabled,
            audio_days=row.audio_days,
            consent_notice=row.consent_notice,
            updated_by=row.updated_by,
            updated_at=row.updated_at,
        )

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
        scoped = TenantScopedRepository[RetentionPolicy](self._session, org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(RetentionPolicy, select(RetentionPolicy))
            )
        ).scalar_one_or_none()
        if row is None:
            row = RetentionPolicy(
                org_id=org_id,
                transcript_days=transcript_days,
                audit_days=audit_days,
                audio_retention_enabled=audio_retention_enabled,
                audio_days=audio_days,
                consent_notice=consent_notice,
                updated_by=updated_by,
                created_at=now,
                updated_at=now,
            )
            try:
                async with self._session.begin_nested():
                    await scoped.add_scoped(row)
            except IntegrityError:
                row = (
                    await self._session.execute(
                        scoped.scope_query(RetentionPolicy, select(RetentionPolicy))
                    )
                ).scalar_one()
                row.transcript_days = transcript_days
                row.audit_days = audit_days
                row.audio_retention_enabled = audio_retention_enabled
                row.audio_days = audio_days
                row.consent_notice = consent_notice
                row.updated_by = updated_by
                row.updated_at = now
                await self._session.flush()
        else:
            row.transcript_days = transcript_days
            row.audit_days = audit_days
            row.audio_retention_enabled = audio_retention_enabled
            row.audio_days = audio_days
            row.consent_notice = consent_notice
            row.updated_by = updated_by
            row.updated_at = now
            await self._session.flush()
        return RetentionPolicyRecord(
            id=row.id,
            org_id=row.org_id,
            transcript_days=row.transcript_days,
            audit_days=row.audit_days,
            audio_retention_enabled=row.audio_retention_enabled,
            audio_days=row.audio_days,
            consent_notice=row.consent_notice,
            updated_by=row.updated_by,
            updated_at=row.updated_at,
        )

    async def count_resources(self, org_id: uuid.UUID) -> SetupResourceCounts:
        branches_repo = TenantScopedRepository[Branch](self._session, org_id)
        await branches_repo.ensure_rls_context()

        branches = int(
            (
                await self._session.execute(
                    select(func.count()).select_from(Branch).where(Branch.org_id == org_id)
                )
            ).scalar_one()
        )
        products = int(
            (
                await self._session.execute(
                    select(func.count()).select_from(Product).where(Product.org_id == org_id)
                )
            ).scalar_one()
        )
        kb_docs = int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(KnowledgeDocument)
                    .where(KnowledgeDocument.org_id == org_id)
                )
            ).scalar_one()
        )
        members = int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(OrganizationMembership)
                    .where(
                        OrganizationMembership.org_id == org_id,
                        OrganizationMembership.status == "active",
                    )
                )
            ).scalar_one()
        )
        pending_invites = int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(Invitation)
                    .where(Invitation.org_id == org_id, Invitation.status == "pending")
                )
            ).scalar_one()
        )
        return SetupResourceCounts(
            branches=branches,
            products=products,
            knowledge_documents=kb_docs,
            members_and_invites=members + pending_invites,
        )

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()


def _parse_completed_steps(setup_state: dict[str, Any]) -> set[str]:
    raw_completed = setup_state.get("completed_steps", [])
    return {str(s) for s in raw_completed} if isinstance(raw_completed, list) else set()


class SetupService:
    """Validated onboarding progress, branch creation, AI opt-in, & retention service."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings
        self._audit = AuditService(settings=settings)

    def _build_state_out(
        self,
        *,
        org_id: uuid.UUID,
        org_name: str,
        industry: str,
        org_settings: OrgSettingsRecord,
        retention: RetentionPolicyRecord,
        counts: SetupResourceCounts,
    ) -> OrgSetupStateOut:
        completed_set = _parse_completed_steps(org_settings.setup_state)
        ordered_completed = [s for s in ONBOARDING_STEPS if s in completed_set]
        next_step = next((s for s in ONBOARDING_STEPS if s not in completed_set), None)
        return OrgSetupStateOut(
            org_id=org_id,
            organization_name=org_name,
            industry=industry,
            template_slug=org_settings.template_slug,
            template_version=org_settings.template_version,
            completed_steps=ordered_completed,
            next_step=next_step,
            is_completed=next_step is None,
            business_profile=dict(org_settings.business_profile),
            ai_settings=_ai_to_out(org_settings.ai_settings),
            retention=_retention_to_out(retention),
            branches_count=counts.branches,
            products_count=counts.products,
            knowledge_documents_count=counts.knowledge_documents,
            members_and_invites_count=counts.members_and_invites,
            updated_at=org_settings.updated_at,
        )

    async def get_setup_state(
        self, *, repo: SetupRepository, auth: AuthenticatedSession
    ) -> OrgSetupStateOut:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        org_info = await repo.get_org_name_industry(org_id)
        org_settings = await repo.get_org_settings(org_id)
        if org_info is None or org_settings is None:
            raise ProblemError(
                status=404,
                title="Organization not found",
                detail="Organization setup state was not found.",
                problem_type="not-found",
            )
        retention = await repo.get_retention_policy(org_id) or RetentionPolicyRecord(
            id=None,
            org_id=org_id,
            transcript_days=365,
            audit_days=730,
            audio_retention_enabled=False,
            audio_days=30,
            consent_notice=DEFAULT_CONSENT_NOTICE,
            updated_by=None,
            updated_at=org_settings.updated_at,
        )
        counts = await repo.count_resources(org_id)
        return self._build_state_out(
            org_id=org_id,
            org_name=org_info[0],
            industry=org_info[1],
            org_settings=org_settings,
            retention=retention,
            counts=counts,
        )

    async def _mark_step_complete(
        self,
        *,
        repo: SetupRepository,
        org_id: uuid.UUID,
        step: str,
        now: datetime,
    ) -> OrgSettingsRecord:
        settings_rec = await repo.get_org_settings(org_id)
        if settings_rec is None:
            raise ProblemError(
                status=404,
                title="Organization settings not found",
                detail="Organization settings record not found.",
                problem_type="not-found",
            )
        completed_set = _parse_completed_steps(settings_rec.setup_state)
        completed_set.add(step)
        ordered = [s for s in ONBOARDING_STEPS if s in completed_set]
        next_step = next((s for s in ONBOARDING_STEPS if s not in completed_set), None)
        new_state = {
            "completed_steps": ordered,
            "current_step": next_step or "completed",
            "last_completed_step": step,
            "updated_at": now.isoformat(),
        }
        updated = await repo.update_setup_state(org_id, new_state, now)
        if updated is None:
            raise ProblemError(
                status=404,
                title="Organization settings not found",
                detail="Organization settings record not found.",
                problem_type="not-found",
            )
        return updated

    def _validate_ai_update(
        self, *, payload: AiSettingsUpdateIn, current_ai: dict[str, Any]
    ) -> dict[str, Any]:
        # Cloud model opt-in is strictly OFF unless explicitly confirmed with typed phrase.
        if payload.cloud_opt_in:
            if (payload.cloud_opt_in_confirmation or "").strip() != CLOUD_OPT_IN_CONFIRMATION:
                raise ProblemError(
                    status=422,
                    title="Typed confirmation required",
                    detail=(
                        "Enabling cloud inference requires exact confirmation phrase "
                        f"'{CLOUD_OPT_IN_CONFIRMATION}'."
                    ),
                    problem_type="validation",
                )
        cleaned_rules = [r.strip() for r in payload.escalation_rules if r.strip()]
        return {
            **current_ai,
            "tone": payload.tone,
            "response_language": payload.response_language.strip() or "en",
            "escalation_rules": cleaned_rules,
            "cloud_opt_in": bool(payload.cloud_opt_in),
        }

    async def save_setup_step(
        self,
        *,
        request: Request,
        repo: SetupRepository,
        template_repo: TemplateRepository,
        auth: AuthenticatedSession,
        payload: OrgSetupStepIn,
        request_id: str,
        client_ip: str | None,
    ) -> OrgSetupStateOut:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        now = datetime.now(UTC)

        del request
        if payload.step == "organization":
            if payload.organization_name is not None:
                assert_safe_template_content(
                    {"organization_name": payload.organization_name}, path="setup.organization"
                )
                await repo.update_org_name(org_id, payload.organization_name.strip(), now)
            if payload.template_slug is not None:
                await TemplateService(settings=self._settings).apply_template(
                    repo=template_repo,
                    auth=auth,
                    slug=payload.template_slug.strip(),
                    version=None,
                    preserve_overrides=payload.preserve_overrides,
                    custom_overrides=None,
                    request_id=request_id,
                    client_ip=client_ip,
                )
        elif payload.step == "business_profile":
            if payload.business_profile is None:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="business_profile payload is required for step 'business_profile'.",
                    problem_type="validation",
                )
            dumped_bp = payload.business_profile.model_dump(mode="json")
            assert_safe_template_content(dumped_bp, path="setup.business_profile")
            await repo.update_business_profile(org_id, dumped_bp, now)
        elif payload.step in {"products", "knowledge", "team"}:
            pass
        elif payload.step == "ai_settings":
            if payload.ai_settings is None:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="ai_settings payload is required for step 'ai_settings'.",
                    problem_type="validation",
                )
            assert_safe_template_content(
                payload.ai_settings.model_dump(mode="json"), path="setup.ai_settings"
            )
            existing = await repo.get_org_settings(org_id)
            cur_ai = dict(existing.ai_settings) if existing else {"cloud_opt_in": False}
            new_ai = self._validate_ai_update(payload=payload.ai_settings, current_ai=cur_ai)
            await repo.update_ai_settings(org_id, new_ai, now)
        elif payload.step == "privacy":
            if payload.retention is None:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="retention payload is required for step 'privacy'.",
                    problem_type="validation",
                )
            assert_safe_template_content(
                {"consent_notice": payload.retention.consent_notice}, path="setup.privacy"
            )
            await repo.upsert_retention_policy(
                org_id=org_id,
                transcript_days=payload.retention.transcript_days,
                audit_days=payload.retention.audit_days,
                audio_retention_enabled=payload.retention.audio_retention_enabled,
                audio_days=payload.retention.audio_days,
                consent_notice=payload.retention.consent_notice.strip(),
                updated_by=auth.user.id,
                now=now,
            )

        await self._mark_step_complete(repo=repo, org_id=org_id, step=payload.step, now=now)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="org.setup.step_completed",
                target_type="organization",
                target_id=str(org_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"step": payload.step},
            ),
        )
        await repo.commit()
        return await self.get_setup_state(repo=repo, auth=auth)

    async def update_ai_settings(
        self,
        *,
        repo: SetupRepository,
        auth: AuthenticatedSession,
        payload: AiSettingsUpdateIn,
        request_id: str,
        client_ip: str | None,
    ) -> AiSettingsOut:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        now = datetime.now(UTC)
        assert_safe_template_content(payload.model_dump(mode="json"), path="ai_settings")
        existing = await repo.get_org_settings(org_id)
        cur_ai = dict(existing.ai_settings) if existing else {"cloud_opt_in": False}
        new_ai = self._validate_ai_update(payload=payload, current_ai=cur_ai)
        await repo.update_ai_settings(org_id, new_ai, now)
        await self._mark_step_complete(repo=repo, org_id=org_id, step="ai_settings", now=now)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="org.ai_settings.updated",
                target_type="organization_settings",
                target_id=str(org_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={
                    "cloud_opt_in": new_ai["cloud_opt_in"],
                    "tone": new_ai["tone"],
                    "response_language": new_ai["response_language"],
                },
            ),
        )
        await repo.commit()
        return _ai_to_out(new_ai)

    async def update_retention(
        self,
        *,
        repo: SetupRepository,
        auth: AuthenticatedSession,
        payload: RetentionPolicyUpdateIn,
        request_id: str,
        client_ip: str | None,
    ) -> RetentionPolicyOut:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        now = datetime.now(UTC)
        assert_safe_template_content(
            {"consent_notice": payload.consent_notice}, path="retention"
        )
        saved = await repo.upsert_retention_policy(
            org_id=org_id,
            transcript_days=payload.transcript_days,
            audit_days=payload.audit_days,
            audio_retention_enabled=payload.audio_retention_enabled,
            audio_days=payload.audio_days,
            consent_notice=payload.consent_notice.strip(),
            updated_by=auth.user.id,
            now=now,
        )
        await self._mark_step_complete(repo=repo, org_id=org_id, step="privacy", now=now)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="org.retention_policy.updated",
                target_type="retention_policy",
                target_id=str(org_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={
                    "transcript_days": saved.transcript_days,
                    "audit_days": saved.audit_days,
                    "audio_retention_enabled": saved.audio_retention_enabled,
                    "audio_days": saved.audio_days,
                },
            ),
        )
        await repo.commit()
        return _retention_to_out(saved)


def get_setup_repository(
    session: AsyncSession = Depends(get_db_session),
) -> SetupRepository:
    """Provide PostgreSQL RLS-enforced SetupRepository."""
    return SqlSetupRepository(session)


@setup_router.get(
    "/setup",
    response_model=OrgSetupStateOut,
    responses={401: {"description": "Authentication required"}},
)
async def get_org_setup(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    repo: SetupRepository = Depends(get_setup_repository),
    settings: Settings = Depends(get_app_settings),
) -> OrgSetupStateOut:
    """Return resumable 7-step onboarding state and counts for active organization."""
    return await SetupService(settings=settings).get_setup_state(repo=repo, auth=auth)


@setup_router.put(
    "/setup",
    response_model=OrgSetupStateOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        422: {"description": "Validation failed"},
    },
)
async def put_org_setup(
    payload: OrgSetupStepIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    repo: SetupRepository = Depends(get_setup_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    settings: Settings = Depends(get_app_settings),
) -> OrgSetupStateOut:
    """Validate and persist a single onboarding step idempotently under active org."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await SetupService(settings=settings).save_setup_step(
        request=request,
        repo=repo,
        template_repo=template_repo,
        auth=auth,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@setup_router.get(
    "/branches",
    response_model=list[BranchOut],
    responses={401: {"description": "Authentication required"}},
)
async def list_org_branches(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    repo: SetupRepository = Depends(get_setup_repository),
) -> list[BranchOut]:
    """List branches configured in the active organization."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    rows = await repo.list_branches(auth.active_org_id)
    return [_branch_to_out(r) for r in rows]


@setup_router.post(
    "/branches",
    response_model=BranchOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        409: {"description": "Duplicate branch name in organization"},
    },
)
async def create_org_branch(
    payload: BranchCreateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    repo: SetupRepository = Depends(get_setup_repository),
    settings: Settings = Depends(get_app_settings),
) -> BranchOut:
    """Create a branch scoped strictly to the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    now = datetime.now(UTC)
    try:
        assert_safe_template_content(
            {
                "name": payload.name,
                "city": payload.city,
                "address": payload.address,
                "phone": payload.phone,
            },
            path="branch",
        )
        rec = await repo.create_branch(
            org_id=auth.active_org_id,
            name=payload.name.strip(),
            city=payload.city.strip(),
            address=payload.address.strip(),
            phone=payload.phone.strip(),
            operating_hours=payload.operating_hours,
            is_active=payload.is_active,
            now=now,
        )
    except DuplicateBranchError as exc:
        raise ProblemError(
            status=409,
            title="Duplicate branch",
            detail="A branch with this name already exists in this organization.",
            problem_type="conflict",
        ) from exc
    await AuditService(settings=settings).record(
        RepositoryAuditAdapter(repo),
        AuditEventInput(
            org_id=auth.active_org_id,
            actor_user_id=auth.user.id,
            action="org.branch.created",
            target_type="branch",
            target_id=str(rec.id),
            result="success",
            request_id=get_request_id(request),
            ip_hash=hash_metadata(_resolved_ip(request, settings), settings.validated_secret_key),
            diff_summary={"name": rec.name, "city": rec.city},
        ),
    )
    await repo.commit()
    return _branch_to_out(rec)


@setup_router.get(
    "/ai-settings",
    response_model=AiSettingsOut,
    responses={401: {"description": "Authentication required"}},
)
async def get_ai_settings(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    repo: SetupRepository = Depends(get_setup_repository),
) -> AiSettingsOut:
    """Read AI configuration including explicit cloud_opt_in boolean."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    rec = await repo.get_org_settings(auth.active_org_id)
    return _ai_to_out(rec.ai_settings if rec else {"cloud_opt_in": False})


@setup_router.put(
    "/ai-settings",
    response_model=AiSettingsOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        422: {"description": "Validation or missing typed cloud confirmation"},
    },
)
async def put_ai_settings(
    payload: AiSettingsUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    repo: SetupRepository = Depends(get_setup_repository),
    settings: Settings = Depends(get_app_settings),
) -> AiSettingsOut:
    """Update AI settings requiring explicit typed confirmation for cloud opt-in."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await SetupService(settings=settings).update_ai_settings(
        repo=repo,
        auth=auth,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@setup_router.get(
    "/retention",
    response_model=RetentionPolicyOut,
    responses={401: {"description": "Authentication required"}},
)
async def get_retention_policy(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    repo: SetupRepository = Depends(get_setup_repository),
    settings: Settings = Depends(get_app_settings),
) -> RetentionPolicyOut:
    """Read data retention and call consent policy for active organization."""
    state = await SetupService(settings=settings).get_setup_state(repo=repo, auth=auth)
    return state.retention


@setup_router.put(
    "/retention",
    response_model=RetentionPolicyOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden (requires org:write) or CSRF failed"},
        422: {"description": "Validation failed"},
    },
)
async def put_retention_policy(
    payload: RetentionPolicyUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    repo: SetupRepository = Depends(get_setup_repository),
    settings: Settings = Depends(get_app_settings),
) -> RetentionPolicyOut:
    """Update organization privacy retention bounds and call consent notice."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await SetupService(settings=settings).update_retention(
        repo=repo,
        auth=auth,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
