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
