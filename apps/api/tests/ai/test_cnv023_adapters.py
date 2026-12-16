"""CNV-023 tests for LLMAdapter protocol, Ollama HTTP streaming, URL allow-list, and /ai/health."""

from __future__ import annotations

import asyncio
import io
import json
import socket
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic import command
from alembic.config import Config

from app.ai.adapters import (
    DeterministicStubLLMAdapter,
    LLMGenerateRequest,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    LLMUnsafeUrlError,
    ModelConfigRecord,
    OllamaHttpLLMAdapter,
    StaticModelConfigRepository,
    validate_private_ollama_url,
)
from app.config import Settings
from app.core.permissions import find_unprotected_routes
from app.main import create_app
from tests.auth.conftest import AuthTestHarness


def test_private_ollama_url_allowlist_and_ssrf_blocks() -> None:
    """Only private/loopback/internal Ollama hosts are allowed; public/metadata URLs fail."""
    assert (
        validate_private_ollama_url("http://127.0.0.1:11434/", resolve_dns=False)
        == "http://127.0.0.1:11434"
    )
    assert validate_private_ollama_url("http://localhost:11434", resolve_dns=False)
    assert validate_private_ollama_url("http://10.20.1.5:11434", resolve_dns=False)
    assert validate_private_ollama_url("http://172.18.0.4:11434", resolve_dns=False)
    assert validate_private_ollama_url("http://192.168.1.50:11434", resolve_dns=False)
    assert validate_private_ollama_url("http://ollama:11434", resolve_dns=False)
    assert validate_private_ollama_url("http://llm.internal:11434", resolve_dns=False)

    for unsafe in (
        "",
        "ftp://127.0.0.1:11434",
        "http://8.8.8.8:11434",
        "http://169.254.169.254:80",
        "https://api.openai.com",
        "http://user:secret@127.0.0.1:11434",
        "http://127.0.0.1:11434/api/chat",
        "http://0.0.0.0:11434",
    ):
        with pytest.raises(LLMUnsafeUrlError):
            validate_private_ollama_url(unsafe, resolve_dns=False)


def test_dns_rebinding_to_public_ip_is_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Private service name resolving to a public IP via DNS must fail closed."""

    def _fake_getaddrinfo(*_args: Any, **_kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 11434))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    with pytest.raises(LLMUnsafeUrlError, match="non-private IP"):
        validate_private_ollama_url("http://ollama:11434", resolve_dns=True)


@pytest.mark.anyio
async def test_r14_ollama_http_adapter_structured_output_and_errors() -> None:
    """R-14 / A-02: Streams Ollama chat NDJSON, validates structured output, enforces timeouts."""
    ndjson_lines = [
        json.dumps({"model": "qwen3:8b", "message": {"content": '{"sentiment": '}, "done": False}),
        json.dumps({"model": "qwen3:8b", "message": {"content": '"positive"}'}, "done": False}),
        json.dumps(
            {
                "model": "qwen3:8b",
                "digest": "sha256:abc123",
                "prompt_eval_count": 42,
                "eval_count": 8,
                "done": True,
            }
        ),
    ]

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["options"]["num_ctx"] == 4096
        assert payload["format"]["type"] == "object"
        return httpx.Response(200, content=("\n".join(ndjson_lines) + "\n").encode("utf-8"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434", resolve_dns=False, client=client
        )
        res = await adapter.generate(
            LLMGenerateRequest(
                task_type="sentiment",
                model="qwen3:8b",
                system_prompt="Classify sentiment.",
                user_prompt="Customer loved the price.",
                num_ctx=4096,
                response_schema={
                    "type": "object",
                    "properties": {"sentiment": {"type": "string"}},
                    "required": ["sentiment"],
                },
            )
        )
        assert res.model == "qwen3:8b"
        assert res.digest == "sha256:abc123"
        assert res.prompt_tokens == 42
        assert res.completion_tokens == 8
        assert res.parsed_json == {"sentiment": "positive"}

    # Bad JSON fails cleanly with LLMStructuredOutputError
    def _bad_json_handler(_request: httpx.Request) -> httpx.Response:
        body = json.dumps({"message": {"content": "not-json"}, "done": True}) + "\n"
        return httpx.Response(200, content=body.encode("utf-8"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_json_handler)) as client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434", resolve_dns=False, client=client
        )
        with pytest.raises(LLMStructuredOutputError):
            await adapter.generate(
                LLMGenerateRequest(
                    task_type="sentiment",
                    model="qwen3:8b",
                    system_prompt="s",
                    user_prompt="u",
                    response_schema={"type": "object"},
                )
            )

    # First-token timeout enforced via streaming stream timeout (A-02)
    class _SlowByteStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            await asyncio.sleep(0.25)
            yield b""

    def _timeout_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_SlowByteStream())

    async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434", resolve_dns=False, client=client
        )
        with pytest.raises(LLMTimeoutError):
            await adapter.generate(
                LLMGenerateRequest(
                    task_type="sentiment",
                    model="qwen3:8b",
                    system_prompt="s",
                    user_prompt="u",
                    first_token_timeout_seconds=0.05,
                    total_timeout_seconds=0.5,
                )
            )

    # HTTP 503 maps to LLMUnavailableError
    def _err_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "model loading"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_err_handler)) as client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434", resolve_dns=False, client=client
        )
        with pytest.raises(LLMUnavailableError):
            await adapter.generate(
                LLMGenerateRequest(
                    task_type="sentiment",
                    model="qwen3:8b",
                    system_prompt="s",
                    user_prompt="u",
                )
            )


def test_r13_ai_health_endpoint_rbac_and_offline_resilience(
    auth_harness: AuthTestHarness,
) -> None:
    """R-13: /ai/health requires org:read and cleanly reports healthy vs fallback state."""
    owner_client = auth_harness.new_client()
    assert (
        owner_client.post(
            "/api/v1/auth/register",
            json={
                "email": "aihealth@convora.example",
                "password": "StrongPassword!1234",
                "organization_name": "AI Health Org",
            },
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(auth_harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert owner_client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    assert (
        owner_client.post(
            "/api/v1/auth/login",
            json={"email": "aihealth@convora.example", "password": "StrongPassword!1234"},
        ).status_code
        == 200
    )

    app_ref: Any = auth_harness.client.app
    # Healthy primary stub
    app_ref.state.llm_adapter = DeterministicStubLLMAdapter(healthy=True)
    ok_res = owner_client.get("/api/v1/ai/health")
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "healthy"
    assert ok_res.json()["primary_healthy"] is True
    assert ok_res.json()["fallback_active"] is False

    # Offline adapter reports honest unavailable state (no fabricated fallback)
    app_ref.state.llm_adapter = DeterministicStubLLMAdapter(healthy=False)
    deg_res = owner_client.get("/api/v1/ai/health")
    assert deg_res.status_code == 200
    assert deg_res.json()["status"] == "unavailable"
    assert deg_res.json()["primary_healthy"] is False
    assert deg_res.json()["fallback_active"] is False

    # Unauthenticated request denied; every route guarded
    anon = auth_harness.new_client()
    assert anon.get("/api/v1/ai/health").status_code == 401
    assert find_unprotected_routes(create_app(Settings(app_env="test"))) == []


@pytest.mark.anyio
async def test_db_model_config_repository_lookup_and_migration_ddl() -> None:
    """Model configs load by task type and migration 0013 produces valid clean SQL."""
    repo = StaticModelConfigRepository(
        configs={
            "intent": ModelConfigRecord(
                id=None,
                task_type="intent",
                primary_model="qwen3:4b",
                primary_digest="sha256:p1",
                secondary_model="gemma4:e4b",
                secondary_digest="sha256:s1",
                fallback_model="phi3:mini",
                num_ctx=4096,
                connect_timeout_seconds=2.5,
                first_token_timeout_seconds=12.0,
                total_timeout_seconds=25.0,
                is_active=True,
            )
        }
    )
    cfg = await repo.get_for_task("intent")
    assert cfg is not None
    assert cfg.primary_model == "qwen3:4b"
    assert cfg.num_ctx == 4096

    api_root = Path(__file__).resolve().parents[2]
    buf = io.StringIO()
    alembic_cfg = Config(str(api_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_root / "alembic"))
    alembic_cfg.output_buffer = buf
    command.upgrade(alembic_cfg, "0013_model_configs", sql=True)
    sql_out = buf.getvalue()
    assert "CREATE TABLE model_configs" in sql_out
    assert "GRANT SELECT ON TABLE model_configs TO convora_app" in sql_out


@pytest.mark.anyio
async def test_def_m3_01_rejects_ipv4_mapped_ipv6_and_http_redirects() -> None:
    """DEF-M3-01: Reject IPv4-mapped IPv6 metadata/public URLs and HTTP 3xx redirects (SSRF)."""
    for bad_url in (
        "http://[::ffff:169.254.169.254]:11434",
        "http://[::ffff:8.8.8.8]:11434",
    ):
        with pytest.raises(LLMUnsafeUrlError):
            validate_private_ollama_url(bad_url, resolve_dns=False)

    def _redirect_handler(req: httpx.Request) -> httpx.Response:
        del req
        return httpx.Response(
            302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
        )

    transport = httpx.MockTransport(_redirect_handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434",
            resolve_dns=False,
            client=client,
        )
        req = LLMGenerateRequest(
            task_type="sentiment",
            model="qwen3:8b",
            system_prompt="sys",
            user_prompt="hi",
        )
        with pytest.raises(LLMUnavailableError, match="HTTP 302"):
            await adapter.generate(req)
