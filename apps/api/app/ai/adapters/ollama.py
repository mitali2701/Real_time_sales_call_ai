"""Ollama HTTP LLM adapter with streaming connect/first-token/total timeouts & health probe."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMAdapter,
    LLMAdapterError,
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    validate_private_ollama_url,
)
from app.ai.adapters.repository import normalize_llm_provider
from app.config import Settings

logger = logging.getLogger(__name__)


class OllamaHttpLLMAdapter(LLMAdapter):
    """HTTP adapter talking strictly to a private/loopback Ollama `/api/chat` endpoint."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        allowed_service_hosts: tuple[str, ...] = ("ollama", "ollama-local"),
        resolve_dns: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = validate_private_ollama_url(
            base_url,
            allowed_service_hosts=allowed_service_hosts,
            resolve_dns=resolve_dns,
        )
        self._chat_url = f"{self._base_url}/api/chat"
        self._tags_url = f"{self._base_url}/api/tags"
        self._client = client

    @property
    def base_url(self) -> str:
        """Validated private Ollama origin URL."""
        return self._base_url

    async def _stream_chat(
        self,
        client: httpx.AsyncClient,
        request: LLMGenerateRequest,
    ) -> LLMGenerateResult:
        started = time.monotonic()
        first_token_ms: int | None = None
        options: dict[str, Any] = {
            "num_ctx": int(request.num_ctx),
            "temperature": float(request.temperature),
        }
        if request.max_tokens is not None and request.max_tokens > 0:
            options["num_predict"] = int(request.max_tokens)

        payload: dict[str, Any] = {
            "model": request.model,
            "stream": True,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "options": options,
        }
        if request.response_schema is not None:
            payload["format"] = request.response_schema

        timeout = httpx.Timeout(
            connect=request.connect_timeout_seconds,
            read=request.first_token_timeout_seconds,
            write=request.connect_timeout_seconds,
            pool=request.connect_timeout_seconds,
        )

        chunks: list[str] = []
        prompt_tokens = 0
        completion_tokens = 0
        resolved_model = request.model
        digest = ""

        async with client.stream(
            "POST",
            self._chat_url,
            json=payload,
            timeout=timeout,
            follow_redirects=False,
        ) as resp:
            if resp.status_code >= 300:
                raise LLMUnavailableError(f"Ollama returned HTTP {resp.status_code}.")

            line_iter = resp.aiter_lines()
            while True:
                per_chunk_timeout = (
                    request.first_token_timeout_seconds
                    if first_token_ms is None
                    else request.total_timeout_seconds
                )
                try:
                    raw_line = await asyncio.wait_for(
                        line_iter.__anext__(), timeout=per_chunk_timeout
                    )
                except StopAsyncIteration:
                    break
                except TimeoutError as exc:
                    raise LLMTimeoutError(
                        "Ollama timed out waiting for first token."
                        if first_token_ms is None
                        else "Ollama timed out mid-stream."
                    ) from exc

                cleaned = raw_line.strip()
                if not cleaned:
                    continue
                try:
                    event = json.loads(cleaned)
                except ValueError as exc:
                    raise LLMStructuredOutputError("Ollama stream emitted invalid JSON.") from exc
                if not isinstance(event, dict):
                    raise LLMStructuredOutputError("Ollama stream chunk must be a JSON object.")

                msg = event.get("message")
                if isinstance(msg, dict):
                    content_piece = msg.get("content")
                    if isinstance(content_piece, str) and content_piece:
                        if first_token_ms is None:
                            first_token_ms = int((time.monotonic() - started) * 1000)
                        chunks.append(content_piece)

                if isinstance(event.get("model"), str) and event["model"]:
                    resolved_model = event["model"]
                if isinstance(event.get("digest"), str) and event["digest"]:
                    digest = event["digest"]
                if event.get("done") is True:
                    prompt_tokens = int(event.get("prompt_eval_count") or 0)
                    completion_tokens = int(event.get("eval_count") or 0)
                    break

        latency_ms = int((time.monotonic() - started) * 1000)
        full_text = "".join(chunks)
        parsed_json: dict[str, Any] | list[Any] | None = None
        if request.response_schema is not None:
            try:
                loaded = json.loads(full_text)
            except ValueError as exc:
                raise LLMStructuredOutputError(
                    "Ollama did not return valid JSON matching requested schema."
                ) from exc
            if not isinstance(loaded, dict | list):
                raise LLMStructuredOutputError("Structured LLM response must be JSON object/array.")
            parsed_json = loaded

        logger.info(
            "llm.adapter.generate task=%s model=%s latency_ms=%d tokens_out=%d",
            request.task_type,
            resolved_model,
            latency_ms,
            completion_tokens,
        )
        return LLMGenerateResult(
            text=full_text,
            model=resolved_model,
            provider=self.provider_name,
            digest=digest,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            first_token_ms=first_token_ms,
            parsed_json=parsed_json,
        )

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        try:
            async def _invoke() -> LLMGenerateResult:
                if self._client is not None:
                    return await self._stream_chat(self._client, request)
                async with httpx.AsyncClient(follow_redirects=False) as client:
                    return await self._stream_chat(client, request)

            return await asyncio.wait_for(_invoke(), timeout=request.total_timeout_seconds)
        except LLMAdapterError:
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise LLMTimeoutError(
                f"Ollama request exceeded timeout ({type(exc).__name__})."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(
                f"Ollama HTTP connection failed ({type(exc).__name__})."
            ) from exc

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        """Run a lightweight generation probe (`num_predict=4`) to confirm live model health."""
        started = time.monotonic()
        probe_req = LLMGenerateRequest(
            task_type="health_probe",
            model=model,
            system_prompt="Respond concisely.",
            user_prompt="ok",
            num_ctx=1024,
            temperature=0.0,
            connect_timeout_seconds=connect_timeout_seconds,
            first_token_timeout_seconds=first_token_timeout_seconds,
            total_timeout_seconds=total_timeout_seconds,
            max_tokens=4,
        )
        try:
            res = await self.generate(probe_req)
            return AdapterHealthStatus(
                healthy=True,
                provider=self.provider_name,
                model=res.model,
                digest=res.digest,
                latency_ms=res.latency_ms,
                detail="ok",
            )
        except LLMAdapterError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                digest="",
                latency_ms=elapsed,
                detail=str(exc),
            )


@dataclass
class StubCallRecord:
    """Recorded invocation metadata (excluding sensitive payloads if asserted)."""

    task_type: str
    model: str
    num_ctx: int


class DeterministicStubLLMAdapter(LLMAdapter):
    """Programmable offline adapter double for deterministic CI tests (A-01..A-14, R-13, R-14)."""

    provider_name = "stub"

    def __init__(
        self,
        *,
        handler: Callable[[LLMGenerateRequest], Awaitable[LLMGenerateResult] | LLMGenerateResult]
        | None = None,
        healthy: bool = True,
        default_digest: str = "sha256:stub-0001",
    ) -> None:
        self._handler = handler
        self._healthy = healthy
        self._default_digest = default_digest
        self.calls: list[StubCallRecord] = []

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        self.calls.append(
            StubCallRecord(
                task_type=request.task_type,
                model=request.model,
                num_ctx=request.num_ctx,
            )
        )
        if self._handler is not None:
            outcome = self._handler(request)
            if isinstance(outcome, LLMGenerateResult):
                return outcome
            return await outcome
        if not self._healthy:
            raise LLMUnavailableError("Stub LLM adapter configured as offline.")
        payload = {"status": "ok", "task_type": request.task_type}
        text_val = json.dumps(payload) if request.response_schema is not None else "ok"
        return LLMGenerateResult(
            text=text_val,
            model=request.model,
            provider=self.provider_name,
            digest=self._default_digest,
            prompt_tokens=12,
            completion_tokens=4,
            latency_ms=5,
            first_token_ms=2,
            parsed_json=payload if request.response_schema is not None else None,
        )

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        del connect_timeout_seconds, first_token_timeout_seconds, total_timeout_seconds
        if not self._healthy:
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                digest="",
                latency_ms=1,
                detail="Stub adapter is unhealthy.",
            )
        return AdapterHealthStatus(
            healthy=True,
            provider=self.provider_name,
            model=model,
            digest=self._default_digest,
            latency_ms=1,
            detail="ok",
        )


class MisconfiguredLLMAdapter(LLMAdapter):
    """Fail-closed adapter used when provider config is invalid so ModelRouter falls back safely."""

    def __init__(self, *, provider_name: str, detail: str) -> None:
        self.provider_name = provider_name or "unknown"
        self._detail = detail

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        del request
        raise LLMConfigurationError(self._detail)

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        del connect_timeout_seconds, first_token_timeout_seconds, total_timeout_seconds
        return AdapterHealthStatus(
            healthy=False,
            provider=self.provider_name,
            model=model,
            digest="",
            latency_ms=0,
            detail=self._detail,
        )


def build_llm_adapter(settings: Settings) -> LLMAdapter:
    """Build primary LLMAdapter from Settings (Gemini, gated OpenAI-compat, or private Ollama)."""
    provider = normalize_llm_provider(settings)
    if provider == "gemini":
        from app.ai.adapters.gemini import GeminiLLMAdapter

        api_key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
        return GeminiLLMAdapter(
            api_key=api_key,
            base_url=settings.gemini_api_base_url,
            allow_cloud_inference=settings.allow_cloud_inference,
        )
    if provider == "openai_compatible":
        from app.ai.adapters.openai_compat import OpenAICompatibleLLMAdapter

        api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        return OpenAICompatibleLLMAdapter(
            base_url=settings.llm_api_base_url,
            api_key=api_key,
            allow_cloud_inference=settings.allow_cloud_inference,
        )
    if not settings.ollama_enabled or not settings.ollama_base_url.strip():
        raise LLMConfigurationError("Ollama provider is disabled or OLLAMA_BASE_URL is empty.")
    return OllamaHttpLLMAdapter(
        base_url=settings.ollama_base_url,
        allowed_service_hosts=settings.allowed_ollama_hosts,
    )


def build_ollama_fallback_adapter(settings: Settings) -> LLMAdapter | None:
    """Build optional private Ollama adapter for final fallback tier when enabled."""
    if not settings.ollama_enabled or not settings.ollama_base_url.strip():
        return None
    try:
        return OllamaHttpLLMAdapter(
            base_url=settings.ollama_base_url,
            allowed_service_hosts=settings.allowed_ollama_hosts,
        )
    except LLMConfigurationError:
        return None
