"""Unit tests for OpenAICompatibleLLMAdapter, SSRF guard, cloud-gate, and fallback routing."""

from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest
from pydantic import SecretStr

from app.ai.adapters.base import (
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    LLMUnsafeUrlError,
    validate_public_https_endpoint,
)
from app.ai.adapters.ollama import build_llm_adapter
from app.ai.adapters.openai_compat import OpenAICompatibleLLMAdapter
from app.ai.router import ModelRouter
from app.config import Settings


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://api.groq.com/openai/v1",
        "https://user:pass@api.groq.com/openai/v1",
        "https://api.groq.com/openai/v1?foo=bar",
        "https://localhost/v1",
        "https://127.0.0.1/v1",
        "https://10.0.0.5/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/computeMetadata/v1",
        "https://ollama.internal/v1",
    ],
)
def test_validate_public_https_endpoint_blocks_ssrf_and_non_https(bad_url: str) -> None:
    """External cloud inference endpoint validator rejects non-HTTPS, private, and metadata URLs."""
    with pytest.raises(LLMUnsafeUrlError):
        validate_public_https_endpoint(bad_url, resolve_dns=False)


def test_validate_public_https_endpoint_accepts_public_https_origin() -> None:
    """Valid public HTTPS gateway URL is normalized without trailing slash."""
    result = validate_public_https_endpoint(
        "https://api.groq.com/openai/v1/",
        resolve_dns=False,
    )
    assert result == "https://api.groq.com/openai/v1"


def test_cloud_adapter_requires_explicit_allow_cloud_inference_and_api_key() -> None:
    """build_llm_adapter fails closed when ALLOW_CLOUD_INFERENCE=false or LLM_API_KEY is empty."""
    with pytest.raises(LLMConfigurationError, match="ALLOW_CLOUD_INFERENCE=false"):
        build_llm_adapter(
            Settings(
                llm_provider="openai_compatible",
                allow_cloud_inference=False,
                llm_api_base_url="https://api.groq.com/openai/v1",
                llm_api_key=SecretStr("sk-test-secret-do-not-leak"),
            )
        )

    with pytest.raises(LLMConfigurationError, match="LLM_API_KEY"):
        OpenAICompatibleLLMAdapter(
            base_url="https://api.groq.com/openai/v1",
            api_key="",
            allow_cloud_inference=True,
            resolve_dns=False,
        )


@pytest.mark.anyio
async def test_openai_compat_generate_success_and_structured_json() -> None:
    """Adapter parses plain text, JSON, and fenced JSON responses with token usage."""
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization", ""))
        body = json.loads(request.content.decode("utf-8"))
        if body.get("response_format"):
            content = '```json\n{"summary": "Customer wants SUV", "confidence": 0.91}\n```'
        else:
            content = "Grounded assistant response."
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "system_fingerprint": "fp-123",
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 42, "completion_tokens": 18},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key="sk-live-secret-token-xyz",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        plain = await adapter.generate(
            LLMGenerateRequest(
                task_type="assistant",
                model="llama-3.3-70b-versatile",
                system_prompt="Be concise.",
                user_prompt="Hi",
            )
        )
        assert plain.text == "Grounded assistant response."
        assert plain.prompt_tokens == 42
        assert plain.completion_tokens == 18
        assert plain.digest == "fp-123"
        assert plain.parsed_json is None

        structured = await adapter.generate(
            LLMGenerateRequest(
                task_type="conversation_analysis",
                model="llama-3.3-70b-versatile",
                system_prompt="Return JSON.",
                user_prompt="Transcript",
                response_schema={"type": "object"},
            )
        )
        assert structured.parsed_json == {"summary": "Customer wants SUV", "confidence": 0.91}
        assert seen_auth == ["Bearer sk-live-secret-token-xyz", "Bearer sk-live-secret-token-xyz"]


@pytest.mark.anyio
async def test_openai_compat_error_handling_never_leaks_api_key() -> None:
    """HTTP 401/429/500, malformed JSON, and timeouts map cleanly without leaking secrets."""
    secret_key = "sk-super-secret-value-999"

    def make_client(status_code: int, payload: object = None) -> httpx.AsyncClient:
        def _handler(_req: httpx.Request) -> httpx.Response:
            if payload is None:
                return httpx.Response(status_code, text=f"Upstream error {secret_key}")
            return httpx.Response(status_code, json=payload)

        return httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    req = LLMGenerateRequest(
        task_type="assistant",
        model="llama-3.3-70b-versatile",
        system_prompt="sys",
        user_prompt="usr",
        response_schema={"type": "object"},
    )

    async with make_client(401) as c401:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key=secret_key,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=c401,
        )
        with pytest.raises(LLMConfigurationError) as exc_info:
            await adapter.generate(req)
        assert secret_key not in str(exc_info.value)

    async with make_client(429) as c429:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key=secret_key,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=c429,
        )
        with pytest.raises(LLMUnavailableError, match="429"):
            await adapter.generate(req)

    async with make_client(
        200,
        {"choices": [{"message": {"content": "not valid json"}}]},
    ) as cbad:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key=secret_key,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=cbad,
        )
        with pytest.raises(LLMStructuredOutputError):
            await adapter.generate(req)

    async def slow_handler(_req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow_handler)) as cslow:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key=secret_key,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=cslow,
        )
        with pytest.raises(LLMTimeoutError):
            await adapter.generate(
                LLMGenerateRequest(
                    task_type="assistant",
                    model="llama-3.3-70b-versatile",
                    system_prompt="sys",
                    user_prompt="usr",
                    total_timeout_seconds=0.05,
                )
            )


@pytest.mark.anyio
async def test_openai_compat_health_check_and_model_router_fallback() -> None:
    """Zero-token /models probe verifies model listing, and ModelRouter falls back on 503."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "llama-3.3-70b-versatile"}]},
            )
        return httpx.Response(503, text="Service unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = OpenAICompatibleLLMAdapter(
            base_url="https://api.example-llm.test/v1",
            api_key="sk-probe-key",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        ok = await adapter.health_check(model="llama-3.3-70b-versatile")
        assert ok.healthy is True
        assert ok.provider == "openai_compatible"

        missing = await adapter.health_check(model="unlisted-model")
        assert missing.healthy is False
        assert "not listed" in missing.detail

        router = ModelRouter(primary_adapter=adapter, settings=Settings())
        outcome = await router.execute(
            org_id=uuid.uuid4(),
            actor_user_id=None,
            task_type="assistant",
            system_prompt="sys",
            user_prompt="usr",
            fallback_fn=lambda: {"answer": "deterministic-safe-fallback"},
        )
        assert outcome.status == "fallback"
        assert outcome.tier == "fallback"
        assert outcome.payload == {"answer": "deterministic-safe-fallback"}
