# CONVORA AI — FastAPI Backend (`apps/api/`)

Modular-monolith backend service built with FastAPI, Pydantic v2, SQLAlchemy 2 (async), and Alembic.

## Current Milestone State (`CNV-011`)
- **Implemented (`CNV-007` + `CNV-009` + `CNV-010` + `CNV-011`):**
  - FastAPI application wiring (`app/main.py`, `app/config.py`, `app/errors.py`, `app/deps.py`).
  - PostgreSQL foundation, RLS, and reversible Alembic migrations `0001_core_foundation`, `0002_auth_email_tokens`, `0003_auth_rate_limits`, and `0004_org_invitations` (`invitations`).
  - Authentication lifecycle (`POST /api/v1/auth/register`, `GET /api/v1/auth/verify`, `POST /api/v1/auth/login`, `POST /api/v1/auth/switch-org`, `POST /api/v1/auth/password-reset/request` & `/forgot-password`, `POST /api/v1/auth/password-reset/confirm` & `/reset-password`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/logout-all`, `GET /api/v1/me`).
  - Organizations, memberships, single-use hashed invitations, and canonical Section 6.3 7-role RBAC permission matrix (`app/orgs/*`, `app/core/permissions.py`) with automated unprotected-route CI guard.
  - Shared atomic PostgreSQL rate limiter (`app/core/rate_limit.py`) with right-to-left `TRUSTED_PROXIES` client IP validation plus reusable `rate_limit_dependency("upload" | "ai")` hooks.
- **Tenant RLS suite (`CNV-012`), audit service (`CNV-013`), web auth UI (`CNV-014`), MFA (`CNV-015`), AI/RAG/CRM:** Scheduled in subsequent issues.

See [`docs/api/README.md`](../../docs/api/README.md) for endpoint contracts, error responses, and configurable rate-limit defaults.

## Local Run & Test Commands

```powershell
# From apps/api/
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pytest
ruff check .
mypy app
```
