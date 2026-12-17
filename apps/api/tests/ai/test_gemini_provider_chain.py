"""Phase 7 test suite for Gemini primary -> Gemini secondary -> Ollama -> fail-closed 503 chain."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.ai.adapters import (
    GeminiLLMAdapter,
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMGenerateResult,
    OllamaHttpLLMAdapter,
    apply_provider_model_precedence,
)
from app.ai.adapters.repository import ModelConfigRecord, StaticModelConfigRepository
from app.ai.router import (
    AIProviderUnavailableError,
    CircuitBreaker,
    InMemoryAiUsageRepository,
    ModelRouter,
)
from app.config import Settings
from app.deps import get_app_settings
from app.errors import ProblemError
from app.main import create_app
from tests.ai.test_cnv037_assistant import _seed_kb_chunk
from tests.auth.conftest import AuthTestHarness
from tests.conversations.test_cnv028_analysis import (
    _register_and_login,
    _seed_conversation_with_segments,
)
from tests.speech.test_cnv026_speech_pipeline import _csrf

_FAKE_GEMINI_KEY = "AIzaSy-FAKE-TEST-KEY-DO-NOT-LEAK"


def _gemini_settings(
    *,
    primary: str = "gemini-3.8-flash",
    secondary: str = "gemini-3.5-flash-lite",
    ollama_enabled: bool = True,
    ollama_base_url: str = "http://127.0.0.1:11434",
    ollama_model: str = "qwen3:8b",
    allow_cloud: bool = True,
    api_key: str | None = _FAKE_GEMINI_KEY,
    database_url: str = "",
) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        allow_cloud_inference=allow_cloud,
        llm_provider="gemini",
        gemini_api_base_url="https://generativelanguage.googleapis.com",
        gemini_api_key=SecretStr(api_key) if api_key is not None else None,
        gemini_primary_model=primary,
        gemini_secondary_model=secondary,
        ollama_enabled=ollama_enabled,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        database_url=database_url,
    )


def _gemini_interaction_ok(model: str, payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": f"int-{uuid.uuid4().hex[:8]}",
            "model": model,
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": json.dumps(payload)}],
                }
            ],
            "usage": {"total_input_tokens": 25, "total_output_tokens": 18},
        },
    )


def _ollama_chat_ok(model: str, payload: dict[str, Any]) -> httpx.Response:
    ndjson = (
        json.dumps(
            {
                "model": model,
                "digest": "sha256:ollama-test",
                "message": {"role": "assistant", "content": json.dumps(payload)},
                "done": True,
                "prompt_eval_count": 20,
                "eval_count": 15,
            }
        )
        + "\n"
    )
    return httpx.Response(200, text=ndjson, headers={"content-type": "application/x-ndjson"})


@pytest.mark.anyio
async def test_01_primary_gemini_success() -> None:
    """1. Primary Gemini succeeds via /v1/interactions with x-goog-api-key and no temperature."""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/interactions"
        assert request.headers["x-goog-api-key"] == _FAKE_GEMINI_KEY
        body = json.loads(request.content.decode("utf-8"))
        seen.append(body)
        return _gemini_interaction_ok(body["model"], {"answer": "gemini primary ok"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        usage = InMemoryAiUsageRepository()
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=adapter,
            secondary_adapter=adapter,
            usage_repo=usage,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="You are helpful.",
            user_prompt="Summarize coverage.",
            response_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
        )
        assert res.tier == "primary"
        assert res.provider == "gemini"
        assert res.model_name == "gemini-3.8-flash"
        assert res.status == "succeeded"
        assert res.payload == {"answer": "gemini primary ok"}
        assert len(seen) == 1
        assert seen[0]["store"] is False
        assert "temperature" not in seen[0]
        assert seen[0]["response_format"]["mime_type"] == "application/json"
        assert usage.logs[-1].status == "succeeded"


@pytest.mark.anyio
async def test_02_primary_quota_429_failover_to_secondary() -> None:
    """2. Primary HTTP 429 skips transient retry and tries secondary Gemini immediately."""
    models_called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = str(body["model"])
        models_called.append(model)
        if model == "gemini-3.8-flash":
            return httpx.Response(
                429,
                json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota"}},
            )
        return _gemini_interaction_ok(model, {"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=adapter,
            secondary_adapter=adapter,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="conversation_analysis",
            system_prompt="s",
            user_prompt="u",
            response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )
        assert res.tier == "secondary"
        assert res.provider == "gemini"
        assert res.model_name == "gemini-3.5-flash-lite"
        assert models_called == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


@pytest.mark.anyio
async def test_03_primary_transient_503_bounded_retry_then_secondary() -> None:
    """3. Primary HTTP 503 runs bounded single retry then falls back to secondary Gemini."""
    models_called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = str(body["model"])
        models_called.append(model)
        if model == "gemini-3.8-flash":
            return httpx.Response(
                503,
                json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Overloaded"}},
            )
        return _gemini_interaction_ok(model, {"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=adapter,
            secondary_adapter=adapter,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="s",
            user_prompt="u",
            response_schema={"type": "object", "properties": {"source": {"type": "string"}}},
        )
        assert res.tier == "secondary"
        assert res.model_name == "gemini-3.5-flash-lite"
        assert models_called == [
            "gemini-3.8-flash",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
        ]


@pytest.mark.anyio
async def test_04_both_gemini_exhausted_failover_to_ollama() -> None:
    """4. Both Gemini models fail -> Ollama final provider succeeds (skipped when disabled)."""
    gemini_models: list[str] = []
    ollama_models: list[str] = []

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        gemini_models.append(str(body["model"]))
        return httpx.Response(
            429,
            json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Exhausted"}},
        )

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        ollama_models.append(str(body["model"]))
        return _ollama_chat_ok(str(body["model"]), {"source": "ollama"})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler)) as gem_client,
        httpx.AsyncClient(transport=httpx.MockTransport(ollama_handler)) as oll_client,
    ):
        gem_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=gem_client,
        )
        oll_adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434",
            client=oll_client,
        )

        # Ollama enabled -> fails over cleanly after Gemini secondary
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=True, ollama_model="qwen3:8b"),
            primary_adapter=gem_adapter,
            secondary_adapter=gem_adapter,
            ollama_adapter=oll_adapter,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="s",
            user_prompt="u",
            response_schema={"type": "object", "properties": {"source": {"type": "string"}}},
        )
        assert res.provider == "ollama"
        assert res.model_name == "qwen3:8b"
        assert res.payload == {"source": "ollama"}
        assert gemini_models == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
        assert ollama_models == ["qwen3:8b"]

        # Ollama disabled -> fails closed 503 without calling Ollama
        ollama_models.clear()
        router_no_ollama = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False, ollama_model="qwen3:8b"),
            primary_adapter=gem_adapter,
            secondary_adapter=gem_adapter,
            ollama_adapter=oll_adapter,
        )
        with pytest.raises(AIProviderUnavailableError):
            await router_no_ollama.execute(
                org_id=uuid.uuid4(),
                actor_user_id=None,
                task_type="rag_answer",
                system_prompt="s",
                user_prompt="u",
            )
        assert ollama_models == []


def test_05_and_09_all_providers_unavailable_no_fabricated_output(
    auth_harness: AuthTestHarness,
) -> None:
    """5 & 9. All providers offline -> HTTP 503 everywhere + honest /ai/health unavailable."""
    client, csrf, uid, org_id = _register_and_login(
        auth_harness, email="failclosed@example.com", org_name="Fail Closed Org"
    )
    headers = _csrf(csrf)
    _seed_kb_chunk(
        auth_harness,
        org_id=org_id,
        user_id=uid,
        content="Return Policy: 30-day warranty refunds supported.",
    )
    conv_id = _seed_conversation_with_segments(
        auth_harness,
        client=client,
        headers=headers,
        org_id=org_id,
        texts=["Customer asks for refund policy and product recommendation."],
    )

    def down_gemini(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Down"}},
        )

    app = client.app
    assert isinstance(app, FastAPI)
    gem_client = httpx.AsyncClient(transport=httpx.MockTransport(down_gemini))
    gem_adapter = GeminiLLMAdapter(
        api_key=_FAKE_GEMINI_KEY,
        allow_cloud_inference=True,
        resolve_dns=False,
        client=gem_client,
    )
    cfg = _gemini_settings(ollama_enabled=False)
    app.state.model_router = ModelRouter(
        settings=cfg,
        primary_adapter=gem_adapter,
        secondary_adapter=gem_adapter,
        config_repo=StaticModelConfigRepository(settings=cfg),
        usage_repo=auth_harness.ai_usage_repo,
    )
    app.state.llm_adapter = gem_adapter
    app.dependency_overrides[get_app_settings] = lambda: cfg
    try:
        r_asst = client.post(
            "/api/v1/assistant/ask",
            headers=headers,
            json={"question": "What is the refund warranty policy?"},
        )
        assert r_asst.status_code == 503, r_asst.text
        assert "ai/provider-unavailable" in r_asst.json()["type"]

        r_ana = client.post(f"/api/v1/conversations/{conv_id}/analyze", headers=headers)
        assert r_ana.status_code == 503, r_ana.text
        assert "ai/provider-unavailable" in r_ana.json()["type"]
        assert client.get(f"/api/v1/conversations/{conv_id}").json()["analysis"] is None

        r_cop = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert r_cop.status_code == 503, r_cop.text
        assert "ai/provider-unavailable" in r_cop.json()["type"]

        r_health = client.get("/api/v1/ai/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "unavailable"
        assert r_health.json()["fallback_active"] is False
    finally:
        app.state.model_router = None
        app.state.llm_adapter = None
        app.dependency_overrides.pop(get_app_settings, None)


@pytest.mark.anyio
async def test_06_invalid_api_key_skips_secondary_gemini_and_tries_ollama() -> None:
    """6. HTTP 401/403 blocks same Gemini credentials immediately without wasting secondary call."""
    gem_models: list[str] = []
    oll_models: list[str] = []

    def auth_err_gemini(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        gem_models.append(str(body["model"]))
        return httpx.Response(
            401,
            json={"error": {"code": 401, "status": "UNAUTHENTICATED", "message": "Bad key"}},
        )

    def ok_ollama(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        oll_models.append(str(body["model"]))
        return _ollama_chat_ok(str(body["model"]), {"recovered_by": "ollama"})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(auth_err_gemini)) as gem_c,
        httpx.AsyncClient(transport=httpx.MockTransport(ok_ollama)) as oll_c,
    ):
        gem_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=gem_c,
        )
        oll_adapter = OllamaHttpLLMAdapter(base_url="http://127.0.0.1:11434", client=oll_c)
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=True, ollama_model="qwen3:8b"),
            primary_adapter=gem_adapter,
            secondary_adapter=gem_adapter,
            ollama_adapter=oll_adapter,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="s",
            user_prompt="u",
            response_schema={"type": "object", "properties": {"source": {"type": "string"}}},
        )
        assert res.provider == "ollama"
        assert gem_models == ["gemini-3.8-flash"]
        assert oll_models == ["qwen3:8b"]


@pytest.mark.anyio
async def test_07_invalid_input_400_fails_fast_without_provider_cascade() -> None:
    """7. HTTP 400 InvalidRequest fails immediately (HTTP 400) without retrying fallback tiers."""
    calls: list[str] = []

    def bad_req_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(str(body["model"]))
        return httpx.Response(
            400,
            json={"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Bad schema"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_req_handler)) as gem_c:
        gem_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=gem_c,
        )
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=gem_adapter,
            secondary_adapter=gem_adapter,
        )
        with pytest.raises(ProblemError) as exc_info:
            await router.execute(
                org_id=uuid.uuid4(),
                actor_user_id=None,
                task_type="rag_answer",
                system_prompt="s",
                user_prompt="u",
            )
        assert exc_info.value.status == 400
        assert calls == ["gemini-3.8-flash"]


@pytest.mark.anyio
async def test_08_timeout_handling_triggers_bounded_retry_then_secondary() -> None:
    """8. ReadTimeout raises LLMTimeoutError, bounded-retries primary once, then calls secondary."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = str(body["model"])
        seen.append(model)
        if model == "gemini-3.8-flash":
            raise httpx.ReadTimeout("Simulated Gemini read timeout")
        return _gemini_interaction_ok(model, {"timed_out_primary": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=adapter,
            secondary_adapter=adapter,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="s",
            user_prompt="u",
            response_schema={"type": "object", "properties": {"source": {"type": "string"}}},
        )
        assert res.tier == "secondary"
        assert seen == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]


def test_09_ready_reports_gemini_primary_secondary_ollama_and_unavailable() -> None:
    """9. /ready probes zero-token /v1/models and reports accurate tier names."""

    class _FakeDb:
        async def __aenter__(self) -> _FakeDb:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, _stmt: object) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    def make_handler(ok_models: set[str]) -> Callable[[httpx.Request], httpx.Response]:
        def _h(request: httpx.Request) -> httpx.Response:
            if any(request.url.path.endswith(f"/models/{m}") for m in ok_models):
                return httpx.Response(200, json={"name": request.url.path})
            return httpx.Response(404, json={"error": {"code": 404, "message": "Not found"}})

        return _h

    cfg = _gemini_settings(ollama_enabled=False)
    app = create_app(settings=cfg)
    with TestClient(app) as tc:
        app.state.db_session_factory = lambda: _FakeDb()

        # Primary available -> gemini_primary
        app.state.llm_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.AsyncClient(
                transport=httpx.MockTransport(make_handler({"gemini-3.8-flash"}))
            ),
        )
        assert tc.get("/ready").json()["model_adapter"] == "gemini_primary"

        # Primary down, secondary up -> gemini_secondary
        app.state.llm_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.AsyncClient(
                transport=httpx.MockTransport(make_handler({"gemini-3.5-flash-lite"}))
            ),
        )
        assert tc.get("/ready").json()["model_adapter"] == "gemini_secondary"

        # Both Gemini down, Ollama up -> ollama_fallback
        app.state.llm_adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.AsyncClient(transport=httpx.MockTransport(make_handler(set()))),
        )
        cfg_with_oll = _gemini_settings(ollama_enabled=True, ollama_model="qwen3:8b")
        app2 = create_app(settings=cfg_with_oll)
        with TestClient(app2) as tc2:
            app2.state.db_session_factory = lambda: _FakeDb()
            app2.state.llm_adapter = app.state.llm_adapter
            app2.state.ollama_fallback_adapter = OllamaHttpLLMAdapter(
                base_url="http://127.0.0.1:11434",
                client=httpx.AsyncClient(
                    transport=httpx.MockTransport(
                        lambda _r: httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
                    )
                ),
            )
            assert tc2.get("/ready").json()["model_adapter"] == "ollama_fallback"


@pytest.mark.anyio
async def test_10_no_secret_or_prompt_leakage_in_logs(caplog: Any) -> None:
    """10. Secret keys and sensitive customer prompts never appear in logs or exceptions."""
    caplog.set_level(logging.DEBUG)
    prompt_secret = "SENSITIVE_CUSTOMER_SSN_999_DO_NOT_LOG"

    def err_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            text=f"Key {_FAKE_GEMINI_KEY} denied while reading {prompt_secret}",
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as client:
        adapter = GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=_gemini_settings(ollama_enabled=False),
            primary_adapter=adapter,
            secondary_adapter=adapter,
            circuit_breaker=CircuitBreaker(),
        )
        with pytest.raises(AIProviderUnavailableError) as exc:
            await router.execute(
                org_id=uuid.uuid4(),
                actor_user_id=None,
                task_type="rag_answer",
                system_prompt=prompt_secret,
                user_prompt=prompt_secret,
            )
        assert _FAKE_GEMINI_KEY not in exc.value.detail
        assert prompt_secret not in exc.value.detail
        all_logs = "\n".join(r.getMessage() for r in caplog.records)
        assert _FAKE_GEMINI_KEY not in all_logs
        assert prompt_secret not in all_logs


def test_11_tenant_isolation_and_rbac_preserved(auth_harness: AuthTestHarness) -> None:
    """11. Tenant isolation (404) & RBAC stay enforced with Gemini provider chain."""
    client_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness, email="gem-tenant-a@example.com", org_name="Gem Org A"
    )
    conv_a = _seed_conversation_with_segments(
        auth_harness,
        client=client_a,
        headers=_csrf(csrf_a),
        org_id=org_a,
        texts=["Customer asked about SUV lease."],
    )
    client_b, csrf_b, _, _ = _register_and_login(
        auth_harness, email="gem-tenant-b@example.com", org_name="Gem Org B"
    )
    ana_b = client_b.post(f"/api/v1/conversations/{conv_a}/analyze", headers=_csrf(csrf_b))
    assert ana_b.status_code == 404
    assert client_b.get(f"/api/v1/conversations/{conv_a}/suggestions").status_code == 404


def test_12_gemini_config_precedence_and_ssrf_validation() -> None:
    """12. Settings precedence overrides Ollama models cleanly and blocks unsafe Gemini URLs."""
    rec = ModelConfigRecord(
        id=uuid.uuid4(),
        task_type="rag_answer",
        primary_model="qwen3:8b",
        primary_digest="",
        secondary_model="gemma4:e4b",
        secondary_digest="",
        fallback_model="phi3:mini",
        num_ctx=16384,
        connect_timeout_seconds=4.0,
        first_token_timeout_seconds=15.0,
        total_timeout_seconds=50.0,
        is_active=True,
    )
    cfg = _gemini_settings(
        primary="gemini-3.8-flash",
        secondary="gemini-3.5-flash-lite",
        ollama_enabled=True,
        ollama_model="llama3.2:3b",
    )
    resolved = apply_provider_model_precedence(rec, cfg)
    assert resolved.primary_model == "gemini-3.8-flash"
    assert resolved.secondary_model == "gemini-3.5-flash-lite"
    assert resolved.fallback_model == "llama3.2:3b"
    assert resolved.num_ctx == 16384
    assert resolved.total_timeout_seconds == 50.0

    with pytest.raises(LLMConfigurationError):
        GeminiLLMAdapter(
            api_key=_FAKE_GEMINI_KEY,
            base_url="http://127.0.0.1:8080",
            allow_cloud_inference=True,
            resolve_dns=False,
        )


@pytest.mark.anyio
async def test_13_sales_copilot_timeout_budget_and_stalled_primary_failover() -> None:
    """13. Per-attempt cap & overall deadline avoid stalled primary eating proxy budget."""
    import app.ai.router as router_mod

    seen_calls: list[tuple[str, float]] = []
    clock_now = [100.0]

    class _StalledPrimaryAdapter:
        provider_name = "gemini"

        async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
            seen_calls.append((request.model, request.total_timeout_seconds))
            if request.model == "gemini-3.8-flash":
                # Simulate an actual 18s primary stall (not an instant 0ms socket blip)
                clock_now[0] += 18.0
                from app.ai.adapters.base import LLMTimeoutError

                raise LLMTimeoutError("Simulated sustained primary hang")
            clock_now[0] += 1.5
            return LLMGenerateResult(
                text=json.dumps({"ok": True}),
                model=request.model,
                provider="gemini",
                digest="sha256:sec",
                prompt_tokens=20,
                completion_tokens=10,
                latency_ms=1500,
                parsed_json={"ok": True},
            )

        async def health_check(self, **kwargs: Any) -> Any:
            return {"healthy": True}

    orig_monotonic = router_mod.time.monotonic
    router_mod.time.monotonic = lambda: clock_now[0]
    try:
        cfg = _gemini_settings(ollama_enabled=False)
        cfg.llm_overall_timeout_seconds = 42.0
        static_repo = StaticModelConfigRepository(settings=cfg)
        static_repo.set_config(
            ModelConfigRecord(
                id=uuid.uuid4(),
                task_type="sales_suggestions",
                primary_model="qwen3:8b",
                primary_digest="",
                secondary_model="gemma4:e4b",
                secondary_digest="",
                fallback_model="phi3:mini",
                num_ctx=8192,
                connect_timeout_seconds=3.0,
                first_token_timeout_seconds=20.0,
                total_timeout_seconds=30.0,
                is_active=True,
            )
        )
        adapter = _StalledPrimaryAdapter()
        router = ModelRouter(
            settings=cfg,
            primary_adapter=adapter,  # type: ignore[arg-type]
            secondary_adapter=adapter,  # type: ignore[arg-type]
            config_repo=static_repo,
        )
        res = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="sales_suggestions",
            system_prompt="s",
            user_prompt="u",
        )
        assert res.tier == "secondary"
        assert res.model_name == "gemini-3.5-flash-lite"
        # Primary was capped below 20s and skipped retrying the hung primary model
        assert seen_calls[0][0] == "gemini-3.8-flash"
        assert seen_calls[0][1] <= 19.0
        assert [c[0] for c in seen_calls] == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
        assert clock_now[0] - 100.0 < 25.0
    finally:
        router_mod.time.monotonic = orig_monotonic


def test_14_embedding_auto_uses_local_when_ollama_disabled() -> None:
    """14. Cloud env with OLLAMA_ENABLED=false avoids futile localhost:11434 embed calls."""
    from app.knowledge.retrieval import (
        LocalDeterministicEmbeddingAdapter,
        OllamaEmbeddingAdapter,
        build_embedding_adapter,
    )

    cloud_no_ollama = Settings(
        _env_file=None,
        app_env="production",
        secret_key="a" * 32,
        data_encryption_key="b" * 32,
        embedding_backend="auto",
        ollama_enabled=False,
        ollama_base_url="http://127.0.0.1:11434",
    )
    assert isinstance(
        build_embedding_adapter(cloud_no_ollama), LocalDeterministicEmbeddingAdapter
    )

    explicit_ollama = Settings(
        _env_file=None,
        app_env="production",
        secret_key="a" * 32,
        data_encryption_key="b" * 32,
        embedding_backend="ollama",
        ollama_enabled=False,
        ollama_base_url="http://127.0.0.1:11434",
    )
    assert isinstance(build_embedding_adapter(explicit_ollama), OllamaEmbeddingAdapter)
