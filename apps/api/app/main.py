"""FastAPI application entrypoint, lifecycle wiring, and health/auth routes."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import cast

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.adapters.base import LLMConfigurationError, LLMUnsafeUrlError
from app.ai.adapters.health import ai_health_router, get_llm_adapter
from app.ai.adapters.ollama import build_ollama_fallback_adapter
from app.ai.adapters.repository import resolve_provider_model_names
from app.ai.agents.sales_copilot import sales_copilot_router
from app.ai.agents.support import assistant_router
from app.analytics.router import analytics_router, exports_router
from app.auth.email import build_email_sender
from app.auth.mfa import me_mfa_router, mfa_auth_router
from app.auth.oauth import me_oauth_router, oauth_router
from app.auth.router import auth_router, me_router
from app.business.products import offers_router, products_router
from app.business.templates.router import org_template_router, templates_router
from app.config import Settings, get_settings
from app.consent.router import consent_router
from app.conversations.analysis import conversations_analysis_router
from app.core.audit import audit_router
from app.core.db import create_async_db_engine, create_session_factory, session_scope
from app.core.jobs import jobs_router
from app.core.tenancy import TenantContextMiddleware
from app.crm.router import crm_router
from app.deps import get_app_settings, get_request_id
from app.errors import PROBLEM_BASE_URL, ProblemError, handle_problem_error, problem_response
from app.knowledge.retrieval import make_embedding_post_processor_factory
from app.knowledge.router import knowledge_router
from app.knowledge.worker import KnowledgeWorker
from app.orgs.router import (
    invitations_router,
    me_export_router,
    org_auth_router,
    org_router,
    orgs_router,
)
from app.orgs.setup import setup_router
from app.speech.diarization import diarization_router
from app.speech.router import speech_router
from app.support.router import support_router
from app.workflows.router import workflows_router

_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


async def _handle_validation_error(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Render FastAPI/Pydantic validation errors as RFC 9457 application/problem+json (B-15)."""
    detail = "Invalid request payload or query parameters."
    if isinstance(exc, RequestValidationError):
        parts: list[str] = []
        for err in exc.errors()[:5]:
            loc = ".".join(str(segment) for segment in err.get("loc", ()) if segment != "body")
            msg = str(err.get("msg", "invalid value"))
            parts.append(f"{loc}: {msg}" if loc else msg)
        if parts:
            detail = "; ".join(parts)
    return problem_response(
        status=422,
        title="Validation failed",
        detail=detail,
        problem_type=f"{PROBLEM_BASE_URL}/validation",
        request_id=get_request_id(request),
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the CONVORA AI FastAPI application."""
    resolved = settings or get_settings()
    _ = resolved.validated_secret_key
    _ = resolved.validated_data_encryption_key
    _ = resolved.effective_cookie_secure
    email_sender = build_email_sender(resolved)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = None
        worker: KnowledgeWorker | None = None
        if resolved.database_url.get_secret_value().strip():
            engine = create_async_db_engine(
                resolved.database_url.get_secret_value(),
                app_env=resolved.app_env,
                echo=resolved.db_echo,
            )
            session_factory = create_session_factory(engine)
            application.state.db_engine = engine
            application.state.db_session_factory = session_factory
            if resolved.kb_worker_enabled:
                pp_factory = getattr(application.state, "kb_post_processor_factory", None)
                worker = KnowledgeWorker(
                    session_factory=session_factory,
                    settings=resolved,
                    post_processor_factory=pp_factory,
                )
                worker.start()
                application.state.kb_worker = worker
        try:
            yield
        finally:
            if worker is not None:
                await worker.stop()
            if engine is not None:
                await engine.dispose()

    enable_docs = resolved.is_local_or_test
    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
        lifespan=lifespan,
    )
    application.state.email_sender = email_sender
    application.state.kb_post_processor_factory = make_embedding_post_processor_factory(resolved)
    if settings is not None:
        application.dependency_overrides[get_app_settings] = lambda: resolved

    application.add_middleware(TenantContextMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "Idempotency-Key"],
    )

    @application.middleware("http")
    async def attach_request_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        raw_req_id = (request.headers.get("X-Request-ID") or "").strip()
        req_id = raw_req_id if _VALID_REQUEST_ID_RE.fullmatch(raw_req_id) else str(uuid.uuid4())
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), geolocation=(), microphone=(self)"
        )
        if resolved.effective_cookie_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        if request.url.path.startswith(resolved.api_v1_prefix):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        return response

    application.add_exception_handler(ProblemError, handle_problem_error)
    application.add_exception_handler(RequestValidationError, _handle_validation_error)
    application.add_exception_handler(Exception, handle_problem_error)

    application.include_router(auth_router, prefix=resolved.api_v1_prefix)
    application.include_router(oauth_router, prefix=resolved.api_v1_prefix)
    application.include_router(mfa_auth_router, prefix=resolved.api_v1_prefix)
    application.include_router(me_router, prefix=resolved.api_v1_prefix)
    application.include_router(me_oauth_router, prefix=resolved.api_v1_prefix)
    application.include_router(me_export_router, prefix=resolved.api_v1_prefix)
    application.include_router(me_mfa_router, prefix=resolved.api_v1_prefix)
    application.include_router(org_auth_router, prefix=resolved.api_v1_prefix)
    application.include_router(orgs_router, prefix=resolved.api_v1_prefix)
    application.include_router(org_router, prefix=resolved.api_v1_prefix)
    application.include_router(setup_router, prefix=resolved.api_v1_prefix)
    application.include_router(invitations_router, prefix=resolved.api_v1_prefix)
    application.include_router(audit_router, prefix=resolved.api_v1_prefix)
    application.include_router(templates_router, prefix=resolved.api_v1_prefix)
    application.include_router(org_template_router, prefix=resolved.api_v1_prefix)
    application.include_router(products_router, prefix=resolved.api_v1_prefix)
    application.include_router(offers_router, prefix=resolved.api_v1_prefix)
    application.include_router(knowledge_router, prefix=resolved.api_v1_prefix)
    application.include_router(jobs_router, prefix=resolved.api_v1_prefix)
    application.include_router(ai_health_router, prefix=resolved.api_v1_prefix)
    application.include_router(consent_router, prefix=resolved.api_v1_prefix)
    application.include_router(speech_router, prefix=resolved.api_v1_prefix)
    application.include_router(diarization_router, prefix=resolved.api_v1_prefix)
    application.include_router(conversations_analysis_router, prefix=resolved.api_v1_prefix)
    application.include_router(sales_copilot_router, prefix=resolved.api_v1_prefix)
    application.include_router(assistant_router, prefix=resolved.api_v1_prefix)
    application.include_router(crm_router, prefix=resolved.api_v1_prefix)
    application.include_router(analytics_router, prefix=resolved.api_v1_prefix)
    application.include_router(exports_router, prefix=resolved.api_v1_prefix)
    application.include_router(support_router, prefix=resolved.api_v1_prefix)
    application.include_router(workflows_router, prefix=resolved.api_v1_prefix)

    @application.get("/health", tags=["system"])
    @application.get(f"{resolved.api_v1_prefix}/health", tags=["system"])
    async def health(
        app_settings: Settings = Depends(get_app_settings),
    ) -> JSONResponse:
        """Liveness probe confirming the API process is running."""
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "service": "convora-api",
                "version": app_settings.app_version,
                "environment": app_settings.app_env,
            },
            headers={"Cache-Control": "no-store"},
        )

    @application.get("/ready", tags=["system"])
    @application.get(f"{resolved.api_v1_prefix}/ready", tags=["system"])
    async def ready(
        request: Request,
        app_settings: Settings = Depends(get_app_settings),
    ) -> JSONResponse:
        """Readiness probe checking PostgreSQL connectivity and AI adapter mode (AC-21)."""
        factory = getattr(request.app.state, "db_session_factory", None)
        if factory is None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": "not_configured",
                    "model_adapter": "not_configured",
                },
                headers={"Cache-Control": "no-store"},
            )

        typed_factory = cast(async_sessionmaker[AsyncSession], factory)
        try:
            async with session_scope(typed_factory) as session:
                await session.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": "unavailable",
                    "model_adapter": "unknown",
                },
                headers={"Cache-Control": "no-store"},
            )

        model_adapter_state = "unavailable"
        try:
            primary_model, secondary_model, fallback_model = resolve_provider_model_names(
                app_settings
            )
            connect_to = min(1.5, app_settings.llm_connect_timeout_seconds)
            first_token_to = min(2.0, app_settings.llm_first_token_timeout_seconds)
            total_to = min(3.0, app_settings.llm_total_timeout_seconds)
            try:
                adapter = await asyncio.to_thread(get_llm_adapter, request, app_settings)
                primary_status = await adapter.health_check(
                    model=primary_model,
                    connect_timeout_seconds=connect_to,
                    first_token_timeout_seconds=first_token_to,
                    total_timeout_seconds=total_to,
                )
                if primary_status.healthy:
                    model_adapter_state = f"{adapter.provider_name}_primary"
                elif secondary_model != primary_model:
                    secondary_status = await adapter.health_check(
                        model=secondary_model,
                        connect_timeout_seconds=connect_to,
                        first_token_timeout_seconds=first_token_to,
                        total_timeout_seconds=total_to,
                    )
                    if secondary_status.healthy:
                        model_adapter_state = f"{adapter.provider_name}_secondary"
            except (LLMConfigurationError, LLMUnsafeUrlError):
                adapter = None

            if (
                model_adapter_state == "unavailable"
                and fallback_model
                and app_settings.ollama_enabled
                and (adapter is None or adapter.provider_name != "ollama")
            ):
                ollama_fb = getattr(request.app.state, "ollama_fallback_adapter", None)
                if ollama_fb is None:
                    ollama_fb = await asyncio.to_thread(
                        build_ollama_fallback_adapter, app_settings
                    )
                if ollama_fb is not None:
                    fb_status = await ollama_fb.health_check(
                        model=fallback_model,
                        connect_timeout_seconds=connect_to,
                        first_token_timeout_seconds=first_token_to,
                        total_timeout_seconds=total_to,
                    )
                    if fb_status.healthy:
                        model_adapter_state = "ollama_fallback"
        except (LLMConfigurationError, LLMUnsafeUrlError, Exception):
            model_adapter_state = "unavailable"

        return JSONResponse(
            status_code=200,
            content={
                "status": "ready",
                "database": "ok",
                "model_adapter": model_adapter_state,
            },
            headers={"Cache-Control": "no-store"},
        )

    return application


app = create_app()
