"""Industry template schema, canonical templates, repository, service, and API routers."""

from app.business.templates.catalogue import (
    CANONICAL_TEMPLATES,
    CANONICAL_TEMPLATES_BY_SLUG,
    build_default_org_settings_payload,
    get_canonical_template,
)
from app.business.templates.router import (
    get_template_repository,
    get_template_service,
    org_template_router,
    templates_router,
)
from app.business.templates.schema import (
    PERMITTED_KPI_METRICS,
    TEMPLATE_SCHEMA_VERSION,
    IndustryTemplateDefinition,
    TemplateValidationError,
    get_template_json_schema,
    validate_attributes_against_product_schema,
    validate_template_document,
)
from app.business.templates.service import TemplateService

__all__ = [
    "CANONICAL_TEMPLATES",
    "CANONICAL_TEMPLATES_BY_SLUG",
    "IndustryTemplateDefinition",
    "PERMITTED_KPI_METRICS",
    "TEMPLATE_SCHEMA_VERSION",
    "TemplateService",
    "TemplateValidationError",
    "build_default_org_settings_payload",
    "get_canonical_template",
    "get_template_json_schema",
    "get_template_repository",
    "get_template_service",
    "org_template_router",
    "templates_router",
    "validate_attributes_against_product_schema",
    "validate_template_document",
]
