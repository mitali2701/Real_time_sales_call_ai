# Deployment Runbook (Render Free API + Neon + Cloudflare Pages)

## Architecture Rules (S-10 / Same-Site Cookies)

- PostgreSQL 16 + `pgvector` lives in Neon (private connection strings inside secret stores; port `5432` never exposed). `apps/api/app/core/db.py` normalizes Neon DSNs (`sslmode=require|verify-full`, `channel_binding=require`, `options=endpoint=...`) for `asyncpg` with `pool_recycle=300`.
- FastAPI runs on Render (`infra/render.yaml`) via `apps/api/Dockerfile` (binds dynamic `${PORT:-8000}`, includes `ffmpeg`) with `APP_ENV=production`, `SESSION_COOKIE_SECURE=true`, `ALLOW_CLOUD_INFERENCE=false`, `EMAIL_TRANSPORT=https`, `EMBEDDING_BACKEND=local`, and `STT_BACKEND=stub`.
- Cloudflare Pages serves `apps/web/dist/` and runs `apps/web/functions/api/[[path]].ts` + `health.ts` + `ready.ts` proxying to `API_ORIGIN` (configured as a Pages secret via `npx wrangler pages secret put API_ORIGIN --project-name=convora-ai-web`) so `__Host-convora_sid` (`SameSite=Lax; HttpOnly; Secure`) remains first-party.

## Steps

1. **Pre-flight checks:** Ensure all GitHub CI workflows (`ci-api`, `ci-web`, `e2e`, `security`, `CodeQL`) are green on `dev`.
2. **Apply migrations (expand-before-deploy) & verify non-superuser RLS role on Neon:**
   > [!CAUTION]
   > Do **NOT** pre-create `convora_app` in the Neon Console UI: roles created through the Neon Console inherit `neon_superuser` (`BYPASSRLS`), which silently disables PostgreSQL Row-Level Security. Let `alembic upgrade head` create `convora_app` via SQL (`NOBYPASSRLS`) first, then set its password via SQL.
   ```bash
   cd apps/api
   alembic upgrade head
   alembic current
   ```
   Set the password for `convora_app` on Neon (`DATABASE_URL` uses `convora_app`; `DATABASE_URL_MIGRATIONS` uses the Neon owner role) and verify `NOBYPASSRLS`:
   ```sql
   ALTER ROLE convora_app WITH PASSWORD '<strong-app-role-password>';
   SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'convora_app';
   -- Expected: rolsuper = f, rolbypassrls = f
   ```
3. **Configure Render & Cloudflare Pages secrets:**
   - Render (`convora-api`): set `DATABASE_URL`, `DATABASE_URL_MIGRATIONS`, `SECRET_KEY` (>=32 chars), `DATA_ENCRYPTION_KEY` (>=32 chars), `APP_BASE_URL` (exact Pages HTTPS origin), `ALLOWED_ORIGINS` (exact Pages HTTPS origin), `EMAIL_API_URL`, `EMAIL_API_KEY`, `EMAIL_FROM`, and `TRUSTED_PROXIES` (Render/Cloudflare ingress CIDRs).
   - **HTTPS Email Payload Contract (`apps/api/app/auth/email.py`):** `HttpsEmailSender` sends `Authorization: Bearer <EMAIL_API_KEY>` with JSON `{"from": "<EMAIL_FROM>", "to": ["<recipient>"], "subject": "...", "text": "..."}` — directly compatible with Resend (`EMAIL_API_URL=https://api.resend.com/emails`).
   - Cloudflare Pages (`convora-ai-web`): set `API_ORIGIN` secret pointing to the Render HTTPS origin (`https://<service>.onrender.com`). The Pages proxy (`apps/web/functions/_proxy.ts`) waits up to `55s` so Render Free cold starts succeed without premature `504` timeouts.
4. **Deploy API (`convora-api`) & Web (`convora-ai-web`):**
   - Automated via `.github/workflows/deploy-staging.yml` on merge to `dev` once `STAGING_URL` (repo or `staging` environment var) and secrets (`DATABASE_URL_MIGRATIONS`, `RENDER_DEPLOY_HOOK_URL`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`) are configured.
5. **Verify readiness & headers (`AC-21`):**
   ```bash
   python infra/scripts/smoke_check.py --base-url https://<your-host> --wait-seconds 90
   ```
   Confirm `/health` returns `200`, `/ready` returns `200` (`database: ok`), and security headers match `apps/web/public/_headers`.

---

## Staging Environment, E2E & OWASP ZAP Setup

Both `.github/workflows/deploy-staging.yml` and `.github/workflows/zap-baseline.yml` target the GitHub **`staging`** environment. Do **not** point `STAGING_URL` at a live production site with real customer data.

### Required GitHub `staging` Environment Variables & Secrets

| Name | Kind | Purpose |
|---|---|---|
| `STAGING_URL` | Environment Variable | Staging Cloudflare Pages HTTPS origin (e.g. `https://staging.convora-ai-web-staging.pages.dev`). |
| `CLOUDFLARE_PAGES_PROJECT` | Environment Variable (optional) | Staging project name (`convora-ai-web-staging`; defaults to `convora-ai-web`). |
| `DATABASE_URL_MIGRATIONS` | Environment Secret | Neon staging owner DSN used exclusively for `alembic upgrade head`. |
| `RENDER_DEPLOY_HOOK_URL` | Environment Secret | Render deploy hook URL for the staging API service. |
| `CLOUDFLARE_API_TOKEN` | Environment Secret (optional) | Scoped Cloudflare Pages edit token for publishing the `staging` branch bundle. |
| `CLOUDFLARE_ACCOUNT_ID` | Environment Secret (optional) | Cloudflare account ID paired with `CLOUDFLARE_API_TOKEN`. |

### Running Staging Verification & OWASP ZAP

1. After configuring the `staging` environment above, trigger `.github/workflows/deploy-staging.yml` (via `workflow_dispatch` or push to `dev`) to apply migrations, deploy, and run `infra/scripts/smoke_check.py`.
2. Trigger `.github/workflows/zap-baseline.yml` (automatically on `dev` push once `STAGING_URL` is set, or via `workflow_dispatch`) and inspect the uploaded `zap-baseline-report` artifact.
3. Authenticated Playwright E2E against staging (`apps/web/tests/e2e/vertical-slice.spec.ts`) must run only against an isolated staging database/environment, never against production.

### Cloudflare Pages vs. Unrelated Worker Integration

- Production & preview frontend deploys are served by **Cloudflare Pages** project `convora-ai-web` (`apps/web/wrangler.toml`, build root `apps/web`, output `dist`, Node `22.12.0`).
- This repository has **no** root `wrangler.toml` / `wrangler.json` / `wrangler.jsonc`. If a non-required `Workers Builds: real-time-sales-call-ai` check appears on PRs, it originates from a separate Cloudflare Dashboard Git integration and does not affect `convora-ai-web` Pages builds; removing or disconnecting it is an owner-only Dashboard action.

---

## Resend Email Modes (Zero-Cost Sandbox vs. Custom Domain)

### Free-Tier Sandbox Behavior (Current Default — Zero Cost)

- By default, Resend's sandbox sender (`EMAIL_FROM=onboarding@resend.dev`) requires **$0** and no custom domain or DNS setup, but only permits delivery to the Resend account owner's verified email address and returns HTTP `403` for all other recipients.
- When Resend rejects an external recipient (`403 validation_error` or sandbox rejection), `HttpsEmailSender` (`apps/api/app/auth/email.py`) raises `EmailSandboxRestrictedError` without logging PII, tokens, or owner emails. Auth registration/verification/reset (`apps/api/app/auth/service.py`) and team invitations (`apps/api/app/orgs/service.py`) fail closed with HTTP `503` (`problem_type="email-sandbox-restricted"`) **before committing** database changes and never render a false email-sent confirmation in the web UI.
- Public evaluators and visitors can explore the interactive product preview at `/demo` (`apps/web/src/pages/public/DemoPage.tsx`) with realistic synthetic data and **zero signup, login, or external email verification** required, while all authenticated routes (`/dashboard`, workspace data, and tenant RLS boundaries) remain strictly enforced.

### Optional Custom Domain Setup (When Ready for External Users)

To enable registration verification, password reset, and teammate invitations for arbitrary external email addresses:

1. **Add a custom domain in Resend Dashboard** (Domains -> Add Domain, e.g. `mail.yourdomain.com` or `yourdomain.com`).
2. **Publish the exact DNS records issued by Resend** at your DNS provider (Resend generates domain-specific **SPF/MX**, **DKIM (`TXT`)**, and optional **DMARC (`TXT`)** records — never invent or hardcode record values).
3. **Wait for Resend domain status = `Verified`**.
4. **Update Render (`convora-api`) environment variable:**
   - Set `EMAIL_FROM` to an address on the verified domain (e.g. `CONVORA AI <noreply@yourdomain.com>`).
   - Keep `EMAIL_TRANSPORT=https`, `EMAIL_API_URL=https://api.resend.com/emails`, and `EMAIL_API_KEY` stored only in Render secrets.
5. **Safe verification procedure:**
   - Register a controlled test account, confirm `202` on `/api/v1/auth/register` and `Delivered` in Resend Events.
   - Verify the email link points to the exact `APP_BASE_URL` HTTPS origin.
   - Confirm single-use verification (second submission of the same token fails) and token expiry (`EMAIL_VERIFICATION_TTL_HOURS=24`, `EMAIL_RESET_TTL_MINUTES=15`).
   - Confirm `apps/api/app/auth/email.py` logs only sanitized status/code/request_id without recipient email, API key, or verification tokens.

---

## Real AI Inference & Speech-to-Text Capabilities

### AI Inference (`apps/api/app/ai/adapters/`)

- **Current Render Free Deployment:** `ALLOW_CLOUD_INFERENCE=false`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`. Because Render Free provides 512 MB RAM and no co-located Ollama daemon, `/ready` reports `model_adapter: "deterministic_fallback"` and `/api/v1/ai/health` reports `status: "fallback"`.
- **Architecture:** `OllamaHttpLLMAdapter` enforces SSRF protection (`validate_private_ollama_url` allows loopback and explicit `OLLAMA_ALLOWED_PRIVATE_HOSTS` only), streaming connect/first-token/total timeouts (`LLM_CONNECT_TIMEOUT_SECONDS=3`, `LLM_FIRST_TOKEN_TIMEOUT_SECONDS=20`, `LLM_TOTAL_TIMEOUT_SECONDS=60`), circuit-breaker protection, and primary -> secondary -> deterministic fallback (`qwen3:8b` -> `gemma4:e4b` -> `phi3:mini`).
- **Enabling Live Local/Private AI Inference:** Host Ollama on a private network node with >= 8–16 GB RAM (or GPU), pull the configured models, and set `OLLAMA_BASE_URL` + `OLLAMA_ALLOWED_PRIVATE_HOSTS` in the API environment.
- **Enabling OpenAI-Compatible HTTPS Inference (Explicit Opt-In):** `OpenAICompatibleLLMAdapter` (`apps/api/app/ai/adapters/openai_compat.py`) supports any OpenAI-compatible `/v1/chat/completions` & `/v1/models` gateway (e.g. Groq, OpenRouter, Mistral, Together, or HTTPS vLLM/LiteLLM) strictly behind `ALLOW_CLOUD_INFERENCE=true`, `LLM_PROVIDER=openai_compatible`, HTTPS-only SSRF-checked `LLM_API_BASE_URL`, `LLM_API_KEY` stored only in environment secrets, and an explicit non-Ollama `LLM_PRIMARY_MODEL` (plus optional `LLM_SECONDARY_MODEL` / `LLM_FALLBACK_MODEL`). When `LLM_PROVIDER=openai_compatible`, environment model identifiers take explicit precedence over Ollama-seeded `model_configs` rows while preserving per-task database timeouts and `num_ctx`. Cloud inference remains disabled by default (`ALLOW_CLOUD_INFERENCE=false`) until explicitly authorized.

### Speech-to-Text (`apps/api/app/speech/transcriber.py`)

- **Current Render Free Deployment:** `STT_BACKEND=stub` (`DeterministicStubTranscriber`) because `faster-whisper` weights (`small` ~500 MB / `tiny` ~75 MB) exceed Render Free 512 MB RAM limits.
- **Audio & Privacy Controls:** `apps/api/app/speech/normalizer.py` normalizes uploads via `ffmpeg -protocol_whitelist file` to 16 kHz mono WAV (`MAX_AUDIO_BYTES=50 MB`, `MAX_AUDIO_MINUTES=45`, `FFMPEG_TIMEOUT_SECONDS=30`), offloaded via `asyncio.to_thread`. Consent (`recording` + `transcription`) is re-verified inside the worker, card/ID digits are masked in transcripts and word timestamps, and temporary audio is deleted immediately unless org retention is enabled.
- **Enabling Real STT:** Deploy on a worker/container with >= 2 GB RAM, install `faster-whisper`, and set `STT_BACKEND=faster_whisper` (`WHISPER_MODEL_SIZE=small`, `WHISPER_FALLBACK_MODEL_SIZE=tiny`, `WHISPER_DEVICE=cpu`, `WHISPER_COMPUTE_TYPE=int8`). Alternatively, for low-RAM containers with explicit cloud authorization, `HttpWhisperTranscriber` (`apps/api/app/speech/transcriber.py`) supports an OpenAI-compatible HTTPS `/audio/transcriptions` gateway strictly behind `ALLOW_CLOUD_INFERENCE=true`, `STT_BACKEND=http_whisper`, SSRF-checked `STT_API_URL`, and `STT_API_KEY`. `GET /api/v1/speech/health` reports active STT mode honestly without loading weights. Do not represent `STT_BACKEND=stub` as live speech transcription.
