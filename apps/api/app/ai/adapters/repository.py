"""Database-backed repository for loading pinned task model configurations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters.base import LLMConfigurationError
from app.config import Settings
from app.core.models import ModelConfig

SUPPORTED_LLM_PROVIDERS: frozenset[str] = frozenset({"ollama", "openai_compatible", "gemini"})
OLLAMA_DEFAULT_MODELS: frozenset[str] = frozenset({"qwen3:8b", "gemma4:e4b", "phi3:mini"})


@dataclass(frozen=True, slots=True)
class ModelConfigRecord:
    """Resolved model routing parameters loaded from `model_configs` or settings defaults."""

    id: uuid.UUID | None
    task_type: str
    primary_model: str
    primary_digest: str
    secondary_model: str
    secondary_digest: str
    fallback_model: str
    num_ctx: int
    connect_timeout_seconds: float
    first_token_timeout_seconds: float
    total_timeout_seconds: float
    is_active: bool
    updated_at: datetime | None = None


def _to_record(row: ModelConfig) -> ModelConfigRecord:
    return ModelConfigRecord(
        id=row.id,
        task_type=row.task_type,
        primary_model=row.primary_model,
        primary_digest=row.primary_digest,
        secondary_model=row.secondary_model,
        secondary_digest=row.secondary_digest,
        fallback_model=row.fallback_model,
        num_ctx=int(row.num_ctx),
        connect_timeout_seconds=float(row.connect_timeout_seconds),
        first_token_timeout_seconds=float(row.first_token_timeout_seconds),
        total_timeout_seconds=float(row.total_timeout_seconds),
        is_active=bool(row.is_active),
        updated_at=row.updated_at,
    )


def normalize_llm_provider(settings: Settings) -> str:
    """Return validated provider name ('ollama', 'openai_compatible', or 'gemini')."""
    provider = settings.llm_provider.strip().lower()
    if not provider:
        return "ollama"
    if provider == "gemini_chain":
        return "gemini"
    if provider not in SUPPORTED_LLM_PROVIDERS:
        raise LLMConfigurationError(
            f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. "
            "Expected 'gemini', 'ollama', or 'openai_compatible'."
        )
    return provider


def resolve_ollama_fallback_model(settings: Settings) -> str:
    """Resolve explicit Ollama model tag when Ollama acts as standalone or final fallback."""
    explicit = settings.ollama_model.strip()
    if explicit:
        return explicit
    fb = settings.llm_fallback_model.strip()
    if fb and (fb in OLLAMA_DEFAULT_MODELS or ":" in fb):
        return fb
    prim = settings.llm_primary_model.strip()
    if prim and (prim in OLLAMA_DEFAULT_MODELS or ":" in prim):
        return prim
    return "qwen3:8b"


def _validate_cloud_model_name(env_name: str, raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise LLMConfigurationError(
            f"{env_name} must be configured when LLM_PROVIDER=openai_compatible."
        )
    if any(ch.isspace() for ch in cleaned):
        raise LLMConfigurationError(f"{env_name} must not contain whitespace.")
    if cleaned in OLLAMA_DEFAULT_MODELS:
        raise LLMConfigurationError(
            f"{env_name} cannot use Ollama default model '{cleaned}' when "
            "LLM_PROVIDER=openai_compatible; configure an explicit cloud model identifier."
        )
    return cleaned


def resolve_provider_model_names(settings: Settings) -> tuple[str, str, str]:
    """Resolve explicit (primary, secondary, fallback) model names for the active provider.

    - For `ollama`: preserves configured local defaults (`qwen3:8b` / `gemma4:e4b` / `phi3:mini`).
    - For `openai_compatible`: requires explicit non-Ollama `LLM_PRIMARY_MODEL`; if secondary or
      fallback env vars were not explicitly set, inherits from primary/secondary instead of
      silently leaking Ollama defaults to cloud inference gateways.
    """
    provider = normalize_llm_provider(settings)
    if provider == "gemini":
        primary = settings.gemini_primary_model.strip()
        if not primary or any(ch.isspace() for ch in primary):
            raise LLMConfigurationError(
                "GEMINI_PRIMARY_MODEL must be a non-empty model identifier without spaces."
            )
        secondary = settings.gemini_secondary_model.strip() or primary
        if any(ch.isspace() for ch in secondary):
            raise LLMConfigurationError("GEMINI_SECONDARY_MODEL must not contain whitespace.")
        fallback = (
            resolve_ollama_fallback_model(settings)
            if settings.ollama_enabled and settings.ollama_base_url.strip()
            else ""
        )
        return primary, secondary, fallback

    if provider == "ollama":
        primary = settings.llm_primary_model.strip()
        if not primary:
            raise LLMConfigurationError("LLM_PRIMARY_MODEL must not be empty.")
        secondary = settings.llm_secondary_model.strip() or primary
        fallback = settings.llm_fallback_model.strip() or secondary
        return primary, secondary, fallback

    # openai_compatible: explicit cloud model configuration required; never silently use Ollama tags
    if "llm_primary_model" not in settings.model_fields_set:
        raise LLMConfigurationError(
            "LLM_PRIMARY_MODEL must be explicitly set when LLM_PROVIDER=openai_compatible."
        )
    primary = _validate_cloud_model_name("LLM_PRIMARY_MODEL", settings.llm_primary_model)
    if "llm_secondary_model" in settings.model_fields_set and settings.llm_secondary_model.strip():
        secondary = _validate_cloud_model_name("LLM_SECONDARY_MODEL", settings.llm_secondary_model)
    else:
        secondary = primary
    if "llm_fallback_model" in settings.model_fields_set and settings.llm_fallback_model.strip():
        fallback = _validate_cloud_model_name("LLM_FALLBACK_MODEL", settings.llm_fallback_model)
    else:
        fallback = secondary
    return primary, secondary, fallback


def apply_provider_model_precedence(
    record: ModelConfigRecord,
    settings: Settings,
) -> ModelConfigRecord:
    """Apply explicit provider precedence between DB `model_configs` rows and Settings.

    - When `LLM_PROVIDER=ollama`: DB `model_configs` rows remain authoritative.
    - When `LLM_PROVIDER=openai_compatible`: environment-configured cloud model names take
      precedence over Ollama-seeded DB model identifiers while preserving task-specific timeouts
      and `num_ctx` from the DB row.
    """
    provider = normalize_llm_provider(settings)
    if provider == "gemini":
        primary = settings.gemini_primary_model.strip()
        if not primary or any(ch.isspace() for ch in primary):
            raise LLMConfigurationError(
                "GEMINI_PRIMARY_MODEL must be a non-empty model identifier without spaces."
            )
        secondary = settings.gemini_secondary_model.strip() or primary
        if any(ch.isspace() for ch in secondary):
            raise LLMConfigurationError("GEMINI_SECONDARY_MODEL must not contain whitespace.")
        fallback = (
            resolve_ollama_fallback_model(settings)
            if settings.ollama_enabled and settings.ollama_base_url.strip()
            else ""
        )
        return primary, secondary, fallback

    if provider == "ollama":
        return record
    primary, secondary, fallback = resolve_provider_model_names(settings)
    return ModelConfigRecord(
        id=record.id,
        task_type=record.task_type,
        primary_model=primary,
        primary_digest="",
        secondary_model=secondary,
        secondary_digest="",
        fallback_model=fallback,
        num_ctx=record.num_ctx,
        connect_timeout_seconds=record.connect_timeout_seconds,
        first_token_timeout_seconds=record.first_token_timeout_seconds,
        total_timeout_seconds=record.total_timeout_seconds,
        is_active=record.is_active,
        updated_at=record.updated_at,
    )


def default_model_config_for_task(task_type: str, settings: Settings) -> ModelConfigRecord:
    """Build deterministic fallback config from typed Settings when DB overrides are absent."""
    primary, secondary, fallback = resolve_provider_model_names(settings)
    total_timeout = (
        settings.llm_assistant_total_timeout_seconds
        if task_type == "rag_answer"
        else settings.llm_total_timeout_seconds
    )
    return ModelConfigRecord(
        id=None,
        task_type=task_type,
        primary_model=primary,
        primary_digest="",
        secondary_model=secondary,
        secondary_digest="",
        fallback_model=fallback,
        num_ctx=settings.llm_num_ctx,
        connect_timeout_seconds=settings.llm_connect_timeout_seconds,
        first_token_timeout_seconds=settings.llm_first_token_timeout_seconds,
        total_timeout_seconds=total_timeout,
        is_active=True,
        updated_at=None,
    )


async def resolve_effective_task_model_config(
    *,
    repo: ModelConfigRepository,
    settings: Settings,
    task_type: str,
    fallback_to_conversation_analysis: bool = True,
) -> ModelConfigRecord:
    """Single authoritative task model resolver enforcing explicit provider precedence."""
    # Validate provider & cloud model env BEFORE any DB query so misconfig fails fast
    resolve_provider_model_names(settings)
    rec = await repo.get_for_task(task_type)
    if rec is None and fallback_to_conversation_analysis and task_type != "conversation_analysis":
        rec = await repo.get_for_task("conversation_analysis")
    if rec is None:
        return default_model_config_for_task(task_type, settings)
    return apply_provider_model_precedence(rec, settings)


class ModelConfigRepository(Protocol):
    """Protocol for reading active task model configs."""

    async def get_for_task(self, task_type: str) -> ModelConfigRecord | None:
        """Return active config row for `task_type`, or None if absent."""

    async def list_configs(self) -> list[ModelConfigRecord]:
        """List all configured tasks ordered by task_type."""


class SqlModelConfigRepository:
    """PostgreSQL repository querying the global `model_configs` table cleanly via ORM."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_for_task(self, task_type: str) -> ModelConfigRecord | None:
        row = (
            await self._session.execute(
                select(ModelConfig).where(
                    ModelConfig.task_type == task_type,
                    ModelConfig.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        return _to_record(row) if row is not None else None

    async def list_configs(self) -> list[ModelConfigRecord]:
        rows = (
            await self._session.execute(
                select(ModelConfig).order_by(ModelConfig.task_type.asc())
            )
        ).scalars().all()
        return [_to_record(r) for r in rows]


class StaticModelConfigRepository:
    """In-memory ModelConfigRepository double for offline unit/API tests."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        configs: dict[str, ModelConfigRecord] | None = None,
    ) -> None:
        self._settings = settings or Settings()
        self._configs = dict(configs or {})

    def set_config(self, record: ModelConfigRecord) -> None:
        self._configs[record.task_type] = record

    async def get_for_task(self, task_type: str) -> ModelConfigRecord | None:
        if task_type in self._configs:
            rec = self._configs[task_type]
            return rec if rec.is_active else None
        return default_model_config_for_task(task_type, self._settings)

    async def list_configs(self) -> list[ModelConfigRecord]:
        return sorted(self._configs.values(), key=lambda r: r.task_type)
