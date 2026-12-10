"""Service layer for industry template validation, snapshotting, and upgrades (CNV-016)."""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.auth.repository import AuditEventInput
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import (
    IndustryTemplateRecord,
    OrgSettingsRecord,
    TemplateRepository,
    _parse_semver,
)
from app.business.templates.schema import (
    ProductAttributeSchema,
    ProductPropertySpec,
    TemplateValidationError,
    assert_safe_template_content,
    validate_template_document,
)
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.errors import ProblemError


class _CustomOverridesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    additional_product_properties: dict[str, ProductPropertySpec] | None = None
    additional_required_attributes: list[str] | None = Field(default=None, max_length=32)
    prompt_tone: str | None = Field(default=None, min_length=3, max_length=200)
    terminology: list[str] | None = Field(default=None, max_length=50)


def resolve_effective_snapshot(
    template_snapshot: dict[str, Any],
    custom_overrides: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Merge custom_overrides onto snapshot and return effective template & product schema."""
    effective = copy.deepcopy(template_snapshot)
    product_schema = copy.deepcopy(effective.get("product_schema", {}))

    extra_props = custom_overrides.get("additional_product_properties")
    if extra_props is not None:
        if not isinstance(extra_props, dict):
            raise TemplateValidationError(
                "custom_overrides.additional_product_properties must be an object."
            )
        props_target = product_schema.setdefault("properties", {})
        for attr_key, attr_spec in extra_props.items():
            if not isinstance(attr_spec, dict):
                raise TemplateValidationError(
                    f"custom_overrides product property '{attr_key}' must be an object."
                )
            props_target[attr_key] = attr_spec

    extra_required = custom_overrides.get("additional_required_attributes")
    if extra_required is not None:
        if not isinstance(extra_required, list):
            raise TemplateValidationError(
                "custom_overrides.additional_required_attributes must be a list."
            )
        existing_req = list(product_schema.get("required", []))
        props_dict = product_schema.get("properties", {})
        for req_key in extra_required:
            if not isinstance(req_key, str) or req_key not in props_dict:
                raise TemplateValidationError(
                    f"additional_required_attributes references unknown property '{req_key}'."
                )
            if req_key not in existing_req:
                existing_req.append(req_key)
        product_schema["required"] = existing_req

    try:
        ProductAttributeSchema.model_validate(product_schema)
    except ValidationError as exc:
        raise TemplateValidationError(str(exc)) from exc

    effective["product_schema"] = product_schema

    prompt_tone = custom_overrides.get("prompt_tone")
    if prompt_tone is not None:
        if not isinstance(prompt_tone, str) or not prompt_tone.strip():
            raise TemplateValidationError("custom_overrides.prompt_tone must be non-empty.")
        effective.setdefault("prompt_fragments", {})["tone"] = prompt_tone.strip()

    extra_terms = custom_overrides.get("terminology")
    if extra_terms is not None:
        if not isinstance(extra_terms, list) or not all(
            isinstance(t, str) and t.strip() for t in extra_terms
        ):
            raise TemplateValidationError(
                "custom_overrides.terminology must contain non-empty strings."
            )
        base_terms = list(effective.get("prompt_fragments", {}).get("terminology", []))
        for term in extra_terms:
            cleaned = term.strip()
            if cleaned not in base_terms:
                base_terms.append(cleaned)
        effective.setdefault("prompt_fragments", {})["terminology"] = base_terms

    return effective, product_schema


def _validate_custom_overrides(custom_overrides: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(custom_overrides, dict):
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail="custom_overrides must be a JSON object.",
            problem_type="validation",
        )
    assert_safe_template_content(custom_overrides, path="custom_overrides")
    try:
        parsed = _CustomOverridesPayload.model_validate(custom_overrides)
    except ValidationError as exc:
        raise TemplateValidationError(str(exc)) from exc
    return parsed.model_dump(mode="json", by_alias=True, exclude_none=True)


def _merge_custom_overrides(
    existing_overrides: dict[str, Any],
    incoming_overrides: dict[str, Any],
) -> dict[str, Any]:
    merged = copy.deepcopy(existing_overrides)
    for key, val in incoming_overrides.items():
        if key == "additional_product_properties" and isinstance(merged.get(key), dict):
            combined = dict(merged[key])
            combined.update(val)
            merged[key] = combined
        elif key in {"additional_required_attributes", "terminology"} and isinstance(
            merged.get(key), list
        ):
            combined_list = list(merged[key])
            for item in val:
                if item not in combined_list:
                    combined_list.append(item)
            merged[key] = combined_list
        else:
            merged[key] = val
    return merged


class TemplateService:
    """Coordinated template listing, schema validation, snapshot application, and upgrades."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings
        self._audit = AuditService(settings=settings)

    async def list_templates(self, *, repo: TemplateRepository) -> list[IndustryTemplateRecord]:
        return await repo.list_active_templates()

    async def get_template_detail(
        self, *, repo: TemplateRepository, slug: str, version: str | None = None
    ) -> IndustryTemplateRecord:
        tpl = await repo.get_template(slug, version=version)
        if tpl is None:
            raise ProblemError(
                status=404,
                title="Not found",
                detail="Industry template not found.",
                problem_type="not-found",
            )
        validate_template_document(tpl.definition)
        return tpl

    async def get_org_template_state(
        self,
        *,
        repo: TemplateRepository,
        org_id: uuid.UUID,
        default_industry: str = "general",
    ) -> tuple[OrgSettingsRecord, dict[str, Any], dict[str, Any], str, bool]:
        now = datetime.now(UTC)
        settings_rec = await repo.ensure_org_settings(
            org_id=org_id,
            default_industry=default_industry,
            now=now,
        )
        snapshot = dict(settings_rec.template_snapshot)
        if not snapshot:
            fallback_tpl = await self.get_template_detail(
                repo=repo, slug=settings_rec.template_slug or "general"
            )
            snapshot = dict(fallback_tpl.definition)
        effective, effective_product_schema = resolve_effective_snapshot(
            snapshot, settings_rec.custom_overrides
        )
        latest = await repo.get_template(settings_rec.template_slug)
        latest_version = latest.version if latest is not None else settings_rec.template_version
        upgrade_available = (
            latest is not None
            and _parse_semver(latest.version) > _parse_semver(settings_rec.template_version)
        )
        return (
            settings_rec,
            effective,
            effective_product_schema,
            latest_version,
            upgrade_available,
        )

    async def apply_template(
        self,
        *,
        repo: TemplateRepository,
        auth: AuthenticatedSession,
        slug: str,
        version: str | None,
        preserve_overrides: bool,
        custom_overrides: dict[str, Any] | None,
        request_id: str,
        client_ip: str | None,
    ) -> tuple[OrgSettingsRecord, dict[str, Any], dict[str, Any], str, bool]:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Tenant context invalid",
                detail="Active organization is required.",
                problem_type="tenant-context-invalid",
            )

        tpl = await self.get_template_detail(repo=repo, slug=slug, version=version)
        existing = await repo.get_org_settings(auth.active_org_id)
        is_upgrade = (
            existing is not None
            and existing.template_slug == tpl.slug
            and existing.template_version != tpl.version
        )

        merged_overrides: dict[str, Any] = (
            copy.deepcopy(existing.custom_overrides)
            if preserve_overrides and existing is not None
            else {}
        )
        if custom_overrides is not None:
            validated_incoming = _validate_custom_overrides(custom_overrides)
            merged_overrides = _merge_custom_overrides(merged_overrides, validated_incoming)

        snapshot = copy.deepcopy(tpl.definition)
        effective, effective_product_schema = resolve_effective_snapshot(
            snapshot, merged_overrides
        )

        now = datetime.now(UTC)
        updated = await repo.update_org_template_snapshot(
            org_id=auth.active_org_id,
            template_slug=tpl.slug,
            template_version=tpl.version,
            template_snapshot=snapshot,
            custom_overrides=merged_overrides,
            now=now,
        )

        action = "org.template.upgraded" if is_upgrade else "org.template.applied"
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action=action,
                target_type="organization_settings",
                target_id=str(updated.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={
                    "template_slug": tpl.slug,
                    "template_version": tpl.version,
                    "previous_slug": existing.template_slug if existing else None,
                    "previous_version": existing.template_version if existing else None,
                    "preserve_overrides": preserve_overrides,
                },
            ),
        )
        await repo.commit()

        latest = await repo.get_template(tpl.slug)
        latest_version = latest.version if latest is not None else updated.template_version
        upgrade_available = (
            latest is not None
            and _parse_semver(latest.version) > _parse_semver(updated.template_version)
        )
        return (
            updated,
            effective,
            effective_product_schema,
            latest_version,
            upgrade_available,
        )
