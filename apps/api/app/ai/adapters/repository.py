"""Database-backed repository for loading pinned task model configurations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.models import ModelConfig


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


def default_model_config_for_task(task_type: str, settings: Settings) -> ModelConfigRecord:
    """Build deterministic fallback config from typed Settings when DB overrides are absent."""
    total_timeout = (
        settings.llm_assistant_total_timeout_seconds
        if task_type == "rag_answer"
        else settings.llm_total_timeout_seconds
    )
    return ModelConfigRecord(
        id=None,
        task_type=task_type,
        primary_model=settings.llm_primary_model,
        primary_digest="",
        secondary_model=settings.llm_secondary_model,
        secondary_digest="",
        fallback_model=settings.llm_fallback_model,
        num_ctx=settings.llm_num_ctx,
        connect_timeout_seconds=settings.llm_connect_timeout_seconds,
        first_token_timeout_seconds=settings.llm_first_token_timeout_seconds,
        total_timeout_seconds=total_timeout,
        is_active=True,
        updated_at=None,
    )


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
