# AI Model & Speech Outage / Fallback Runbook

## Overview
CONVORA AI routes inference through primary (`LLM_PRIMARY_MODEL`) -> secondary (`LLM_SECONDARY_MODEL`) -> deterministic rule-based fallback (`app/ai/fallback/rules.py`), supporting both private Ollama (`LLM_PROVIDER=ollama`) and explicit opt-in OpenAI-compatible HTTPS gateways (`LLM_PROVIDER=openai_compatible` behind `ALLOW_CLOUD_INFERENCE=true`, e.g. Groq). When any inference provider is offline, rate-limited (`429`), or misconfigured, API endpoints remain available without crashing (`R-13`, `R-14`).

## Diagnosis

1. Inspect `/ready` (`GET /ready`) and authenticated `/api/v1/ai/health` (`org:read`):
   - `model_adapter: deterministic_fallback` -> primary and secondary inference tiers are unreachable or misconfigured.
   - `model_adapter: ollama_secondary` / `openai_compatible_secondary` (`status: degraded`) -> secondary model is serving while primary is unavailable or circuit-broken.
   - `model_adapter: ollama_primary` / `openai_compatible_primary` (`status: healthy`) -> primary model active.
2. Inspect authenticated `/api/v1/speech/health` (`conv:read`) for STT status (`stub`, `faster_whisper`, or `http_whisper`) without loading Whisper weights.
3. Provider-specific checks:
   - **Ollama (`LLM_PROVIDER=ollama`):** Check host/tunnel connectivity for `OLLAMA_BASE_URL` (SSRF rules reject public un-allowlisted IPs via `LLMUnsafeUrlError`; private Docker aliases require `OLLAMA_ALLOWED_PRIVATE_HOSTS`).
   - **OpenAI-Compatible Cloud (`LLM_PROVIDER=openai_compatible`, e.g. Groq):** Verify `ALLOW_CLOUD_INFERENCE=true`, HTTPS `LLM_API_BASE_URL` (e.g. `https://api.groq.com/openai/v1`), valid `LLM_API_KEY` (check for upstream `401`/`403` auth rejection or `429` free-tier RPM/TPM quota limits), and non-Ollama `LLM_PRIMARY_MODEL` (e.g. `llama-3.3-70b-versatile`).
   - **HTTP Whisper (`STT_BACKEND=http_whisper`):** Verify `ALLOW_CLOUD_INFERENCE=true`, HTTPS `STT_API_URL` (e.g. `https://api.groq.com/openai/v1/audio/transcriptions`), valid `STT_API_KEY`, and normalized WAV payload <= 25 MB.

## Recovery

1. **Ollama:** Restore Ollama service / private tunnel, confirm models exist (`ollama list`), and wait `AI_CIRCUIT_OPEN_SECONDS` (default `60s`) for half-open recovery.
2. **Cloud / Groq:** Rotate invalid API key or wait for quota window reset (`429`), or immediately revert to zero-egress local/deterministic mode by setting `ALLOW_CLOUD_INFERENCE=false`, `LLM_PROVIDER=ollama`, `STT_BACKEND=stub` on the API service.
3. Confirm `/ready`, `/api/v1/ai/health`, `/api/v1/speech/health`, and `DemoStatusBanner` reflect the expected active mode on refresh.
