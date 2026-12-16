"""Google Gemini Developer API adapter using v1 Interactions & Models endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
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
from app.errors import sanitize_log_token

logger = logging.getLogger("convora.ai.gemini")

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    match = _FENCE_RE.match(cleaned)
    return match.group(1).strip() if match else cleaned


def _extract_gemini_error_info(resp: httpx.Response) -> tuple[str, str]:
    """Return sanitized (error_code, error_message) without secrets or user prompts."""
    try:
        body = resp.json()
    except ValueError:
        return "unknown", ""
    if not isinstance(body, dict):
        return "unknown", ""
    err = body.get("error")
    if isinstance(err, dict):
        raw_code = str(err.get("code") or err.get("status") or "unknown")
        raw_msg = str(err.get("message") or "")[:240]
        return sanitize_log_token(raw_code), raw_msg
    return "unknown", ""


def _extract_interaction_text(body: dict[str, Any]) -> str:
    """Extract concatenated assistant text parts from Interactions API `steps`."""
    steps = body.get("steps")
    if isinstance(steps, list):
        parts: list[str] = []
        for step in steps:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        txt = item.get("text")
                        if isinstance(txt, str) and txt:
                            parts.append(txt)
            elif isinstance(content, str) and content:
                parts.append(content)
        joined = "".join(parts).strip()
        if joined:
            return joined

    # Defensive fallback if an upstream proxy returns legacy `outputs` shape
    outputs = body.get("outputs")
    if isinstance(outputs, list):
        parts = []
        for out in outputs:
            if isinstance(out, dict) and isinstance(out.get("text"), str) and out["text"]:
                parts.append(out["text"])
        return "".join(parts).strip()
    return ""


class GeminiLLMAdapter(LLMAdapter):
    """Google Gemini Developer API adapter via `/v1/interactions` and `/v1/models`."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com",
        allow_cloud_inference: bool = False,
        resolve_dns: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not allow_cloud_inference:
            raise LLMConfigurationError(
                "Cloud Gemini inference is disabled (ALLOW_CLOUD_INFERENCE=false)."
            )
        cleaned_key = api_key.strip()
        if not cleaned_key or cleaned_key.lower().startswith("replace-with"):
            raise LLMConfigurationError("GEMINI_API_KEY is required for Gemini AI provider.")
        self._base_url = validate_public_https_endpoint(
            base_url,
            env_name="GEMINI_API_BASE_URL",
            resolve_dns=resolve_dns,
        )
        self._api_key = cleaned_key
        self._interactions_url = f"{self._base_url}/v1/interactions"
        self._models_prefix = f"{self._base_url}/v1/models"
        self._client = client

    @property
    def base_url(self) -> str:
        """Validated HTTPS Google Gemini API base origin."""
        return self._base_url

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _raise_for_status(self, resp: httpx.Response, *, model: str) -> None:
        if resp.status_code < 300:
            return
        code, message = _extract_gemini_error_info(resp)
        logger.warning(
            "gemini.api.error status=%s code=%s model=%s",
            resp.status_code,
            code,
            sanitize_log_token(model),
        )
        lower_msg = message.lower()
        if resp.status_code in {401, 402, 403}:
            raise LLMAuthenticationError(
                "Gemini API rejected API key or project access."
            )
        if resp.status_code == 429:
            scope = "project" if "project" in lower_msg else "model"
            raise LLMQuotaExhaustedError(
                f"Gemini API quota/rate limit reached ({code}).",
                quota_scope=scope,
            )
        if resp.status_code == 404 or code in {"not_found", "model_not_found"}:
            raise LLMModelNotFoundError(
                f"Gemini model '{sanitize_log_token(model)}' was not found or is unavailable."
            )
        if resp.status_code in {400, 416}:
            raise LLMInvalidRequestError(
                f"Gemini API rejected request parameters ({code})."
            )
        if resp.status_code == 504 or code == "deadline_exceeded":
            raise LLMTimeoutError("Gemini API timed out before completing generation.")
        raise LLMUnavailableError(f"Gemini API temporarily unavailable (HTTP {resp.status_code}).")

    async def _post_interaction(
        self,
        client: httpx.AsyncClient,
        request: LLMGenerateRequest,
    ) -> LLMGenerateResult:
        started = time.monotonic()
        payload: dict[str, Any] = {
            "model": request.model,
            "input": request.user_prompt,
            "store": False,
        }
        if request.system_prompt.strip():
            payload["system_instruction"] = request.system_prompt
        if request.max_tokens is not None and request.max_tokens > 0:
            payload["generation_config"] = {"max_output_tokens": int(request.max_tokens)}
        if request.response_schema is not None:
            payload["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": request.response_schema,
            }

        timeout = httpx.Timeout(
            connect=request.connect_timeout_seconds,
            read=request.total_timeout_seconds,
            write=request.connect_timeout_seconds,
            pool=request.connect_timeout_seconds,
        )
        resp = await client.post(
            self._interactions_url,
            headers=self._headers(),
            json=payload,
            timeout=timeout,
            follow_redirects=False,
        )
        self._raise_for_status(resp, model=request.model)

        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMStructuredOutputError("Gemini API returned non-JSON response.") from exc
        if not isinstance(body, dict):
            raise LLMStructuredOutputError("Gemini API response must be a JSON object.")

        text = _extract_interaction_text(body)
        if not text:
            raise LLMStructuredOutputError("Gemini API returned empty model output.")

        parsed_json: dict[str, Any] | list[Any] | None = None
        if request.response_schema is not None:
            try:
                loaded = json.loads(_strip_json_fences(text))
            except ValueError as exc:
                raise LLMStructuredOutputError(
                    "Gemini structured output is not valid JSON."
                ) from exc
            if not isinstance(loaded, (dict, list)):
                raise LLMStructuredOutputError(
                    "Gemini structured output must be a JSON object or array."
                )
            parsed_json = loaded

        raw_usage = body.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        latency_ms = int((time.monotonic() - started) * 1000)
        resolved_model = (str(body.get("model") or "").strip() or request.model)[:120]
        return LLMGenerateResult(
            text=text,
            model=resolved_model,
            provider=self.provider_name,
            digest="",
            prompt_tokens=int(usage.get("total_input_tokens") or 0),
            completion_tokens=int(usage.get("total_output_tokens") or 0),
            latency_ms=latency_ms,
            first_token_ms=latency_ms,
            parsed_json=parsed_json,
        )

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        """Invoke Gemini `/v1/interactions` enforcing bounded timeouts & typed errors."""
        try:
            if self._client is not None:
                return await asyncio.wait_for(
                    self._post_interaction(self._client, request),
                    timeout=request.total_timeout_seconds,
                )
            async with httpx.AsyncClient() as managed_client:
                return await asyncio.wait_for(
                    self._post_interaction(managed_client, request),
                    timeout=request.total_timeout_seconds,
                )
        except LLMAdapterError:
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise LLMTimeoutError("Gemini API timed out before completing.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(
                f"Gemini API connection failed ({type(exc).__name__})."
            ) from exc

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        """Zero-token `/v1/models/{model}` readiness check validating key and model access."""
        del first_token_timeout_seconds
        started = time.monotonic()
        clean_model = model.strip()
        if not clean_model or "/" in clean_model or ".." in clean_model:
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=0,
                detail="Invalid Gemini model identifier.",
            )
        url = f"{self._models_prefix}/{clean_model}"
        timeout = httpx.Timeout(
            connect=connect_timeout_seconds,
            read=total_timeout_seconds,
            write=connect_timeout_seconds,
            pool=connect_timeout_seconds,
        )
        headers = {"x-goog-api-key": self._api_key, "Accept": "application/json"}
        try:
            if self._client is not None:
                resp = await asyncio.wait_for(
                    self._client.get(
                        url,
                        headers=headers,
                        timeout=timeout,
                        follow_redirects=False,
                    ),
                    timeout=total_timeout_seconds,
                )
            else:
                async with httpx.AsyncClient() as managed_client:
                    resp = await asyncio.wait_for(
                        managed_client.get(
                            url,
                            headers=headers,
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
                detail="Gemini /v1/models probe timed out.",
            )
        except httpx.HTTPError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return AdapterHealthStatus(
                healthy=False,
                provider=self.provider_name,
                model=model,
                latency_ms=elapsed,
                detail=f"Gemini /v1/models probe failed ({type(exc).__name__}).",
            )

        elapsed = int((time.monotonic() - started) * 1000)
        if resp.status_code == 200:
            return AdapterHealthStatus(
                healthy=True,
                provider=self.provider_name,
                model=clean_model,
                latency_ms=elapsed,
                detail="ok",
            )
        code, _ = _extract_gemini_error_info(resp)
        if resp.status_code in {401, 402, 403}:
            detail = "Gemini API rejected API key or project access."
        elif resp.status_code == 404:
            detail = f"Gemini model '{clean_model}' not found."
        elif resp.status_code == 429:
            detail = f"Gemini quota/rate limit reached ({code})."
        else:
            detail = f"Gemini /v1/models probe returned HTTP {resp.status_code}."
        return AdapterHealthStatus(
            healthy=False,
            provider=self.provider_name,
            model=clean_model,
            latency_ms=elapsed,
            detail=detail,
        )
