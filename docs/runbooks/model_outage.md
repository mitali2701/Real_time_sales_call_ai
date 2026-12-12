# AI Model Outage & Fallback Runbook

## Overview
CONVORA AI routes inference through primary Ollama (`LLM_PRIMARY_MODEL`) -> secondary Ollama (`LLM_SECONDARY_MODEL`) -> deterministic rule-based fallback (`app/ai/fallback/rules.py`). When Ollama restarts or goes offline, service endpoints remain available without crashing (`R-13`, `R-14`).

## Diagnosis

1. Inspect `/ready` (`GET /ready`) and authenticated `/api/v1/ai/health` (`org:read`):
   - `model_adapter: deterministic_fallback` -> primary and secondary inference tiers are unreachable.
   - `status: degraded` -> secondary model is serving while primary circuit breaker is open.
2. Check host/tunnel connectivity for `OLLAMA_BASE_URL` (remember SSRF rules reject public un-allowlisted IPs via `LLMUnsafeUrlError`; private Docker aliases require `OLLAMA_ALLOWED_PRIVATE_HOSTS`).

## Recovery

1. Restore Ollama service / private HTTPS tunnel and confirm models exist (`ollama list`).
2. Wait `AI_CIRCUIT_OPEN_SECONDS` (default `60s`) for half-open circuit probe recovery, or restart `convora-api` to reset circuit state immediately.
3. Confirm `/ready` reports `model_adapter: ollama_primary` and `DemoStatusBanner` updates cleanly on refresh.
