"""Unit tests for the CONVORA AI API skeleton."""

from __future__ import annotations

import pytest
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient

from app.config import Settings
from app.deps import get_request_id
from app.errors import ProblemError, handle_problem_error, problem_response
from app.main import create_app


def test_health_endpoints_return_ok_and_request_id() -> None:
    """Verify /health and /api/v1/health return status ok and X-Request-ID."""
    client = TestClient(create_app(Settings(app_env="test")))

    for path in ("/health", "/api/v1/health"):
        response = client.get(path, headers={"X-Request-ID": "req-123"})
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == "req-123"
        assert response.json() == {
            "status": "ok",
            "service": "convora-api",
            "version": "0.1.0",
            "environment": "test",
        }


def test_ready_endpoint_reports_not_ready_when_unconfigured() -> None:
    """Verify /ready and /api/v1/ready return 503 not_ready while deps are unconfigured."""
    client = TestClient(create_app(Settings()))

    for path in ("/ready", "/api/v1/ready"):
        response = client.get(path)
        assert response.status_code == 503
        assert response.headers.get("X-Request-ID")
        assert response.json() == {
            "status": "not_ready",
            "database": "not_configured",
            "model_adapter": "not_configured",
        }


def test_settings_cors_origins_parses_comma_separated_list() -> None:
    """Verify Settings.cors_origins trims whitespace and ignores blanks."""
    settings = Settings(allowed_origins=" http://localhost:5173 , , https://app.example ")
    assert settings.cors_origins == ["http://localhost:5173", "https://app.example"]


def test_problem_error_handler_renders_rfc9457_json() -> None:
    """Verify ProblemError returns application/problem+json without stack traces."""
    app = create_app(Settings())
    router = APIRouter()

    @router.get("/boom")
    async def boom() -> None:
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail="email: not a valid address",
            problem_type="validation",
        )

    app.include_router(router)
    client = TestClient(app)
    response = client.get("/boom", headers={"X-Request-ID": "trace-42"})

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "https://api.convora.example/problems/validation",
        "title": "Validation failed",
        "status": 422,
        "detail": "email: not a valid address",
        "request_id": "trace-42",
    }


@pytest.mark.anyio
async def test_problem_response_helper_and_request_id_fallback() -> None:
    """Verify problem_response helper, unexpected error masking, and request_id fallback."""
    resp = problem_response(
        status=404,
        title="Not found",
        detail="Item missing",
        problem_type="https://api.convora.example/problems/not-found",
        request_id="req-9",
    )
    assert resp.status_code == 404
    assert resp.media_type == "application/problem+json"

    class _DummyReq:
        state = object()

    assert get_request_id(_DummyReq()) == "unknown"  # type: ignore[arg-type]

    req = Request({"type": "http", "headers": [], "method": "GET", "path": "/"})
    req.state.request_id = "req-500"
    err_resp = await handle_problem_error(req, RuntimeError("internal secret traceback"))
    assert err_resp.status_code == 500
    assert b"internal secret traceback" not in err_resp.body
    assert b"req-500" in err_resp.body
