"""Tenant-authorized /ai/health probe router and dependency providers (CNV-023 / R-13)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMAdapter,
    LLMConfigurationError,
    LLMUnsafeUrlError,
)
from app.ai.adapters.ollama import build_llm_adapter, build_ollama_fallback_adapter
from app.ai.adapters.repository import (
    ModelConfigRecord,
    ModelConfigRepository,
    SqlModelConfigRepository,
    StaticModelConfigRepository,
    normalize_llm_provider,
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
    fallback_healthy: bool = False
    fallback_provider: str = ""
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
    """Probe primary, secondary, and final Ollama fallback models cleanly; never fabricate."""
    resolved_cfg: ModelConfigRecord | None = None
    provider_name = normalize_llm_provider(settings) if settings.llm_provider else "ollama"
    fb_status: AdapterHealthStatus | None = None
    try:
        resolved_cfg = await resolve_task_model_config(
            repo=repo,
            settings=settings,
            task_type="health_probe",
        )
        adapter = await asyncio.to_thread(get_llm_adapter, request, settings)
        provider_name = adapter.provider_name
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
        if (
            resolved_cfg.fallback_model
            and adapter.provider_name != "ollama"
            and settings.ollama_enabled
        ):
            ollama_fb = getattr(request.app.state, "ollama_fallback_adapter", None)
            if ollama_fb is None:
                ollama_fb = await asyncio.to_thread(build_ollama_fallback_adapter, settings)
            if ollama_fb is not None:
                fb_status = await ollama_fb.health_check(
                    model=resolved_cfg.fallback_model,
                    connect_timeout_seconds=resolved_cfg.connect_timeout_seconds,
                    first_token_timeout_seconds=resolved_cfg.first_token_timeout_seconds,
                    total_timeout_seconds=resolved_cfg.total_timeout_seconds,
                )
    except (LLMUnsafeUrlError, LLMConfigurationError) as exc:
        fb_model = resolved_cfg.fallback_model if resolved_cfg is not None else ""
        if fb_model and settings.ollama_enabled and provider_name != "ollama":
            ollama_fb = getattr(request.app.state, "ollama_fallback_adapter", None)
            if ollama_fb is None:
                ollama_fb = await asyncio.to_thread(build_ollama_fallback_adapter, settings)
            if ollama_fb is not None:
                fb_status = await ollama_fb.health_check(model=fb_model)
        if fb_status is not None and fb_status.healthy:
            return AiHealthOut(
                status="degraded",
                provider="ollama",
                primary_model=resolved_cfg.primary_model if resolved_cfg is not None else "",
                secondary_model=resolved_cfg.secondary_model if resolved_cfg is not None else "",
                fallback_model=fb_model,
                primary_healthy=False,
                secondary_healthy=False,
                fallback_healthy=True,
                fallback_provider="ollama",
                fallback_active=True,
                latency_ms=fb_status.latency_ms,
                digest=fb_status.digest,
                detail=f"{str(exc)} Using Ollama fallback ({fb_model}).",
            )
        return AiHealthOut(
            status="unavailable",
            provider=provider_name,
            primary_model=resolved_cfg.primary_model if resolved_cfg is not None else "",
            secondary_model=resolved_cfg.secondary_model if resolved_cfg is not None else "",
            fallback_model=fb_model,
            primary_healthy=False,
            secondary_healthy=False,
            fallback_healthy=False,
            fallback_provider="",
            fallback_active=False,
            latency_ms=0,
            digest="",
            detail=str(exc),
        )

    fb_healthy = bool(fb_status and fb_status.healthy)
    fb_provider = fb_status.provider if fb_healthy and fb_status is not None else ""
    if p_status.healthy:
        overall = "healthy"
        fallback_active = False
        detail = p_status.detail
    elif s_status.healthy or fb_healthy:
        overall = "degraded"
        fallback_active = True
        detail = (
            s_status.detail
            if s_status.healthy
            else (fb_status.detail if fb_status is not None else p_status.detail)
        )
    else:
        overall = "unavailable"
        fallback_active = False
        detail = s_status.detail or p_status.detail

    return AiHealthOut(
        status=overall,
        provider=provider_name,
        primary_model=resolved_cfg.primary_model,
        secondary_model=resolved_cfg.secondary_model,
        fallback_model=resolved_cfg.fallback_model,
        primary_healthy=p_status.healthy,
        secondary_healthy=s_status.healthy,
        fallback_healthy=fb_healthy,
        fallback_provider=fb_provider,
        fallback_active=fallback_active,
        latency_ms=(
            p_status.latency_ms
            or s_status.latency_ms
            or (fb_status.latency_ms if fb_status else 0)
        ),
        digest=p_status.digest or s_status.digest or resolved_cfg.primary_digest,
        detail=detail,
    )
