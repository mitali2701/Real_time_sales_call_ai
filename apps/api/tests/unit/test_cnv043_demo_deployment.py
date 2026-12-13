"""Tests for CNV-043 demo deployment manifests, /ready checks, smoke tool, and seed CLI."""

from __future__ import annotations

import importlib.util
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ai.adapters.base import AdapterHealthStatus
from app.business.seeds.cli import main as seed_cli_main
from app.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[4]


class _FakeSession:
    def __init__(self, *, fail_query: bool = False) -> None:
        self._fail_query = fail_query

    async def execute(self, _stmt: object) -> object:
        if self._fail_query:
            raise RuntimeError("database connection lost")
        return SimpleNamespace(scalar=lambda: 1)

    async def rollback(self) -> None:
        return None


def _make_session_factory(*, fail_query: bool = False):  # type: ignore[no-untyped-def]
    @asynccontextmanager
    async def _factory():  # type: ignore[no-untyped-def]
        yield _FakeSession(fail_query=fail_query)

    return _factory


class _FakeAdapter:
    def __init__(self, *, primary_healthy: bool, secondary_healthy: bool = False) -> None:
        self.provider_name = "ollama"
        self._primary_healthy = primary_healthy
        self._secondary_healthy = secondary_healthy

    async def health_check(self, *, model: str, **_kwargs: object) -> AdapterHealthStatus:
        healthy = (
            self._primary_healthy
            if model == "qwen3:8b"
            else (self._secondary_healthy if model == "gemma4:e4b" else False)
        )
        return AdapterHealthStatus(
            healthy=healthy,
            provider="ollama",
            model=model,
            detail="ok" if healthy else "unreachable",
        )


def test_ready_returns_200_with_primary_or_fallback_when_db_ok() -> None:
    """AC-21: /ready reports 200 ready when DB succeeds even in deterministic fallback AI mode."""
    app = create_app(Settings(app_env="test"))
    app.state.db_session_factory = _make_session_factory()
    app.state.llm_adapter = _FakeAdapter(primary_healthy=False, secondary_healthy=False)

    client = TestClient(app)
    resp = client.get("/api/v1/ready")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "database": "ok",
        "model_adapter": "deterministic_fallback",
    }

    app.state.llm_adapter = _FakeAdapter(primary_healthy=True)
    resp2 = client.get("/ready")
    assert resp2.status_code == 200
    assert resp2.json() == {
        "status": "ready",
        "database": "ok",
        "model_adapter": "ollama_primary",
    }


def test_ready_returns_503_when_db_query_fails() -> None:
    """/ready fails closed (503) if PostgreSQL connectivity check errors."""
    app = create_app(Settings(app_env="test"))
    app.state.db_session_factory = _make_session_factory(fail_query=True)

    client = TestClient(app)
    resp = client.get("/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "database": "unavailable",
        "model_adapter": "unknown",
    }


def test_render_blueprint_and_cloudflare_proxy_configs_satisfy_security_invariants() -> None:
    """Verify Render Blueprint, Pages proxy Domain stripping, _headers CSP, and wrangler.toml."""
    render_text = (REPO_ROOT / "infra" / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: docker" in render_text
    assert "plan: free" in render_text
    assert "healthCheckPath: /ready" in render_text
    assert "ALLOW_CLOUD_INFERENCE" in render_text
    assert "SESSION_COOKIE_SECURE" in render_text
    assert "value: https" in render_text
    assert "EMAIL_API_URL" in render_text
    assert "EMBEDDING_BACKEND" in render_text
    assert "STT_BACKEND" in render_text

    dockerfile_text = (REPO_ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")
    assert "ffmpeg" in dockerfile_text
    assert "${PORT:-8000}" in dockerfile_text

    # Verify production Render env defaults boot create_app() cleanly without startup errors
    prod_settings = Settings(
        app_env="production",
        session_cookie_secure=True,
        allow_cloud_inference=False,
        kb_process_inline=True,
        speech_process_inline=True,
        embedding_backend="local",
        stt_backend="stub",
        email_transport="https",
        email_api_url="https://mail.convora.invalid/send",
        email_api_key="prod-test-mail-key-0123456789abcdef",
        email_from="noreply@convora.invalid",
        app_base_url="https://convora-web.pages.dev",
        allowed_origins="https://convora-web.pages.dev",
        database_url="postgresql+asyncpg://convora_app:pass@ep-demo.neon.tech/convora?sslmode=require&channel_binding=require",
        database_url_migrations="postgresql+asyncpg://owner:pass@ep-demo.neon.tech/convora?sslmode=require&channel_binding=require",
        secret_key="a" * 64,
        data_encryption_key="b" * 64,
    )
    prod_app = create_app(prod_settings)
    assert prod_app.openapi_url is None

    proxy_ts = (REPO_ROOT / "apps" / "web" / "functions" / "_proxy.ts").read_text(encoding="utf-8")
    assert "rewriteSetCookieForFirstParty" in proxy_ts
    assert "getSetCookie" in proxy_ts
    assert 'startsWith("domain=")' in proxy_ts
    assert "cdn-loop" in proxy_ts
    assert "cf-connecting-ip" in proxy_ts

    headers_cfg = (REPO_ROOT / "apps" / "web" / "public" / "_headers").read_text(encoding="utf-8")
    assert "Content-Security-Policy:" in headers_cfg
    assert "connect-src 'self'" in headers_cfg
    assert "X-Frame-Options: DENY" in headers_cfg

    wrangler = (REPO_ROOT / "apps" / "web" / "wrangler.toml").read_text(encoding="utf-8")
    assert 'name = "convora-ai-web"' in wrangler
    assert 'VITE_API_BASE_URL = "/api/v1"' in wrangler
    assert 'VITE_DEMO_MODE = "true"' in wrangler

    node_ver = (REPO_ROOT / "apps" / "web" / ".node-version").read_text(encoding="utf-8").strip()
    assert node_ver.startswith("22.")


def test_smoke_check_script_verifies_health_ready_and_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Smoke check script parses /health, /ready, and security headers accurately."""
    script_path = REPO_ROOT / "infra" / "scripts" / "smoke_check.py"
    spec = importlib.util.spec_from_file_location("convora_smoke_check", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["convora_smoke_check"] = module
    spec.loader.exec_module(module)

    def _mock_fetch(
        _base: str, path: str, _timeout: float
    ) -> tuple[int, dict[str, str], dict[str, object]]:
        if path == "/health":
            return (
                200,
                {"x-content-type-options": "nosniff", "x-frame-options": "DENY"},
                {"status": "ok"},
            )
        return (
            200,
            {"x-content-type-options": "nosniff", "x-frame-options": "DENY"},
            {"status": "ready", "database": "ok", "model_adapter": "deterministic_fallback"},
        )

    monkeypatch.setattr(module, "_fetch_json", _mock_fetch)
    res = module.verify_base_url("https://demo.convora.invalid")
    assert res.database == "ok"
    assert res.model_adapter == "deterministic_fallback"


def test_demo_seed_cli_lists_industries(capsys: pytest.CaptureFixture[str]) -> None:
    """Synthetic demo seed CLI enumerates Class A packs without touching external DB."""
    rc = seed_cli_main(["--list-industries"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert "car_showroom" in captured["class_a_packs"]
    assert "mobile_retail" in captured["class_a_packs"]
