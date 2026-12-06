"""FastAPI application entrypoint and liveness endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.deps import get_app_settings
from app.errors import ProblemError, handle_problem_error


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the CONVORA AI FastAPI application."""
    resolved = settings or get_settings()
    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    if settings is not None:
        application.dependency_overrides[get_app_settings] = lambda: resolved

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
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    application.add_exception_handler(ProblemError, handle_problem_error)

    @application.get("/health", tags=["system"])
    @application.get(f"{resolved.api_v1_prefix}/health", tags=["system"])
    async def health(
        app_settings: Settings = Depends(get_app_settings),
    ) -> dict[str, str]:
        """Liveness probe confirming the API process is running."""
        return {
            "status": "ok",
            "service": "convora-api",
            "version": app_settings.app_version,
            "environment": app_settings.app_env,
        }

    @application.get("/ready", tags=["system"])
    @application.get(f"{resolved.api_v1_prefix}/ready", tags=["system"])
    async def ready() -> JSONResponse:
        """Readiness probe fails closed (503) until database and model checks are wired."""
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "database": "not_configured",
                "model_adapter": "not_configured",
            },
        )

    return application


app = create_app()
