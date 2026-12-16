# AI Model & Speech Outage / Fallback Runbook

## Overview
CONVORA AI routes live text inference through the real-provider chain: primary (`GEMINI_PRIMARY_MODEL` / `LLM_PRIMARY_MODEL`) -> secondary (`GEMINI_SECONDARY_MODEL` / `LLM_SECONDARY_MODEL`) -> optional Ollama fallback (`OLLAMA_ENABLED=true`, `OLLAMA_MODEL`), supporting Google Gemini (`LLM_PROVIDER=gemini` behind `ALLOW_CLOUD_INFERENCE=true`), private Ollama (`LLM_PROVIDER=ollama`), and OpenAI-compatible HTTPS gateways (`LLM_PROVIDER=openai_compatible`). When every configured real provider is offline, quota-exhausted (`429`), or misconfigured, AI endpoints fail closed cleanly with structured HTTP `503` (`problem_type="ai/provider-unavailable"`) instead of fabricated answers (`R-13`, `R-14`).

## Diagnosis

1. Inspect `/ready` (`GET /ready`) and authenticated `/api/v1/ai/health` (`org:read`):
   - `model_adapter: unavailable` -> all configured primary, secondary, and optional fallback providers are unreachable, unconfigured, or quota-exhausted.
   - `model_adapter: gemini_secondary` / `ollama_secondary` / `ollama_fallback` -> primary tier degraded or quota-exhausted (`429`/`503`) and failover tier is actively serving.
   - `model_adapter: gemini_primary` / `ollama_primary` / `openai_compatible_primary` -> primary model healthy and active.
2. Inspect authenticated `/api/v1/speech/health` (`conv:read`) for STT status (`stub`, `faster_whisper`, or `http_whisper`) without loading Whisper weights.
3. Provider-specific checks:
   - **Ollama (`LLM_PROVIDER=ollama`):** Check host/tunnel connectivity for `OLLAMA_BASE_URL` (SSRF rules reject public un-allowlisted IPs via `LLMUnsafeUrlError`; private Docker aliases require `OLLAMA_ALLOWED_PRIVATE_HOSTS`).
   - **OpenAI-Compatible Cloud (`LLM_PROVIDER=openai_compatible`, e.g. Groq):** Verify `ALLOW_CLOUD_INFERENCE=true`, HTTPS `LLM_API_BASE_URL` (e.g. `https://api.groq.com/openai/v1`), valid `LLM_API_KEY` (check for upstream `401`/`403` auth rejection or `429` free-tier RPM/TPM quota limits), and non-Ollama `LLM_PRIMARY_MODEL` (e.g. `llama-3.3-70b-versatile`).
   - **HTTP Whisper (`STT_BACKEND=http_whisper`):** Verify `ALLOW_CLOUD_INFERENCE=true`, HTTPS `STT_API_URL` (e.g. `https://api.groq.com/openai/v1/audio/transcriptions`), valid `STT_API_KEY`, and normalized WAV payload <= 25 MB.

## Recovery

1. **Ollama:** Restore Ollama service / private tunnel, confirm models exist (`ollama list`), and wait `AI_CIRCUIT_OPEN_SECONDS` (default `60s`) for half-open recovery.
2. **Cloud / Groq:** Rotate invalid API key or wait for quota window reset (`429`), or immediately revert to zero-egress local/deterministic mode by setting `ALLOW_CLOUD_INFERENCE=false`, `LLM_PROVIDER=ollama`, `STT_BACKEND=stub` on the API service.
3. Confirm `/ready`, `/api/v1/ai/health`, `/api/v1/speech/health`, and `DemoStatusBanner` reflect the expected active mode on refresh.
