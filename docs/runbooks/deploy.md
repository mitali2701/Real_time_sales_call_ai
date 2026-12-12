# Deployment Runbook (Render Free API + Neon + Cloudflare Pages)

## Architecture Rules (S-10 / Same-Site Cookies)

- PostgreSQL 16 + `pgvector` lives in Neon (private connection strings inside secret stores; port `5432` never exposed).
- FastAPI runs on Render (`infra/render.yaml`) with `APP_ENV=production`, `SESSION_COOKIE_SECURE=true`, `ALLOW_CLOUD_INFERENCE=false`.
- Cloudflare Pages serves `apps/web/dist/` and runs `apps/web/functions/api/[[path]].ts` + `health.ts` + `ready.ts` proxying to `API_ORIGIN` so `__Host-convora_sid` (`SameSite=Lax; HttpOnly; Secure`) remains first-party.

## Steps

1. **Pre-flight checks:** Ensure all GitHub CI workflows (`ci-api`, `ci-web`, `e2e`, `security`, `CodeQL`) are green on `dev`.
2. **Apply migrations (expand-before-deploy):**
   ```bash
   cd apps/api
   alembic upgrade head
   alembic current
   ```
3. **Deploy API (`convora-api`) & Web (`convora-web`):**
   - Automated via `.github/workflows/deploy-staging.yml` on merge to `dev` once `STAGING_URL` and environment secrets are configured.
   - Ensure `ALLOWED_ORIGINS` and `APP_BASE_URL` on Render match the exact Cloudflare Pages HTTPS origin.
4. **Verify readiness & headers (`AC-21`):**
   ```bash
   python infra/scripts/smoke_check.py --base-url https://<your-host> --wait-seconds 90
   ```
   Confirm `/health` returns `200`, `/ready` returns `200` (`database: ok`), and security headers match `apps/web/public/_headers`.
