"""Versioned JSON Schema, structural validator, and executable guard for industry templates."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ProblemError

TEMPLATE_SCHEMA_VERSION: Literal["2026-01"] = "2026-01"

IntentCategory = Literal["sales", "support", "booking", "general", "compliance"]
EntityValueType = Literal["string", "number", "currency", "date", "enum", "boolean", "location"]
KnowledgeKind = Literal["faq", "policy", "catalog", "manual"]
EscalationPriority = Literal["low", "medium", "high", "critical"]
DisclaimerSeverity = Literal["info", "warning", "compliance"]
SensitivityClass = Literal["pii", "sensitive", "restricted"]
SupportClass = Literal["class_a", "class_b"]
ProductAttrType = Literal["string", "number", "integer", "boolean", "array"]

PERMITTED_KPI_METRICS: frozenset[str] = frozenset(
    {
        "conversations_total",
        "qualified_leads_total",
        "tickets_created_total",
        "escalations_total",
        "median_first_response_seconds",
        "lead_conversion_rate",
        "booking_requests_total",
        "kb_citation_rate",
        "objection_count",
        "resolution_rate",
    }
)

_FORBIDDEN_EXECUTABLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("script tag", re.compile(r"<\s*/?\s*script\b", re.IGNORECASE)),
    ("dangerous URI", re.compile(r"(?:javascript|vbscript|data:text/html)\s*:", re.IGNORECASE)),
    ("HTML event handler", re.compile(r"\bon(?:load|error|click|mouseover)\s*=", re.IGNORECASE)),
    ("python code execution", re.compile(r"\b(?:eval|exec|__import__)\s*\(")),
    ("shell execution", re.compile(r"\b(?:subprocess\.|os\.system|os\.popen)\b")),
    ("shell subshell", re.compile(r"\$\([^)]+\)")),
    (
        "shell command invocation",
        re.compile(
            r"\b(?:bash|sh|zsh|powershell|pwsh|cmd)\s+-[ce]\b|"
            r"\brm\s+-rf\b|\bcurl\s+[^|]*\|\s*(?:sh|bash)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "SQL statement injection",
        re.compile(
            r"(?:;\s*(?:DROP|DELETE|TRUNCATE|ALTER|INSERT|UPDATE|GRANT|REVOKE)\s+|"
            r"\bUNION\s+(?:ALL\s+)?SELECT\b)",
            re.IGNORECASE,
        ),
    ),
    ("template code expression", re.compile(r"\$\{\{|\{\{[^}]*\}\}")),
)


class TemplateValidationError(ProblemError):
    """Raised when an industry template or template attribute fails schema validation."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            status=422,
            title="Industry template validation failed",
            detail=detail,
            problem_type="template-validation-failed",
        )


def assert_safe_template_content(value: Any, path: str = "root") -> None:
    """Recursively reject executable scripts, SQL statements, or shell patterns."""
    if isinstance(value, str):
        for label, pattern in _FORBIDDEN_EXECUTABLE_PATTERNS:
            if pattern.search(value):
                raise TemplateValidationError(
                    f"Template field '{path}' contains disallowed executable content ({label})."
                )
        return
    if isinstance(value, list):
        for idx, item in enumerate(value):
            assert_safe_template_content(item, f"{path}[{idx}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            assert_safe_template_content(str(key), f"{path}.<key:{key}>")
            assert_safe_template_content(item, f"{path}.{key}")


class _StrictTemplateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TemplateIntent(_StrictTemplateModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=4, max_length=500)
    category: IntentCategory


class ProductPropertySpec(_StrictTemplateModel):
    type: ProductAttrType
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    enum: list[str] | None = None
    minimum: float | None = None
    maximum: float | None = None
    min_length: int | None = Field(default=None, alias="minLength", ge=0)
    max_length: int | None = Field(default=None, alias="maxLength", ge=1)
    items_type: Literal["string", "number"] | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _validate_constraints(self) -> ProductPropertySpec:
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum")
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError("minLength cannot exceed maxLength")
        if self.type == "array" and self.items_type is None:
            raise ValueError("array product attribute must specify items_type")
        if self.enum is not None and len(self.enum) == 0:
            raise ValueError("enum cannot be empty")
        return self


class ProductAttributeSchema(_StrictTemplateModel):
    schema_uri: str = Field(
        default="https://json-schema.org/draft/2020-12/schema",
        alias="$schema",
    )
    type: Literal["object"] = "object"
    properties: dict[str, ProductPropertySpec] = Field(min_length=1)
    required: list[str] = Field(default_factory=list)
    additional_properties: bool = Field(default=False, alias="additionalProperties")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _validate_required_keys(self) -> ProductAttributeSchema:
        missing = [key for key in self.required if key not in self.properties]
        if missing:
            raise ValueError(f"required properties not defined in properties: {missing}")
        for prop_key in self.properties:
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", prop_key):
                raise ValueError(f"invalid product attribute key '{prop_key}'")
        return self


class TemplateEntityType(_StrictTemplateModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    label: str = Field(min_length=2, max_length=120)
    value_type: EntityValueType
    description: str = Field(min_length=3, max_length=300)
    required_for_summary: bool = False


class TemplatePipelineStage(_StrictTemplateModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,48}$")
    label: str = Field(min_length=2, max_length=100)
    order: int = Field(ge=1, le=50)
    terminal: bool = False


class TemplateQualificationRules(_StrictTemplateModel):
    required_fields: list[str] = Field(default_factory=list)
    optional_fields: list[str] = Field(default_factory=list)
    minimum_score: int = Field(default=50, ge=0, le=100)


class TemplateKbSection(_StrictTemplateModel):
    kind: KnowledgeKind
    title: str = Field(min_length=2, max_length=160)
    required: bool = False
    description: str = Field(min_length=4, max_length=400)


class TemplatePromptFragments(_StrictTemplateModel):
    tone: str = Field(min_length=3, max_length=200)
    terminology: list[str] = Field(default_factory=list, max_length=50)
    do_instructions: list[str] = Field(min_length=1, max_length=25)
    do_not_instructions: list[str] = Field(min_length=1, max_length=25)
    fallback_message: str = Field(min_length=10, max_length=400)


class TemplateEscalationRule(_StrictTemplateModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    trigger: str = Field(min_length=4, max_length=300)
    priority: EscalationPriority
    handoff_message: str = Field(min_length=5, max_length=400)
    target_role: Literal["owner", "admin", "manager", "sales", "support"]


class TemplateKpiDefinition(_StrictTemplateModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    label: str = Field(min_length=2, max_length=120)
    metric_id: str = Field(min_length=2, max_length=64)
    aggregation: Literal["count", "avg", "rate", "p95"]
    unit: str = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _validate_metric_allowlist(self) -> TemplateKpiDefinition:
        if self.metric_id not in PERMITTED_KPI_METRICS:
            raise ValueError(
                f"metric_id '{self.metric_id}' is not in permitted SQL metrics allowlist"
            )
        return self


class TemplateDisclaimer(_StrictTemplateModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    severity: DisclaimerSeverity
    text: str = Field(min_length=10, max_length=600)


class TemplateSensitiveField(_StrictTemplateModel):
    field: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    classification: SensitivityClass
    redact_in_logs: bool = True
    note: str = Field(min_length=3, max_length=300)


class TemplateWorkflowPreset(_StrictTemplateModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str = Field(min_length=3, max_length=140)
    trigger: str = Field(min_length=3, max_length=200)
    action: str = Field(min_length=3, max_length=200)
    requires_approval: bool = True
    scope_class: Literal["class_b"] = "class_b"


class IndustryTemplateDefinition(_StrictTemplateModel):
    """Canonical versioned industry template schema covering Section 10.1."""

    schema_version: Literal["2026-01"] = TEMPLATE_SCHEMA_VERSION
    slug: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    name: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=10, max_length=600)
    support_class: SupportClass
    compliance_notice: str | None = Field(default=None, max_length=600)
    intents: list[TemplateIntent] = Field(min_length=2)
    product_schema: ProductAttributeSchema
    entity_types: list[TemplateEntityType] = Field(min_length=2)
    pipeline_stages: list[TemplatePipelineStage] = Field(min_length=2)
    qualification_rules: TemplateQualificationRules
    kb_structure: list[TemplateKbSection] = Field(min_length=1)
    prompt_fragments: TemplatePromptFragments
    escalation_rules: list[TemplateEscalationRule] = Field(min_length=1)
    kpis: list[TemplateKpiDefinition] = Field(min_length=1)
    disclaimers: list[TemplateDisclaimer] = Field(default_factory=list)
    sensitive_fields: list[TemplateSensitiveField] = Field(default_factory=list)
    workflow_presets: list[TemplateWorkflowPreset] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_cross_references(self) -> IndustryTemplateDefinition:
        intent_codes = [item.code for item in self.intents]
        if len(intent_codes) != len(set(intent_codes)):
            raise ValueError("duplicate intent codes are not permitted")

        entity_names = [item.name for item in self.entity_types]
        if len(entity_names) != len(set(entity_names)):
            raise ValueError("duplicate entity_types names are not permitted")
        entity_set = set(entity_names)

        for field_name in (
            self.qualification_rules.required_fields + self.qualification_rules.optional_fields
        ):
            if field_name not in entity_set:
                raise ValueError(
                    f"qualification_rules references unknown entity_type '{field_name}'"
                )

        overlap = set(self.qualification_rules.required_fields) & set(
            self.qualification_rules.optional_fields
        )
        if overlap:
            raise ValueError(
                "qualification_rules fields cannot be both required and optional: "
                f"{sorted(overlap)}"
            )

        stage_keys = [stage.key for stage in self.pipeline_stages]
        stage_orders = [stage.order for stage in self.pipeline_stages]
        if len(stage_keys) != len(set(stage_keys)):
            raise ValueError("duplicate pipeline_stages keys")
        if len(stage_orders) != len(set(stage_orders)):
            raise ValueError("duplicate pipeline_stages order values")

        kpi_keys = [kpi.key for kpi in self.kpis]
        if len(kpi_keys) != len(set(kpi_keys)):
            raise ValueError("duplicate KPI keys")

        esc_codes = [rule.code for rule in self.escalation_rules]
        if len(esc_codes) != len(set(esc_codes)):
            raise ValueError("duplicate escalation_rules codes")

        if self.slug in {"healthcare_admin", "banking_support"}:
            if not self.compliance_notice:
                raise ValueError(f"regulated template '{self.slug}' requires compliance_notice")
            if not any(d.severity == "compliance" for d in self.disclaimers):
                raise ValueError(
                    f"regulated template '{self.slug}' requires at least one compliance disclaimer"
                )

        assert_safe_template_content(self.model_dump(mode="json", by_alias=True))
        return self


def validate_template_document(raw: dict[str, Any]) -> IndustryTemplateDefinition:
    """Validate an industry template dictionary against the versioned schema and safety rules."""
    if not isinstance(raw, dict):
        raise TemplateValidationError("Industry template document must be a JSON object.")
    assert_safe_template_content(raw)
    try:
        return IndustryTemplateDefinition.model_validate(raw)
    except TemplateValidationError:
        raise
    except Exception as exc:
        raise TemplateValidationError(str(exc)) from exc


def validate_attributes_against_product_schema(
    product_schema: dict[str, Any],
    attributes: dict[str, Any],
) -> dict[str, Any]:
    """Validate structured product attributes cleanly against a template's `product_schema`."""
    schema_obj = ProductAttributeSchema.model_validate(product_schema)
    if not isinstance(attributes, dict):
        raise TemplateValidationError("Product attributes must be a JSON object.")
    assert_safe_template_content(attributes, path="attributes")

    for req_key in schema_obj.required:
        if req_key not in attributes or attributes[req_key] is None or attributes[req_key] == "":
            raise TemplateValidationError(f"Missing required product attribute '{req_key}'.")

    for key, val in attributes.items():
        spec = schema_obj.properties.get(key)
        if spec is None:
            if not schema_obj.additional_properties:
                raise TemplateValidationError(
                    f"Unknown product attribute '{key}' is not permitted by "
                    "template product_schema."
                )
            continue
        _validate_single_attribute_value(key, val, spec)
    return attributes


def _validate_single_attribute_value(key: str, val: Any, spec: ProductPropertySpec) -> None:
    if spec.type == "string":
        if not isinstance(val, str):
            raise TemplateValidationError(f"Attribute '{key}' must be a string.")
        if spec.min_length is not None and len(val) < spec.min_length:
            raise TemplateValidationError(
                f"Attribute '{key}' must be at least {spec.min_length} characters."
            )
        if spec.max_length is not None and len(val) > spec.max_length:
            raise TemplateValidationError(
                f"Attribute '{key}' must be at most {spec.max_length} characters."
            )
        if spec.enum is not None and val not in spec.enum:
            raise TemplateValidationError(
                f"Attribute '{key}' must be one of {spec.enum}."
            )
    elif spec.type == "integer":
        if isinstance(val, bool) or not isinstance(val, int):
            raise TemplateValidationError(f"Attribute '{key}' must be an integer.")
        _check_numeric_bounds(key, float(val), spec)
    elif spec.type == "number":
        if isinstance(val, bool) or not isinstance(val, int | float):
            raise TemplateValidationError(f"Attribute '{key}' must be a number.")
        _check_numeric_bounds(key, float(val), spec)
    elif spec.type == "boolean":
        if not isinstance(val, bool):
            raise TemplateValidationError(f"Attribute '{key}' must be a boolean.")
    elif spec.type == "array":
        if not isinstance(val, list):
            raise TemplateValidationError(f"Attribute '{key}' must be an array.")
        expected = str if spec.items_type == "string" else (int, float)
        for item in val:
            if isinstance(item, bool) or not isinstance(item, expected):
                raise TemplateValidationError(
                    f"Attribute '{key}' items must match type '{spec.items_type}'."
                )


def _check_numeric_bounds(key: str, num: float, spec: ProductPropertySpec) -> None:
    if spec.minimum is not None and num < spec.minimum:
        raise TemplateValidationError(f"Attribute '{key}' must be >= {spec.minimum}.")
    if spec.maximum is not None and num > spec.maximum:
        raise TemplateValidationError(f"Attribute '{key}' must be <= {spec.maximum}.")


def get_template_json_schema() -> dict[str, Any]:
    """Export the canonical Draft 2020-12 JSON Schema for industry templates."""
    schema = IndustryTemplateDefinition.model_json_schema(by_alias=True)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = f"https://convora.ai/schemas/industry-template/{TEMPLATE_SCHEMA_VERSION}"
    return schema
