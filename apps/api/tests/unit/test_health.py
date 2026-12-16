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


def test_create_app_masks_unhandled_exceptions_with_rfc9457_and_sanitized_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unhandled exceptions return RFC 9457 500 JSON and log class/request_id without trace."""
    app = create_app(Settings(app_env="test"))
    router = APIRouter()

    @router.get("/unhandled-boom")
    async def unhandled_boom() -> None:
        raise RuntimeError("postgresql://convora_app:secret@neon.tech/convora")

    app.include_router(router)
    client = TestClient(app, raise_server_exceptions=False)

    with caplog.at_level("ERROR", logger="convora.errors"):
        response = client.get("/unhandled-boom", headers={"X-Request-ID": "req-unhandled-1"})

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["x-request-id"] == "req-unhandled-1"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-security-policy"] == (
        "default-src 'none'; frame-ancestors 'none'"
    )
    assert response.json() == {
        "type": "https://api.convora.example/problems/internal",
        "title": "Internal server error",
        "status": 500,
        "detail": "An unexpected error occurred.",
        "request_id": "req-unhandled-1",
    }
    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "type=RuntimeError" in joined
    assert "request_id=req-unhandled-1" in joined
    assert "neon.tech" not in joined
    assert "secret" not in joined


def test_async_services_offload_argon2_calls_to_thread() -> None:
    """Async functions across app/ must wrap Argon2id CPU calls in asyncio.to_thread."""
    import ast
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[2] / "app"
    argon2_methods = {"hash_password", "verify_password", "dummy_verify"}
    for py_file in sorted(app_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef):
                for call in ast.walk(node):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                        if call.func.attr in argon2_methods:
                            rel = py_file.relative_to(app_dir.parent)
                            raise AssertionError(
                                f"{rel}:{call.lineno} calls {call.func.attr}() synchronously "
                                f"inside async def {node.name} without asyncio.to_thread"
                            )
