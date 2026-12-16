"""OpenAI-compatible HTTPS LLM adapter with explicit cloud-inference gate & SSRF guards."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMAdapter,
    LLMAdapterError,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExhaustedError,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    validate_public_https_endpoint,
)

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    match = _FENCE_RE.match(cleaned)
    return match.group(1).strip() if match else cleaned


class OpenAICompatibleLLMAdapter(LLMAdapter):
    """HTTPS adapter compatible with OpenAI `/v1/chat/completions` & `/v1/models` endpoints.

    Supports Groq, OpenRouter, vLLM, LiteLLM, Mistral, Together, Gemini OpenAI-compat,
    and other OpenAI-compatible inference gateways strictly behind `ALLOW_CLOUD_INFERENCE=true`.
    """

    provider_name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        allow_cloud_inference: bool = False,
        resolve_dns: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not allow_cloud_inference:
            raise LLMConfigurationError(
                "Cloud LLM inference is disabled (ALLOW_CLOUD_INFERENCE=false)."
            )
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise LLMConfigurationError(
                "LLM_API_KEY is required when LLM_PROVIDER=openai_compatible."
            )
        self._base_url = validate_public_https_endpoint(
            base_url,
            env_name="LLM_API_BASE_URL",
            resolve_dns=resolve_dns,
        )
        self._api_key = cleaned_key
        self._chat_url = f"{self._base_url}/chat/completions"
        self._models_url = f"{self._base_url}/models"
        self._client = client

    @property
    def base_url(self) -> str:
        """Validated HTTPS provider base URL."""
        return self._base_url

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _post_chat(
        self,
        client: httpx.AsyncClient,
        request: LLMGenerateRequest,
    ) -> LLMGenerateResult:
        started = time.monotonic()
        system_content = request.system_prompt
        if request.response_schema is not None:
            compact_schema = json.dumps(request.response_schema, separators=(",", ":"))
            system_content = (
                f"{request.system_prompt}\n\n"
                "Return ONLY a single valid JSON object strictly matching this JSON Schema "
                f"(no markdown fences, no extra keys): {compact_schema}"
            )
        payload: dict[str, Any] = {
            "model": request.model,
            "temperature": float(request.temperature),
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        if request.max_tokens is not None and request.max_tokens > 0:
            payload["max_tokens"] = int(request.max_tokens)
        if request.response_schema is not None:
            payload["response_format"] = {"type": "json_object"}

        timeout = httpx.Timeout(
            connect=request.connect_timeout_seconds,
            read=request.total_timeout_seconds,
            write=request.connect_timeout_seconds,
            pool=request.connect_timeout_seconds,
        )
        resp = await client.post(
            self._chat_url,
            headers=self._auth_headers(),
            json=payload,
            timeout=timeout,
            follow_redirects=False,
        )
        if resp.status_code in {401, 402, 403}:
            raise LLMAuthenticationError("Cloud LLM provider rejected authentication credentials.")
        if resp.status_code == 429:
            raise LLMQuotaExhaustedError("Cloud LLM provider rate limit exceeded (HTTP 429).")
        if resp.status_code == 404:
            raise LLMModelNotFoundError(
                f"Cloud LLM model '{request.model}' not found (HTTP 404)."
            )
        if resp.status_code in {400, 422}:
            raise LLMInvalidRequestError(
                f"Cloud LLM provider rejected request parameters (HTTP {resp.status_code})."
            )
        if resp.status_code >= 300:
            raise LLMUnavailableError(f"Cloud LLM provider returned HTTP {resp.status_code}.")

        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMStructuredOutputError(
                "Cloud LLM provider returned non-JSON response."
            ) from exc
        if not isinstance(body, dict):
            raise LLMStructuredOutputError("Cloud LLM provider response must be a JSON object.")

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMStructuredOutputError("Cloud LLM provider returned empty choices list.")
        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMStructuredOutputError("Cloud LLM provider returned empty message content.")

        parsed_json: dict[str, Any] | list[Any] | None = None
        if request.response_schema is not None:
            try:
                loaded = json.loads(_strip_json_fences(content))
            except ValueError as exc:
                raise LLMStructuredOutputError(
                    "Cloud LLM structured output is not valid JSON."
                ) from exc
            if not isinstance(loaded, (dict, list)):
                raise LLMStructuredOutputError(
                    "Cloud LLM structured output must be a JSON object or array."
                )
            parsed_json = loaded

        raw_usage = body.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        latency_ms = int((time.monotonic() - started) * 1000)
        resolved_model = (str(body.get("model") or "").strip() or request.model)[:120]
        resolved_digest = str(body.get("system_fingerprint") or "").strip()[:128]
        return LLMGenerateResult(
            text=content,
            model=resolved_model,
            provider=self.provider_name,
            digest=resolved_digest,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency_ms,
            first_token_ms=latency_ms,
            parsed_json=parsed_json,
        )

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        """Invoke OpenAI-compatible `/chat/completions` enforcing total timeout & safe errors."""
        try:
            if self._client is not None:
                return await asyncio.wait_for(
                    self._post_chat(self._client, request),
                    timeout=request.total_timeout_seconds,
                )
            async with httpx.AsyncClient() as managed_client:
                return await asyncio.wait_for(
                    self._post_chat(managed_client, request),
                    timeout=request.total_timeout_seconds,
                )
        except LLMAdapterError:
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise LLMTimeoutError("Cloud LLM provider timed out before completing.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(
                f"Cloud LLM HTTP connection failed ({type(exc).__name__})."
            ) from exc

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        """Perform a zero-token `/models` readiness probe against the configured HTTPS gateway."""
        del first_token_timeout_seconds
        started = time.monotonic()
        timeout = httpx.Timeout(
            connect=connect_timeout_seconds,
            read=total_timeout_seconds,
            write=connect_timeout_seconds,
            pool=connect_timeout_seconds,
        )
        try:
            if self._client is not None:
                resp = await asyncio.wait_for(
                    self._client.get(
                        self._models_url,
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        timeout=timeout,
                        follow_redirects=False,
                    ),
                    timeout=total_timeout_seconds,
                )
            else:
                async with httpx.AsyncClient() as managed_client:
                    resp = await asyncio.wait_for(
                        managed_client.get(
                            self._models_url,
                            headers={"Authorization": f"Bearer {self._api_key}"},
                            timeout=timeout,
                            follow_redirects=False,
                        ),
                        timeout=total_timeout_seconds,
                    )
        except (TimeoutError, httpx.TimeoutException):
            elapsed = int((time.monotonic() - started) * 1000)
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail="Cloud LLM /models probe timed out.",
            )
        except httpx.HTTPError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail=f"Cloud LLM /models probe failed ({type(exc).__name__}).",
            )

        elapsed = int((time.monotonic() - started) * 1000)
        if resp.status_code in {401, 403}:
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail="Cloud LLM provider rejected authentication credentials.",
            )
        if resp.status_code != 200:
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail=f"Cloud LLM /models probe returned HTTP {resp.status_code}.",
            )
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        listed_ids = {
            str(entry.get("id"))
            for entry in (payload.get("data") or [])
            if isinstance(entry, dict) and entry.get("id")
        }
        if listed_ids and model not in listed_ids:
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail=f"Configured model '{model}' not listed by provider /models endpoint.",
            )
        return AdapterHealthStatus(
            healthy=True,
            provider=self.provider_name,
            model=model,
            latency_ms=elapsed,
            detail="ok",
        )
