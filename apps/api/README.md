# CONVORA AI — FastAPI Backend (`apps/api/`)

Modular-monolith backend service built with FastAPI, Pydantic v2, SQLAlchemy 2 (async `asyncpg`), and Alembic.

## Implemented Capabilities (`0.1.0` — `M0`–`M6`)

- **Core, Database & Tenancy (`app/main.py`, `app/config.py`, `app/core/`):**
  - PostgreSQL 16 + `pgvector` ORM (`40` tables) and reversible Alembic migrations `0001_core_foundation` through `0022_audit_fk_indexes_hardening`.
  - Neon/cloud `asyncpg` DSN normalization (`sslmode=require|verify-ca|verify-full`, `channel_binding` stripping, `options` translation, `pool_recycle=300`).
  - `FORCE ROW LEVEL SECURITY` under non-superuser `convora_app` (`NOBYPASSRLS`), `TenantContextMiddleware`, AST raw-SQL guard, append-only sanitized `audit_logs`, and atomic PostgreSQL HMAC rate limiting (`TRUSTED_PROXIES`).
  - PostgreSQL `FOR UPDATE SKIP LOCKED` job queue (`app/core/jobs.py`) with tenant-scoped inline execution (`claim_job_by_id`).
- **Identity, Orgs & RBAC (`app/auth/`, `app/orgs/`):**
  - Cookie sessions (`__Host-convora_sid`, `HttpOnly`, `SameSite=Lax`, CSRF + `Origin`), Argon2id (`asyncio.to_thread`), email verification, password reset, AES-256-GCM TOTP MFA with zero-downtime dual-key DEK rotation (`CNV-048`).
  - Organizations, memberships, single-use hashed invitations, 7-role/27-permission RBAC matrix with recursive unprotected-route guard, and 7-step resumable onboarding wizard (`branches`, cloud AI opt-in gate, retention policies).
- **Business Configuration, Catalogue & Hybrid RAG (`app/business/`, `app/knowledge/`):**
  - 10 JSON Schema validated industry templates (Class A: `general`, `car_showroom`, `mobile_retail`; 7 Class B seeded including `banking_support` and `healthcare_admin`), tenant snapshot isolation, authoritative products/offers catalogue, and synthetic demo seed CLI (`python -m app.business.seeds`).
  - Safe `.txt`/`.pdf`/`.docx`/`.csv` parsing (XXE/zip-bomb/formula guards), immutable document versions, and `pgvector` HNSW + GIN FTS RRF hybrid retrieval with calibrated abstention.
- **Consent, Speech & AI Pipeline (`app/consent/`, `app/speech/`, `app/conversations/`, `app/ai/`):**
  - Append-only consent records, withdrawal derived-data purge preserving consent proof, retention purge protecting Knowledge Base files.
  - Magic-byte audio validation, `ffmpeg` normalization (`-protocol_whitelist file`), `faster-whisper`/stub transcription, optional `pyannote` diarization + speaker role correction, structured `ConversationAnalysisV1`, and grounded `SalesCopilot`.
  - SSRF-guarded Ollama `LLMAdapter`, `ModelRouter` (primary -> secondary -> deterministic fallback -> escalate), isolated-session daily quotas, prompt-injection delimiting, and PII masking.
- **CRM, Support, Analytics & Automation (`app/crm/`, `app/support/`, `app/analytics/`, `app/workflows/`):**
  - Customers, leads, tasks, activity timeline, polymorphic tags (with `sales` ownership isolation and active-member validation).
  - Support tickets, human handoff confirmation, grounded AI Customer Assistant (`/assistant/ask`), SQL dashboard summary, time-series analytics, formula-safe audited CSV exports, savepoint-safe workflows, and atomic human approvals.

See [`docs/api/README.md`](../../docs/api/README.md) for all `86` OpenAPI endpoint contracts.

## Local Run & Verification

```bash
# From apps/api/
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
ruff check .
mypy app
pytest --cov=app --cov-fail-under=80 -v
```
