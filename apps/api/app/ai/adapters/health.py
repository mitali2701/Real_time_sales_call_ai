"""Tenant-authorized /ai/health probe router and dependency providers (CNV-023 / R-13)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.adapters.base import (
    LLMAdapter,
    LLMConfigurationError,
    LLMUnsafeUrlError,
)
from app.ai.adapters.ollama import build_llm_adapter
from app.ai.adapters.repository import (
    ModelConfigRecord,
    ModelConfigRepository,
    SqlModelConfigRepository,
    StaticModelConfigRepository,
    default_model_config_for_task,
)
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.db import session_scope
from app.core.permissions import require_permission
from app.deps import get_app_settings

ai_health_router = APIRouter(prefix="/ai", tags=["ai"])


class AiHealthOut(BaseModel):
    """Public /api/v1/ai/health model readiness & fallback status contract."""

    model_config = ConfigDict(extra="forbid")

    status: str
    provider: str
    primary_model: str
    secondary_model: str
    fallback_model: str
    primary_healthy: bool
    secondary_healthy: bool
    fallback_active: bool
    latency_ms: int
    digest: str
    detail: str


def get_llm_adapter(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> LLMAdapter:
    """Resolve configured LLMAdapter from app state or Settings."""
    cached = getattr(request.app.state, "llm_adapter", None)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    return build_llm_adapter(settings)


async def get_model_config_repository(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> AsyncIterator[ModelConfigRepository]:
    """Resolve DB-backed ModelConfigRepository when DB is configured, else Settings fallback."""
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is None:
        yield StaticModelConfigRepository(settings=settings)
        return
    typed_factory = cast(async_sessionmaker[AsyncSession], factory)
    async with session_scope(typed_factory) as session:
        yield SqlModelConfigRepository(session)


async def resolve_task_model_config(
    *,
    repo: ModelConfigRepository,
    settings: Settings,
    task_type: str,
) -> ModelConfigRecord:
    """Load DB config for task_type, falling back to conversation_analysis or Settings."""
    rec = await repo.get_for_task(task_type)
    if rec is not None:
        return rec
    if task_type != "conversation_analysis":
        fallback_rec = await repo.get_for_task("conversation_analysis")
        if fallback_rec is not None:
            return fallback_rec
    return default_model_config_for_task(task_type, settings)


@ai_health_router.get(
    "/health",
    response_model=AiHealthOut,
    responses={401: {"description": "Authentication required"}, 403: {"description": "Forbidden"}},
)
async def ai_health(
    request: Request,
    _auth: AuthenticatedSession = Depends(require_permission("org:read")),
    settings: Settings = Depends(get_app_settings),
    repo: ModelConfigRepository = Depends(get_model_config_repository),
) -> AiHealthOut:
    """Probe primary and secondary LLM models cleanly; never crash when provider is unavailable."""
    cfg = await resolve_task_model_config(
        repo=repo,
        settings=settings,
        task_type="health_probe",
    )
    try:
        adapter = get_llm_adapter(request, settings)
        p_status = await adapter.health_check(
            model=cfg.primary_model,
            connect_timeout_seconds=cfg.connect_timeout_seconds,
            first_token_timeout_seconds=cfg.first_token_timeout_seconds,
            total_timeout_seconds=cfg.total_timeout_seconds,
        )
        s_status = await adapter.health_check(
            model=cfg.secondary_model,
            connect_timeout_seconds=cfg.connect_timeout_seconds,
            first_token_timeout_seconds=cfg.first_token_timeout_seconds,
            total_timeout_seconds=cfg.total_timeout_seconds,
        )
    except (LLMUnsafeUrlError, LLMConfigurationError) as exc:
        return AiHealthOut(
            status="fallback",
            provider=settings.llm_provider.strip().lower() or "ollama",
            primary_model=cfg.primary_model,
            secondary_model=cfg.secondary_model,
            fallback_model=cfg.fallback_model,
            primary_healthy=False,
            secondary_healthy=False,
            fallback_active=True,
            latency_ms=0,
            digest="",
            detail=str(exc),
        )

    overall = "healthy" if p_status.healthy else ("degraded" if s_status.healthy else "fallback")
    detail = p_status.detail if p_status.healthy else (s_status.detail or p_status.detail)
    return AiHealthOut(
        status=overall,
        provider=adapter.provider_name,
        primary_model=cfg.primary_model,
        secondary_model=cfg.secondary_model,
        fallback_model=cfg.fallback_model,
        primary_healthy=p_status.healthy,
        secondary_healthy=s_status.healthy,
        fallback_active=not (p_status.healthy and s_status.healthy),
        latency_ms=p_status.latency_ms or s_status.latency_ms,
        digest=p_status.digest or s_status.digest or cfg.primary_digest,
        detail=detail,
    )
