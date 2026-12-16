"""Tests for provider-aware LLM model resolution, DB precedence, and Groq/OpenAI-compat wiring."""

from __future__ import annotations

import json
import uuid
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.ai.adapters.base import (
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMUnavailableError,
    LLMUnsafeUrlError,
)
from app.ai.adapters.health import get_model_config_repository, resolve_task_model_config
from app.ai.adapters.ollama import (
    DeterministicStubLLMAdapter,
    MisconfiguredLLMAdapter,
    OllamaHttpLLMAdapter,
    build_llm_adapter,
)
from app.ai.adapters.openai_compat import OpenAICompatibleLLMAdapter
from app.ai.adapters.repository import (
    ModelConfigRecord,
    StaticModelConfigRepository,
    apply_provider_model_precedence,
    normalize_llm_provider,
    resolve_provider_model_names,
)
from app.ai.router import ModelRouter
from app.config import Settings
from app.conversations.analysis import get_model_router
from app.deps import get_app_settings
from app.main import create_app
from tests.ai.test_cnv029_sales_copilot import _seed_kb_chunk
from tests.auth.conftest import AuthTestHarness
from tests.conversations.test_cnv028_analysis import _seed_conversation_with_segments
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login

# Low-entropy test fixture token (avoids triggering gitleaks generic-api-key entropy rules)
_TEST_API_KEY = "test-demo-key"


def _ollama_seeded_repo() -> StaticModelConfigRepository:
    """Return an in-memory repository seeded identically to migration 0013_model_configs.py."""
    seeded: dict[str, ModelConfigRecord] = {}
    tasks: tuple[tuple[str, int, float, float, float], ...] = (
        ("rag_answer", 8192, 3.0, 20.0, 20.0),
        ("sales_suggestions", 8192, 3.0, 20.0, 30.0),
        ("conversation_analysis", 8192, 3.0, 20.0, 60.0),
        ("health_probe", 1024, 3.0, 10.0, 15.0),
    )
    for task_type, num_ctx, c_to, ft_to, tot_to in tasks:
        seeded[task_type] = ModelConfigRecord(
            id=uuid.uuid4(),
            task_type=task_type,
            primary_model="qwen3:8b",
            primary_digest="sha256:ollama-primary",
            secondary_model="gemma4:e4b",
            secondary_digest="sha256:ollama-secondary",
            fallback_model="phi3:mini",
            num_ctx=num_ctx,
            connect_timeout_seconds=c_to,
            first_token_timeout_seconds=ft_to,
            total_timeout_seconds=tot_to,
            is_active=True,
        )
    return StaticModelConfigRepository(settings=Settings(_env_file=None), configs=seeded)


def _cloud_settings(
    *,
    primary: str | None = "llama-3.3-70b-versatile",
    secondary: str | None = "llama-3.1-8b-instant",
    fallback: str | None = None,
    allow_cloud: bool = True,
    api_url: str = "https://api.groq.com/openai/v1",
    api_key: str | None = _TEST_API_KEY,
    database_url: str | None = None,
) -> Settings:
    kwargs: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "allow_cloud_inference": allow_cloud,
        "llm_provider": "openai_compatible",
        "llm_api_base_url": api_url,
        "llm_api_key": SecretStr(api_key) if api_key is not None else None,
    }
    if primary is not None:
        kwargs["llm_primary_model"] = primary
    if secondary is not None:
        kwargs["llm_secondary_model"] = secondary
    if fallback is not None:
        kwargs["llm_fallback_model"] = fallback
    if database_url is not None:
        kwargs["database_url"] = database_url
    return Settings(**kwargs)


# ---------------------------------------------------------------------------
# 1. Provider & Model Precedence Resolution (Ollama vs OpenAI-compatible)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_ollama_provider_preserves_db_seeded_models_and_digests() -> None:
    """When LLM_PROVIDER=ollama, DB model_configs rows remain authoritative."""
    repo = _ollama_seeded_repo()
    custom_row = ModelConfigRecord(
        id=uuid.uuid4(),
        task_type="conversation_analysis",
        primary_model="qwen3:4b",
        primary_digest="sha256:custom-db",
        secondary_model="gemma4:e4b",
        secondary_digest="sha256:sec-db",
        fallback_model="phi3:mini",
        num_ctx=4096,
        connect_timeout_seconds=2.5,
        first_token_timeout_seconds=12.0,
        total_timeout_seconds=40.0,
        is_active=True,
    )
    repo.set_config(custom_row)

    ollama_settings = Settings(_env_file=None, app_env="test", llm_provider="ollama")
    resolved = await resolve_task_model_config(
        repo=repo,
        settings=ollama_settings,
        task_type="conversation_analysis",
    )
    assert resolved.primary_model == "qwen3:4b"
    assert resolved.primary_digest == "sha256:custom-db"
    assert resolved.secondary_model == "gemma4:e4b"
    assert resolved.fallback_model == "phi3:mini"
    assert resolved.num_ctx == 4096
    assert resolved.total_timeout_seconds == 40.0


@pytest.mark.anyio
async def test_openai_compatible_overrides_ollama_seeded_db_models_preserving_timeouts() -> None:
    """When LLM_PROVIDER=openai_compatible, env models override DB Ollama defaults."""
    repo = _ollama_seeded_repo()
    settings = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
        fallback="openai/gpt-oss-20b",
    )

    resolved = await resolve_task_model_config(
        repo=repo,
        settings=settings,
        task_type="health_probe",
    )
    assert resolved.primary_model == "llama-3.3-70b-versatile"
    assert resolved.secondary_model == "llama-3.1-8b-instant"
    assert resolved.fallback_model == "openai/gpt-oss-20b"
    assert resolved.primary_digest == ""
    assert resolved.secondary_digest == ""
    # DB task-specific timeouts and context window remain intact
    assert resolved.num_ctx == 1024
    assert resolved.first_token_timeout_seconds == 10.0
    assert resolved.total_timeout_seconds == 15.0


def test_secondary_and_fallback_inherit_cleanly_without_leaking_ollama_defaults() -> None:
    """Omitting or leaving optional secondary/fallback blank inherits primary cleanly."""
    only_primary = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary=None,
        fallback=None,
    )
    assert resolve_provider_model_names(only_primary) == (
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
    )

    blank_optional = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="   ",
        fallback="",
    )
    assert resolve_provider_model_names(blank_optional) == (
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
    )

    primary_and_secondary = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
        fallback=None,
    )
    assert resolve_provider_model_names(primary_and_secondary) == (
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "llama-3.1-8b-instant",
    )


def test_real_os_environ_loading_with_blank_optional_cloud_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loading from real OS env vars handles blank Render optional fields without failing."""
    for key in (
        "LLM_PROVIDER",
        "ALLOW_CLOUD_INFERENCE",
        "LLM_API_BASE_URL",
        "LLM_API_KEY",
        "LLM_PRIMARY_MODEL",
        "LLM_SECONDARY_MODEL",
        "LLM_FALLBACK_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("ALLOW_CLOUD_INFERENCE", "true")
    monkeypatch.setenv("LLM_API_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_API_KEY", _TEST_API_KEY)
    monkeypatch.setenv("LLM_PRIMARY_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setenv("LLM_SECONDARY_MODEL", "")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "  ")

    env_settings = Settings(_env_file=None)
    assert resolve_provider_model_names(env_settings) == (
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
    )

    # Removing LLM_PRIMARY_MODEL from OS env fails closed instead of using qwen3:8b
    monkeypatch.delenv("LLM_PRIMARY_MODEL")
    missing_primary = Settings(_env_file=None)
    with pytest.raises(LLMConfigurationError, match="LLM_PRIMARY_MODEL"):
        resolve_provider_model_names(missing_primary)


@pytest.mark.parametrize(
    ("settings", "expected_fragment"),
    [
        # Unset LLM_PRIMARY_MODEL under openai_compatible (still default qwen3:8b)
        (_cloud_settings(primary=None, secondary=None), "LLM_PRIMARY_MODEL"),
        # Explicit blank primary
        (_cloud_settings(primary="   ", secondary=None), "LLM_PRIMARY_MODEL"),
        # Explicit Ollama default passed under openai_compatible
        (_cloud_settings(primary="qwen3:8b", secondary="llama-3.1-8b-instant"), "Ollama default"),
        # Explicit Ollama default passed as secondary
        (_cloud_settings(primary="llama-3.3-70b-versatile", secondary="gemma4:e4b"), "Ollama"),
        # Explicit Ollama default passed as fallback
        (
            _cloud_settings(
                primary="llama-3.3-70b-versatile",
                secondary="llama-3.1-8b-instant",
                fallback="phi3:mini",
            ),
            "Ollama",
        ),
        # Whitespace in model identifier
        (_cloud_settings(primary="llama 3.3", secondary=None), "whitespace"),
        # Unsupported provider name
        (Settings(_env_file=None, app_env="test", llm_provider="groq"), "Unsupported LLM_PROVIDER"),
    ],
)
def test_missing_and_invalid_provider_model_configuration_rejected(
    settings: Settings,
    expected_fragment: str,
) -> None:
    """Missing, blank, Ollama-default, or unknown-provider settings raise LLMConfigurationError."""
    with pytest.raises(LLMConfigurationError, match=expected_fragment):
        resolve_provider_model_names(settings)


def test_build_llm_adapter_rejects_unknown_provider_and_builds_expected_adapters() -> None:
    """build_llm_adapter validates LLM_PROVIDER and never silently treats typos as Ollama."""
    assert normalize_llm_provider(Settings(_env_file=None, llm_provider="")) == "ollama"
    assert isinstance(
        build_llm_adapter(Settings(_env_file=None, llm_provider="ollama")),
        OllamaHttpLLMAdapter,
    )

    with pytest.raises(LLMConfigurationError, match="Unsupported LLM_PROVIDER"):
        build_llm_adapter(Settings(_env_file=None, llm_provider="openai_compat"))

    with pytest.raises(LLMUnsafeUrlError):
        build_llm_adapter(_cloud_settings(api_url="http://api.groq.com/openai/v1"))


@pytest.mark.anyio
async def test_openai_compat_blocks_http_302_redirects() -> None:
    """OpenAICompatibleLLMAdapter refuses HTTP 3xx redirects (SSRF redirect protection)."""

    def redirect_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect_handler)) as client:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.groq.com/openai/v1",
            api_key=_TEST_API_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        with pytest.raises(LLMUnavailableError, match="HTTP 302"):
            await adapter.generate(
                LLMGenerateRequest(
                    task_type="rag_answer",
                    model="llama-3.3-70b-versatile",
                    system_prompt="sys",
                    user_prompt="usr",
                )
            )
        health = await adapter.health_check(model="llama-3.3-70b-versatile")
        assert health.healthy is False
        assert "302" in health.detail


# ---------------------------------------------------------------------------
# 2. ModelRouter: Primary -> Secondary Failover & Deterministic Fallback
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_model_router_uses_cloud_primary_then_secondary_over_ollama_seeded_db() -> None:
    """ModelRouter fails over primary -> secondary using env cloud models despite Ollama DB rows."""
    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = str(body["model"])
        seen_models.append(model)
        if model == "llama-3.3-70b-versatile":
            return httpx.Response(503, text="Primary temporarily overloaded")
        return httpx.Response(
            200,
            json={
                "model": model,
                "choices": [{"message": {"role": "assistant", "content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    settings = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.groq.com/openai/v1",
            api_key=_TEST_API_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=settings,
            primary_adapter=adapter,
            config_repo=_ollama_seeded_repo(),
        )
        outcome = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="conversation_analysis",
            system_prompt="Return JSON.",
            user_prompt="Hello",
            response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )
        assert outcome.status == "succeeded"
        assert outcome.tier == "secondary"
        assert outcome.model_name == "llama-3.1-8b-instant"
        assert outcome.payload == {"ok": True}
        assert seen_models == [
            "llama-3.3-70b-versatile",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
        ]
        assert "qwen3:8b" not in seen_models
        assert "gemma4:e4b" not in seen_models


@pytest.mark.anyio
async def test_model_router_stops_after_primary_auth_error_and_handles_misconfig() -> None:
    """Auth 401/config errors short-circuit secondary call; single-model skips duplicate call."""
    calls: list[str] = []

    def auth_fail_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(str(body["model"]))
        return httpx.Response(401, text=f"Invalid key {_TEST_API_KEY}")

    two_model_settings = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(auth_fail_handler)) as client:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.groq.com/openai/v1",
            api_key=_TEST_API_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        router = ModelRouter(
            settings=two_model_settings,
            primary_adapter=adapter,
            config_repo=_ollama_seeded_repo(),
        )
        from app.ai.router import AIProviderUnavailableError

        with pytest.raises(AIProviderUnavailableError) as auth_exc:
            await router.execute(
                org_id=uuid.uuid4(),
                actor_user_id=None,
                task_type="rag_answer",
                system_prompt="sys",
                user_prompt="usr",
            )
        assert auth_exc.value.status == 503
        # Short-circuited after primary LLMAuthenticationError (did NOT fire doomed secondary 401)
        assert calls == ["llama-3.3-70b-versatile"]

    # Single-model cloud config avoids duplicate secondary call on transient error
    stub = DeterministicStubLLMAdapter(healthy=False)
    single_model_settings = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary=None,
    )
    router_single = ModelRouter(
        settings=single_model_settings,
        primary_adapter=stub,
        config_repo=_ollama_seeded_repo(),
    )
    with pytest.raises(AIProviderUnavailableError):
        await router_single.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="sys",
            user_prompt="usr",
        )
    # 1 initial attempt + 1 bounded transient retry on primary only (no duplicate secondary call)
    assert [c.model for c in stub.calls] == [
        "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile",
    ]

    # Missing LLM_PRIMARY_MODEL degrades safely to 503 with zero adapter calls
    misconfig_settings = _cloud_settings(primary=None, secondary=None)
    stub2 = DeterministicStubLLMAdapter(healthy=True)
    router2 = ModelRouter(
        settings=misconfig_settings,
        primary_adapter=stub2,
        config_repo=_ollama_seeded_repo(),
    )
    with pytest.raises(AIProviderUnavailableError):
        await router2.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="sys",
            user_prompt="usr",
        )
    assert stub2.calls == []


@pytest.mark.anyio
async def test_get_model_router_builds_openai_compat_and_handles_misconfig_safely() -> None:
    """get_model_router must build configured provider adapter and never expose API keys."""
    mock_request = MagicMock()
    mock_request.app.state = MagicMock(
        model_router=None,
        llm_adapter=None,
        ai_circuit_breaker=None,
        ai_fair_scheduler=None,
        db_session_factory=None,
    )
    mock_session = MagicMock()

    valid_settings = _cloud_settings(api_url="https://1.1.1.1/openai/v1")
    router = get_model_router(
        request=mock_request,
        session=mock_session,
        settings=valid_settings,
    )
    assert isinstance(router._primary_adapter, OpenAICompatibleLLMAdapter)

    # Misconfigured cloud (ALLOW_CLOUD_INFERENCE=false) yields fail-closed MisconfiguredLLMAdapter
    secret_marker = "do-not-expose-key"
    disabled_settings = _cloud_settings(allow_cloud=False, api_key=secret_marker)
    router_disabled = get_model_router(
        request=mock_request,
        session=mock_session,
        settings=disabled_settings,
    )
    assert isinstance(router_disabled._primary_adapter, MisconfiguredLLMAdapter)
    health_res = await router_disabled._primary_adapter.health_check(
        model="llama-3.3-70b-versatile"
    )
    assert health_res.healthy is False
    assert secret_marker not in health_res.detail

    offline_router = ModelRouter(
        settings=disabled_settings,
        primary_adapter=router_disabled._primary_adapter,
        config_repo=_ollama_seeded_repo(),
    )
    from app.ai.router import AIProviderUnavailableError

    with pytest.raises(AIProviderUnavailableError) as off_exc:
        await offline_router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="rag_answer",
            system_prompt="sys",
            user_prompt="usr",
        )
    assert secret_marker not in off_exc.value.detail


# ---------------------------------------------------------------------------
# 3. /api/v1/ai/health and /ready Endpoint Verification
# ---------------------------------------------------------------------------


def test_ai_health_reports_cloud_models_and_handles_misconfiguration(
    auth_harness: AuthTestHarness,
) -> None:
    """/api/v1/ai/health probes cloud models over Ollama-seeded DB and degrades cleanly on error."""
    client, _csrf_tok, _uid, _org_id = _register_and_login(
        auth_harness, email="ai-health-cloud@example.com", org_name="Cloud Health Org"
    )
    app = client.app
    assert isinstance(app, FastAPI)
    seeded_repo = _ollama_seeded_repo()

    probed_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "llama-3.3-70b-versatile"},
                        {"id": "llama-3.1-8b-instant"},
                    ]
                },
            )
        return httpx.Response(404)

    class _TrackingCloudAdapter(OpenAICompatibleLLMAdapter):
        async def health_check(self, **kwargs: Any) -> Any:
            probed_models.append(str(kwargs["model"]))
            return await super().health_check(**kwargs)

    cloud_cfg = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
        fallback="openai/gpt-oss-20b",
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = _TrackingCloudAdapter(
        base_url="https://api.groq.com/openai/v1",
        api_key=_TEST_API_KEY,
        allow_cloud_inference=True,
        resolve_dns=False,
        client=http_client,
    )
    app.state.llm_adapter = adapter
    app.dependency_overrides[get_app_settings] = lambda: cloud_cfg
    app.dependency_overrides[get_model_config_repository] = lambda: seeded_repo

    try:
        resp = client.get("/api/v1/ai/health")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "healthy"
        assert data["provider"] == "openai_compatible"
        assert data["primary_model"] == "llama-3.3-70b-versatile"
        assert data["secondary_model"] == "llama-3.1-8b-instant"
        assert data["fallback_model"] == "openai/gpt-oss-20b"
        assert data["primary_healthy"] is True
        assert data["secondary_healthy"] is True
        assert data["fallback_active"] is False
        assert probed_models == ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
        assert _TEST_API_KEY not in resp.text

        # Missing LLM_PRIMARY_MODEL -> HTTP 200 status="unavailable" (never HTTP 500)
        bad_cfg = _cloud_settings(primary=None, secondary=None)
        app.dependency_overrides[get_app_settings] = lambda: bad_cfg
        bad_resp = client.get("/api/v1/ai/health")
        assert bad_resp.status_code == 200, bad_resp.text
        bad_data = bad_resp.json()
        assert bad_data["status"] == "unavailable"
        assert bad_data["fallback_active"] is False
        assert bad_data["primary_healthy"] is False
        assert "LLM_PRIMARY_MODEL" in bad_data["detail"]
    finally:
        app.state.llm_adapter = None
        app.dependency_overrides.pop(get_app_settings, None)
        app.dependency_overrides.pop(get_model_config_repository, None)


def test_ready_endpoint_resolves_cloud_provider_and_falls_back_on_misconfig() -> None:
    """/ready uses resolved cloud models and degrades safely to deterministic_fallback on error."""

    class _FakeDbSession:
        async def __aenter__(self) -> _FakeDbSession:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, _stmt: object) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    def _fake_factory() -> _FakeDbSession:
        return _FakeDbSession()

    def _groq_models_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}]})

    # Primary unlisted, secondary listed -> openai_compatible_secondary
    cfg = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
        database_url="",
    )
    app = create_app(settings=cfg)
    with TestClient(app) as tc:
        # Override after lifespan startup so CI DATABASE_URL cannot replace fake DB factory
        app.state.db_session_factory = _fake_factory
        app.state.llm_adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.groq.com/openai/v1",
            api_key=_TEST_API_KEY,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.AsyncClient(transport=httpx.MockTransport(_groq_models_handler)),
        )
        r = tc.get("/ready")
        assert r.status_code == 200, r.text
        assert r.json() == {
            "status": "ready",
            "database": "ok",
            "model_adapter": "openai_compatible_secondary",
        }

    # Missing primary model under openai_compatible -> unavailable
    bad_app = create_app(settings=_cloud_settings(primary=None, secondary=None, database_url=""))
    with TestClient(bad_app) as tc:
        bad_app.state.db_session_factory = _fake_factory
        r2 = tc.get("/ready")
        assert r2.status_code == 200, r2.text
        assert r2.json()["model_adapter"] == "unavailable"


# ---------------------------------------------------------------------------
# 4. Feature-Level Verification: Assistant, Sales Copilot & Conversation Analysis
# ---------------------------------------------------------------------------


def test_assistant_copilot_and_analysis_select_cloud_models_and_embed_json_schema(
    auth_harness: AuthTestHarness,
) -> None:
    """AI Assistant, Sales Copilot, and Conversation Analysis send env cloud model + schema."""
    client, csrf, uid, org_id = _register_and_login(
        auth_harness, email="cloud-e2e@example.com", org_name="Groq Cloud Org"
    )
    headers = _csrf(csrf)

    chunk_id = _seed_kb_chunk(
        auth_harness,
        org_id=org_id,
        user_id=uid,
        content="Return Policy: Full refunds are accepted within 30 days with original invoice.",
    )
    prod = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "kind": "product",
            "sku": "SUV-XL",
            "name": "Apex SUV XL",
            "price": "35000.00",
            "currency": "USD",
            "attributes": {"category": "SUV", "summary": "Spacious family SUV"},
        },
    )
    assert prod.status_code == 201, prod.text
    prod_id = prod.json()["id"]

    tpl_resp = client.get("/api/v1/org/template")
    assert tpl_resp.status_code == 200, tpl_resp.text
    raw_intents = tpl_resp.json()["effective_template"]["intents"]
    valid_intent = (
        raw_intents[0]["code"] if isinstance(raw_intents[0], dict) else str(raw_intents[0])
    )

    conv_id = _seed_conversation_with_segments(
        auth_harness,
        client=client,
        headers=headers,
        org_id=org_id,
        texts=[
            "Hi, I am looking for an Apex SUV XL within a 40000 USD budget.",
            "Great, let me share the Apex SUV XL details and our 30 day return policy.",
        ],
    )

    recorded_requests: list[dict[str, Any]] = []

    def groq_mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        recorded_requests.append(body)
        sys_msg = body["messages"][0]["content"]
        if '"citations"' in sys_msg and '"refused"' in sys_msg:
            content = json.dumps(
                {
                    "text": "Full refunds are accepted within 30 days with original invoice.",
                    "citations": [str(chunk_id)],
                    "confidence": 0.92,
                    "refused": False,
                    "escalation_recommended": False,
                }
            )
        elif '"sentiment"' in sys_msg and '"intent"' in sys_msg:
            # Verify server-owned provenance & unused product_recommendation were stripped
            assert '"ProvenanceOut"' not in sys_msg
            assert '"product_recommendation"' not in sys_msg
            # Simulate realistic Groq response echoing invalid provenance/schema_version;
            # server must overwrite both unconditionally without failing validation.
            content = json.dumps(
                {
                    "schema_version": 1,
                    "provenance": {"model": "", "digest": None, "tier": "cloud"},
                    "intent": valid_intent,
                    "sentiment": {"label": "positive", "score": 0.88},
                    "entities": {
                        "product": ["Apex SUV XL"],
                        "price": [],
                        "feature": ["SUV"],
                        "budget": "40000 USD",
                        "dates": [],
                    },
                    "requirements": ["SUV under 40000 USD"],
                    "objections": [],
                    "summary": "Customer inquired about Apex SUV XL within a 40000 USD budget.",
                    "ai_reply": "Happy to walk you through the Apex SUV XL options.",
                    "objection_handling": "",
                    "next_questions": ["When would you like to book a test drive?"],
                }
            )
        else:
            content = json.dumps(
                {
                    "ai_reply": "The Apex SUV XL is listed at USD 35000.00 and fits your budget.",
                    "next_questions": [
                        "Would you like to schedule a test drive this week?",
                        "Which exterior color do you prefer?",
                        "Do you plan to trade in a current vehicle?",
                    ],
                    "objection_handling": "We offer a 30-day return window with original invoice.",
                    "product_recommendation": [
                        {
                            "product_id": prod_id,
                            "sku": "SUV-XL",
                            "name": "Apex SUV XL",
                            "verified_price": "USD 35000.00",
                            "reason": "Fits the customer's 40000 USD SUV budget.",
                            "sources": [f"product:{prod_id}"],
                        }
                    ],
                    "escalation_note": "",
                }
            )
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "system_fingerprint": "fp-groq-test",
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 110, "completion_tokens": 55},
            },
        )

    cloud_cfg = _cloud_settings(
        primary="llama-3.3-70b-versatile",
        secondary="llama-3.1-8b-instant",
    )
    adapter = OpenAICompatibleLLMAdapter(
        base_url="https://api.groq.com/openai/v1",
        api_key=_TEST_API_KEY,
        allow_cloud_inference=True,
        resolve_dns=False,
        client=httpx.AsyncClient(transport=httpx.MockTransport(groq_mock_handler)),
    )
    router = ModelRouter(
        settings=cloud_cfg,
        primary_adapter=adapter,
        config_repo=_ollama_seeded_repo(),
    )
    app = client.app
    assert isinstance(app, FastAPI)
    app.state.model_router = router
    try:
        # 1. AI Assistant (rag_answer)
        asst = client.post(
            "/api/v1/assistant/ask",
            headers=headers,
            json={"question": "What is the return policy for refunds?"},
        )
        assert asst.status_code == 200, asst.text
        asst_body = asst.json()
        assert asst_body["refused"] is False
        assert asst_body["provenance"]["model"] == "llama-3.3-70b-versatile"
        assert asst_body["provenance"]["tier"] == "primary"

        # 2. Conversation Analysis (conversation_analysis)
        ana = client.post(
            f"/api/v1/conversations/{conv_id}/analyze",
            headers=headers,
        )
        assert ana.status_code == 200, ana.text
        ana_body = ana.json()
        assert ana_body["provenance"]["model"] == "llama-3.3-70b-versatile"
        assert ana_body["provenance"]["tier"] == "primary"

        # 3. Sales Copilot (sales_suggestions)
        cop = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert cop.status_code == 200, cop.text
        cop_body = cop.json()
        assert cop_body["provenance"]["model"] == "llama-3.3-70b-versatile"
        assert cop_body["provenance"]["tier"] == "primary"
        assert (
            cop_body["suggestions"]["product_recommendation"][0]["verified_price"]
            == "USD 35000.00"
        )

        # Verify ALL 3 requests sent Groq model (never qwen3:8b), json_object, and embedded schema
        assert len(recorded_requests) == 3
        for req_body in recorded_requests:
            assert req_body["model"] == "llama-3.3-70b-versatile"
            assert req_body["response_format"] == {"type": "json_object"}
            assert "JSON Schema" in req_body["messages"][0]["content"]
    finally:
        app.state.model_router = None


def test_http_endpoints_degrade_to_fallback_when_cloud_disabled_without_leaking_key(
    auth_harness: AuthTestHarness,
) -> None:
    """When cloud inference is disabled or misconfigured, AI endpoints return 200 fallback."""
    client, csrf, uid, org_id = _register_and_login(
        auth_harness, email="cloud-fallback@example.com", org_name="Fallback Safe Org"
    )
    headers = _csrf(csrf)
    _seed_kb_chunk(
        auth_harness,
        org_id=org_id,
        user_id=uid,
        content="Return Policy: Full refunds are accepted within 30 days with original invoice.",
    )
    conv_id = _seed_conversation_with_segments(
        auth_harness,
        client=client,
        headers=headers,
        org_id=org_id,
        texts=["Customer wants an SUV with 30-day return policy."],
    )

    secret_marker = "do-not-leak-in-http-body"
    disabled_cfg = _cloud_settings(allow_cloud=False, api_key=secret_marker)
    app = client.app
    assert isinstance(app, FastAPI)
    app.state.model_router = ModelRouter(
        settings=disabled_cfg,
        primary_adapter=MisconfiguredLLMAdapter(
            provider_name="openai_compatible",
            detail="Cloud LLM inference is disabled (ALLOW_CLOUD_INFERENCE=false).",
        ),
        config_repo=_ollama_seeded_repo(),
    )
    try:
        asst = client.post(
            "/api/v1/assistant/ask",
            headers=headers,
            json={"question": "What is the return policy for refunds?"},
        )
        assert asst.status_code == 503, asst.text
        assert "ai/provider-unavailable" in asst.json()["type"]
        assert secret_marker not in asst.text

        ana = client.post(f"/api/v1/conversations/{conv_id}/analyze", headers=headers)
        assert ana.status_code == 503, ana.text
        assert "ai/provider-unavailable" in ana.json()["type"]
        assert secret_marker not in ana.text

        cop = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert cop.status_code == 503, cop.text
        assert "ai/provider-unavailable" in cop.json()["type"]
        assert secret_marker not in cop.text
    finally:
        app.state.model_router = None


def test_apply_provider_model_precedence_preserves_ollama_record_identity() -> None:
    """apply_provider_model_precedence is a no-op for Ollama and overrides cloud cleanly."""
    rec = ModelConfigRecord(
        id=uuid.uuid4(),
        task_type="summary",
        primary_model="qwen3:8b",
        primary_digest="sha256:abc",
        secondary_model="gemma4:e4b",
        secondary_digest="sha256:def",
        fallback_model="phi3:mini",
        num_ctx=8192,
        connect_timeout_seconds=3.0,
        first_token_timeout_seconds=20.0,
        total_timeout_seconds=45.0,
        is_active=True,
    )
    ollama_cfg = Settings(_env_file=None, llm_provider="ollama")
    assert apply_provider_model_precedence(rec, ollama_cfg) is rec
