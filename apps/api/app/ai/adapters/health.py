"""Tenant-authorized /ai/health probe router and dependency providers (CNV-023 / R-13)."""

from __future__ import annotations

import asyncio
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
    resolve_effective_task_model_config,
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
    """Load DB config for task_type with explicit provider precedence (env overrides cloud)."""
    return await resolve_effective_task_model_config(
        repo=repo,
        settings=settings,
        task_type=task_type,
        fallback_to_conversation_analysis=True,
    )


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
    resolved_cfg: ModelConfigRecord | None = None
    try:
        resolved_cfg = await resolve_task_model_config(
            repo=repo,
            settings=settings,
            task_type="health_probe",
        )
        adapter = await asyncio.to_thread(get_llm_adapter, request, settings)
        p_status = await adapter.health_check(
            model=resolved_cfg.primary_model,
            connect_timeout_seconds=resolved_cfg.connect_timeout_seconds,
            first_token_timeout_seconds=resolved_cfg.first_token_timeout_seconds,
            total_timeout_seconds=resolved_cfg.total_timeout_seconds,
        )
        if resolved_cfg.secondary_model == resolved_cfg.primary_model:
            s_status = p_status
        else:
            s_status = await adapter.health_check(
                model=resolved_cfg.secondary_model,
                connect_timeout_seconds=resolved_cfg.connect_timeout_seconds,
                first_token_timeout_seconds=resolved_cfg.first_token_timeout_seconds,
                total_timeout_seconds=resolved_cfg.total_timeout_seconds,
            )
    except (LLMUnsafeUrlError, LLMConfigurationError) as exc:
        return AiHealthOut(
            status="fallback",
            provider=settings.llm_provider.strip().lower() or "ollama",
            primary_model=resolved_cfg.primary_model if resolved_cfg is not None else "",
            secondary_model=resolved_cfg.secondary_model if resolved_cfg is not None else "",
            fallback_model=resolved_cfg.fallback_model if resolved_cfg is not None else "",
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
        primary_model=resolved_cfg.primary_model,
        secondary_model=resolved_cfg.secondary_model,
        fallback_model=resolved_cfg.fallback_model,
        primary_healthy=p_status.healthy,
        secondary_healthy=s_status.healthy,
        fallback_active=not p_status.healthy,
        latency_ms=p_status.latency_ms or s_status.latency_ms,
        digest=p_status.digest or s_status.digest or resolved_cfg.primary_digest,
        detail=detail,
    )
