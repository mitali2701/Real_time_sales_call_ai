"""Repository layer for global industry templates and tenant-isolated organization settings."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.business.templates.catalogue import CANONICAL_TEMPLATES, build_default_org_settings_payload
from app.core.models import IndustryTemplate, Organization, OrganizationSettings
from app.core.tenancy import TenantScopedRepository


@dataclass(frozen=True, slots=True)
class IndustryTemplateRecord:
    """Stored global template version record."""

    id: uuid.UUID
    slug: str
    version: str
    name: str
    description: str
    support_class: str
    schema_version: str
    is_active: bool
    definition: dict[str, Any]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OrgSettingsRecord:
    """Tenant-isolated organization settings and template snapshot record."""

    id: uuid.UUID
    org_id: uuid.UUID
    template_slug: str
    template_version: str
    template_snapshot: dict[str, Any]
    custom_overrides: dict[str, Any]
    business_profile: dict[str, Any]
    ai_settings: dict[str, Any]
    enabled_modules: list[str]
    setup_state: dict[str, Any]
    created_at: datetime
    updated_at: datetime


def _parse_semver(ver: str) -> tuple[int, int, int]:
    parts = ver.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return (0, 0, 0)
    return (int(parts[0]), int(parts[1]), int(parts[2]))


class TemplateRepository(Protocol):
    """Repository protocol for global templates and tenant-scoped organization settings."""

    async def list_active_templates(self) -> list[IndustryTemplateRecord]:
        """Return latest active global template version per slug."""

    async def get_template(
        self, slug: str, version: str | None = None
    ) -> IndustryTemplateRecord | None:
        """Fetch an active global template by slug and optional exact version."""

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
        """Publish or update a global template version without modifying existing org snapshots."""

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None:
        """Fetch tenant-scoped organization settings under RLS."""

    async def ensure_org_settings(
        self, *, org_id: uuid.UUID, default_industry: str, now: datetime
    ) -> OrgSettingsRecord:
        """Fetch or lazily create default organization settings under RLS."""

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
        """Persist applied template snapshot and preserved/updated overrides under RLS."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Persist append-only audit row."""

    async def commit(self) -> None:
        """Commit transaction."""


def _to_template_record(row: IndustryTemplate) -> IndustryTemplateRecord:
    return IndustryTemplateRecord(
        id=row.id,
        slug=row.slug,
        version=row.version,
        name=row.name,
        description=row.description,
        support_class=row.support_class,
        schema_version=row.schema_version,
        is_active=row.is_active,
        definition=dict(row.definition),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_settings_record(row: OrganizationSettings) -> OrgSettingsRecord:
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


async def seed_default_org_settings_row(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    industry: str,
    now: datetime,
) -> OrganizationSettings:
    """Create initial tenant-scoped organization_settings row with template snapshot."""
    defaults = build_default_org_settings_payload(industry)
    scoped = TenantScopedRepository[OrganizationSettings](session, org_id)
    row = OrganizationSettings(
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
    await scoped.add_scoped(row)
    return row


class SqlTemplateRepository:
    """PostgreSQL implementation of global template catalogue & RLS-scoped org settings."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._auth_audit = SqlAuthRepository(session)

    def _settings_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[OrganizationSettings]:
        return TenantScopedRepository[OrganizationSettings](self._session, org_id)

    async def _ensure_seeded_templates(self) -> None:
        existing_slugs = set(
            (await self._session.execute(select(IndustryTemplate.slug))).scalars().all()
        )
        missing = [tpl for tpl in CANONICAL_TEMPLATES if tpl.slug not in existing_slugs]
        if not missing:
            return
        for tpl in missing:
            self._session.add(
                IndustryTemplate(
                    slug=tpl.slug,
                    version=tpl.version,
                    name=tpl.name,
                    description=tpl.description,
                    support_class=tpl.support_class,
                    schema_version=tpl.schema_version,
                    is_active=True,
                    definition=tpl.model_dump(mode="json", by_alias=True),
                )
            )
        await self._session.flush()

    async def list_active_templates(self) -> list[IndustryTemplateRecord]:
        await self._ensure_seeded_templates()
        rows = (
            await self._session.execute(
                select(IndustryTemplate).where(IndustryTemplate.is_active.is_(True))
            )
        ).scalars().all()
        latest_by_slug: dict[str, IndustryTemplate] = {}
        for row in rows:
            current = latest_by_slug.get(row.slug)
            if current is None or _parse_semver(row.version) > _parse_semver(current.version):
                latest_by_slug[row.slug] = row
        order_index = {tpl.slug: idx for idx, tpl in enumerate(CANONICAL_TEMPLATES)}
        ordered = sorted(
            latest_by_slug.values(),
            key=lambda item: (order_index.get(item.slug, 999), item.slug),
        )
        return [_to_template_record(r) for r in ordered]

    async def get_template(
        self, slug: str, version: str | None = None
    ) -> IndustryTemplateRecord | None:
        await self._ensure_seeded_templates()
        cleaned = slug.strip().lower()
        stmt = select(IndustryTemplate).where(
            IndustryTemplate.slug == cleaned,
            IndustryTemplate.is_active.is_(True),
        )
        if version is not None:
            stmt = stmt.where(IndustryTemplate.version == version.strip())
        rows = (await self._session.execute(stmt)).scalars().all()
        if not rows:
            return None
        best = max(rows, key=lambda r: _parse_semver(r.version))
        return _to_template_record(best)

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
        existing = (
            await self._session.execute(
                select(IndustryTemplate).where(
                    IndustryTemplate.slug == slug,
                    IndustryTemplate.version == version,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            row = IndustryTemplate(
                slug=slug,
                version=version,
                name=name,
                description=description,
                support_class=support_class,
                schema_version=schema_version,
                is_active=True,
                definition=definition,
                created_at=now,
                updated_at=now,
            )
            self._session.add(row)
            await self._session.flush()
            return _to_template_record(row)

        existing.name = name
        existing.description = description
        existing.support_class = support_class
        existing.schema_version = schema_version
        existing.definition = definition
        existing.is_active = True
        existing.updated_at = now
        await self._session.flush()
        return _to_template_record(existing)

    async def get_org_settings(self, org_id: uuid.UUID) -> OrgSettingsRecord | None:
        scoped = self._settings_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            OrganizationSettings, select(OrganizationSettings)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_settings_record(row) if row is not None else None

    async def ensure_org_settings(
        self, *, org_id: uuid.UUID, default_industry: str, now: datetime
    ) -> OrgSettingsRecord:
        existing = await self.get_org_settings(org_id)
        if existing is not None:
            return existing
        row = await seed_default_org_settings_row(
            self._session, org_id=org_id, industry=default_industry, now=now
        )
        return _to_settings_record(row)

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
        scoped = self._settings_repo(org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(OrganizationSettings, select(OrganizationSettings))
            )
        ).scalar_one_or_none()
        if row is None:
            row = OrganizationSettings(
                org_id=org_id,
                template_slug=template_slug,
                template_version=template_version,
                template_snapshot=template_snapshot,
                custom_overrides=custom_overrides,
                business_profile={},
                ai_settings={"cloud_opt_in": False},
                enabled_modules=[],
                setup_state={"completed_steps": []},
                created_at=now,
                updated_at=now,
            )
            await scoped.add_scoped(row)
        else:
            row.template_slug = template_slug
            row.template_version = template_version
            row.template_snapshot = template_snapshot
            row.custom_overrides = custom_overrides
            row.updated_at = now
            await self._session.flush()

        await self._session.execute(
            update(Organization)
            .where(Organization.id == org_id)
            .values(industry=template_slug, updated_at=now)
        )
        await self._session.flush()
        return _to_settings_record(row)

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._auth_audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()
