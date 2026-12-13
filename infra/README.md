# Infrastructure (`infra/`)

Container orchestration, reverse-proxy config, staging deployment manifests, and operational verification scripts for **CONVORA AI**.

- **`infra/docker-compose.yml`:** Local PostgreSQL 16 + `pgvector` (`127.0.0.1:5432`) and FastAPI container (`127.0.0.1:8000`) with healthchecks, used for local development and Playwright vertical-slice E2E CI (`.github/workflows/e2e.yml`).
- **`infra/render.yaml`:** Render Free Docker Blueprint for `convora-api` (`APP_ENV=production`, `EMAIL_TRANSPORT=https`, `EMBEDDING_BACKEND=local`, `STT_BACKEND=stub`, `healthCheckPath: /ready`, dynamic `${PORT:-8000}`).
- **`infra/nginx.web.conf`:** Self-hosted Nginx reverse-proxy configuration with strict CSP and security headers.
- **`infra/scripts/smoke_check.py`:** Post-deployment cold-start-aware `/health`, `/ready`, and security-header verification tool invoked by `.github/workflows/deploy-staging.yml`.

See [`docs/runbooks/deploy.md`](../docs/runbooks/deploy.md) and [`docs/runbooks/rollback.md`](../docs/runbooks/rollback.md) for deployment and rollback procedures.
