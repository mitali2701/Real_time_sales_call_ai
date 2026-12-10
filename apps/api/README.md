# CONVORA AI — FastAPI Backend (`apps/api/`)

Modular-monolith backend service built with FastAPI, Pydantic v2, SQLAlchemy 2 (async), and Alembic.

## Current Milestone State (`CNV-022` in M2)
- **Implemented (`M1 Complete` + `CNV-016`–`CNV-020`, `CNV-022`):**
  - FastAPI application wiring (`app/main.py`, `app/config.py`, `app/errors.py`, `app/deps.py`).
  - PostgreSQL foundation, RLS, and reversible Alembic migrations `0001_core_foundation` through `0012_document_chunks_vectors_fts`.
  - Knowledge parsers extending safe ingestion & hybrid retrieval to `.docx` (macro/XXE/bomb/external-link protected) and `.csv` (formula-neutralized) files (`app/knowledge/parsers/docx.py`, `csv.py`).
  - Hybrid pgvector HNSW + GIN `tsvector` RRF retrieval and calibrated abstention (`app/knowledge/retrieval.py`).
  - Resumable 7-step organization onboarding setup, branches, AI opt-in confirmation gate, and owner-controlled retention policies (`app/orgs/setup.py`).
  - Knowledge ingestion pipeline and PostgreSQL `FOR UPDATE SKIP LOCKED` job queue (`app/core/jobs.py`, `app/knowledge/*`) supporting `.txt` and `.pdf` uploads, S-04 safety checks, immutable document versions, and atomic active version switching.
  - Authoritative products, services & time-bound offers catalogue (`app/business/products.py`) enforcing `(org_id, sku)` uniqueness, active template `product_schema` validation, and composite FK `(org_id, product_id)` isolation on `offers`.
  - Versioned industry template catalogue (`app/business/templates/`): Pydantic v2 + JSON Schema validator with executable-content guard, 3 Class A templates (`general`, `car_showroom`, `mobile_retail`) and 7 Class B seeded templates (`ecommerce`, `education`, `real_estate`, `healthcare_admin`, `travel_hospitality`, `banking_support`, `b2b_services`), global `industry_templates`, tenant RLS `organization_settings` snapshot isolation, and `/api/v1/industry-templates` + `/api/v1/org/template*` endpoints.
  - Authentication lifecycle (`POST /api/v1/auth/register`, `GET /api/v1/auth/verify`, `POST /api/v1/auth/login`, `POST /api/v1/auth/mfa/verify`, `POST /api/v1/auth/switch-org`, `POST /api/v1/auth/password-reset/request` & `/forgot-password`, `POST /api/v1/auth/password-reset/confirm` & `/reset-password`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/logout-all`, `GET /api/v1/me`, `/api/v1/me/mfa/*`).
  - Optional TOTP Multi-Factor Authentication (`app/auth/mfa.py`) with AES-256-GCM envelope encryption (`DATA_ENCRYPTION_KEY`), replay-protected 6-digit TOTP codes, 10 single-use recovery codes, rate-limited challenge verification, and step-up checks.
  - Organizations, memberships, single-use hashed invitations, and canonical Section 6.3 7-role RBAC permission matrix (`app/orgs/*`, `app/core/permissions.py`) with automated unprotected-route CI guard.
  - Tenant isolation middleware, server-derived `TenantContext`, transaction-local `app.org_id` binding, `TenantScopedRepository` base class, catalogue-driven forced RLS policies, and AST raw-`text()` SQL guard (`app/core/tenancy.py`, `tests/tenancy/*`).
  - Append-only security & compliance audit logging service (`app/core/audit.py`) with metadata PII/secret redaction, fail-closed persistence for security events, and tenant-scoped `GET /api/v1/audit-logs` (`audit:read`).
  - Shared atomic PostgreSQL rate limiter (`app/core/rate_limit.py`) with right-to-left `TRUSTED_PROXIES` client IP validation plus reusable `rate_limit_dependency("upload" | "ai")` hooks.
- **M2–M5 Capabilities (AI/RAG, Live Calls, CRM, Analytics):** Scheduled in subsequent milestones.

See [`docs/api/README.md`](../../docs/api/README.md) for endpoint contracts, error responses, and configurable rate-limit defaults.

## Local Run & Test Commands

```powershell
# From apps/api/
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pytest
ruff check .
mypy app
```
