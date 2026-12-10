"""FastAPI routers for industry template catalogue and active org template snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip, get_current_session
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import SqlTemplateRepository, TemplateRepository
from app.business.templates.schema import get_template_json_schema
from app.business.templates.service import TemplateService
from app.config import Settings
from app.core.permissions import require_permission
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError

templates_router = APIRouter(prefix="/industry-templates", tags=["templates"])
org_template_router = APIRouter(prefix="/org/template", tags=["templates"])


class _StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IndustryTemplateSummaryOut(_StrictSchema):
    """Summary projection for an active global industry template."""

    id: UUID
    slug: str
    version: str
    name: str
    description: str
    support_class: str
    schema_version: str
    intent_count: int
    product_field_count: int
    compliance_notice: str | None = None


class IndustryTemplateDetailOut(_StrictSchema):
    """Full validated template definition including `product_schema` and sections."""

    id: UUID
    slug: str
    version: str
    name: str
    description: str
    support_class: str
    schema_version: str
    definition: dict[str, Any]
    json_schema: dict[str, Any] | None = None


class OrgTemplateApplyIn(_StrictSchema):
    """Apply or upgrade an industry template snapshot for the active organization."""

    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    version: str | None = Field(default=None, pattern=r"^\d+\.\d+\.\d+$")
    preserve_overrides: bool = True
    custom_overrides: dict[str, Any] | None = None


class OrgTemplateStateOut(_StrictSchema):
    """Organization template snapshot, effective resolved configuration, and upgrade state."""

    org_id: UUID
    template_slug: str
    template_version: str
    latest_available_version: str
    upgrade_available: bool
    template_snapshot: dict[str, Any]
    effective_template: dict[str, Any]
    effective_product_schema: dict[str, Any]
    custom_overrides: dict[str, Any]
    updated_at: datetime


def get_template_repository(
    session: AsyncSession = Depends(get_db_session),
) -> TemplateRepository:
    """Provide SQL-backed TemplateRepository scoped to the active DB session."""
    return SqlTemplateRepository(session)


def get_template_service(
    settings: Settings = Depends(get_app_settings),
) -> TemplateService:
    """Construct TemplateService configured with runtime settings."""
    return TemplateService(settings=settings)


@templates_router.get(
    "",
    response_model=list[IndustryTemplateSummaryOut],
    responses={401: {"description": "Authentication required"}},
)
async def list_industry_templates(
    _auth: AuthenticatedSession = Depends(get_current_session),
    repo: TemplateRepository = Depends(get_template_repository),
    service: TemplateService = Depends(get_template_service),
) -> list[IndustryTemplateSummaryOut]:
    """List all active global industry templates with capability summary counts."""
    records = await service.list_templates(repo=repo)
    return [
        IndustryTemplateSummaryOut(
            id=item.id,
            slug=item.slug,
            version=item.version,
            name=item.name,
            description=item.description,
            support_class=item.support_class,
            schema_version=item.schema_version,
            intent_count=len(item.definition.get("intents", [])),
            product_field_count=len(
                item.definition.get("product_schema", {}).get("properties", {})
            ),
            compliance_notice=item.definition.get("compliance_notice"),
        )
        for item in records
    ]


@templates_router.get(
    "/{slug}",
    response_model=IndustryTemplateDetailOut,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Template not found"},
    },
)
async def get_industry_template(
    slug: str,
    version: str | None = None,
    _auth: AuthenticatedSession = Depends(get_current_session),
    repo: TemplateRepository = Depends(get_template_repository),
    service: TemplateService = Depends(get_template_service),
) -> IndustryTemplateDetailOut:
    """Fetch complete validated industry template specification by slug and optional version."""
    item = await service.get_template_detail(repo=repo, slug=slug, version=version)
    return IndustryTemplateDetailOut(
        id=item.id,
        slug=item.slug,
        version=item.version,
        name=item.name,
        description=item.description,
        support_class=item.support_class,
        schema_version=item.schema_version,
        definition=item.definition,
        json_schema=get_template_json_schema(),
    )


@org_template_router.get(
    "",
    response_model=OrgTemplateStateOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden"},
    },
)
async def get_active_org_template(
    auth: AuthenticatedSession = Depends(require_permission("org:read")),
    repo: TemplateRepository = Depends(get_template_repository),
    service: TemplateService = Depends(get_template_service),
) -> OrgTemplateStateOut:
    """Return active organization template snapshot, effective schema, and upgrade availability."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            problem_type="auth/org-required",
            title="Active organization required",
            detail="An active organization context is required.",
        )
    settings_rec, effective, product_schema, latest_ver, upgrade_avail = (
        await service.get_org_template_state(repo=repo, org_id=auth.active_org_id)
    )
    return OrgTemplateStateOut(
        org_id=settings_rec.org_id,
        template_slug=settings_rec.template_slug,
        template_version=settings_rec.template_version,
        latest_available_version=latest_ver,
        upgrade_available=upgrade_avail,
        template_snapshot=settings_rec.template_snapshot,
        effective_template=effective,
        effective_product_schema=product_schema,
        custom_overrides=settings_rec.custom_overrides,
        updated_at=settings_rec.updated_at,
    )


@org_template_router.post(
    "/apply",
    response_model=OrgTemplateStateOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Template not found"},
        422: {"description": "Validation failed"},
    },
)
async def apply_org_template(
    payload: OrgTemplateApplyIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("org:write")),
    repo: TemplateRepository = Depends(get_template_repository),
    service: TemplateService = Depends(get_template_service),
    settings: Settings = Depends(get_app_settings),
) -> OrgTemplateStateOut:
    """Apply or upgrade an industry template snapshot cleanly for the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    updated, effective, product_schema, latest_ver, upgrade_avail = (
        await service.apply_template(
            repo=repo,
            auth=auth,
            slug=payload.slug,
            version=payload.version,
            preserve_overrides=payload.preserve_overrides,
            custom_overrides=payload.custom_overrides,
            request_id=get_request_id(request),
            client_ip=_resolved_ip(request, settings),
        )
    )
    return OrgTemplateStateOut(
        org_id=updated.org_id,
        template_slug=updated.template_slug,
        template_version=updated.template_version,
        latest_available_version=latest_ver,
        upgrade_available=upgrade_avail,
        template_snapshot=updated.template_snapshot,
        effective_template=effective,
        effective_product_schema=product_schema,
        custom_overrides=updated.custom_overrides,
        updated_at=updated.updated_at,
    )
