# Deployment & Rollback Notes (CNV-044)

## Rollback Order

1. **Freeze automated rollouts** if staging `/ready` or post-deploy smoke tests fail.
2. **Revert application runtime first (before touching the database):**
   - **Render Free API (`convora-api`):** In Render Dashboard -> **Events / Deploys**, select the previous known-good deploy and trigger **Rollback to this deploy**.
   - **Cloudflare Pages (`convora-ai-web`):** In Cloudflare Pages -> **Deployments**, choose the previous verified deployment and run **Rollback to this deployment** (this restores both static `dist/` assets and `functions/` same-site proxy code atomically).
3. **Database Schema Handling (Expand-then-Contract):**
   - Migrations run via `alembic upgrade head` **before** activating new code in `.github/workflows/deploy-staging.yml`.
   - Backward-compatible additive migrations (new nullable columns, new tables, new indexes) should remain applied while rolling back application code.
   - Only run `alembic downgrade <previous_rev>` if an emergency requires reversing a schema change **and** no destructive data loss occurs; capture a PostgreSQL backup before any manual downgrade.
4. **Verify Recovery:**
   - Run post-rollback smoke check:
     ```bash
     python infra/scripts/smoke_check.py --base-url https://<your-staging-host> --wait-seconds 90
     ```
   - Confirm `/health` returns `200`, `/ready` returns `200` with `"database": "ok"`, and security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`) are present.
