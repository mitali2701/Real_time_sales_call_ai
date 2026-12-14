# CONVORA AI — System Architecture

> **Project:** CONVORA AI (*Every Conversation. Smarter Decisions.*)  
> **Repository:** `mitali2701/Real_time_sales_call_ai`  
> **State:** Release Candidate `0.1.0` on `dev` (`M0`–`M5` complete, `M6` deployment/release finalizing)

---

## 1. Implemented Architecture (`0.1.0`)

CONVORA AI is implemented as a multi-tenant, local-first modular monolith with a strict strangler-migration boundary preserving the original Streamlit prototype under [`legacy/streamlit_prototype/`](../legacy/streamlit_prototype/).

```
[React 19 + TypeScript + Vite SPA (apps/web)]
        |  Same-origin HTTPS (/api/* via Cloudflare Pages proxy or Vite dev proxy)
        |  __Host-convora_sid (HttpOnly, SameSite=Lax, Secure) + X-CSRF-Token
        v
[FastAPI Modular Monolith (apps/api — 87 OpenAPI paths)]
   |           |               |                    |
   |           |               +---> [Speech: Magic-byte validator + ffmpeg + faster-whisper / gated http_whisper / stub + optional pyannote]
   |           +-------------------> [AI Router: SSRF-guarded Ollama or opt-in OpenAI-compat HTTPS -> Secondary -> Deterministic Fallback -> Escalate]
   |                                 [Hybrid RAG: pgvector HNSW (1024-dim) + GIN FTS via RRF + abstention calibration]
   +-------------------------------> [Postgres Job Queue (FOR UPDATE SKIP LOCKED) + Workflow Engine + Approvals]
   v
[PostgreSQL 16 + pgvector (40 ORM tables, Alembic 0001–0022, FORCE ROW LEVEL SECURITY under convora_app)]
```

### 1.1 Implemented Component Stack

| Layer | Technology & Key Modules | Verification |
|---|---|---|
| **Frontend (`apps/web/`)** | React 19, TypeScript, Vite 8, Tailwind CSS v4, React Router, TanStack Query, React Hook Form + Zod, CSP-safe SVG charts | ESLint, `tsc --noEmit`, Vitest, `vite build`, Playwright E2E + `@axe-core/playwright` (`F-08`–`F-10`) |
| **Backend API (`apps/api/`)** | FastAPI, Pydantic v2, SQLAlchemy 2 (async `asyncpg`), Alembic (`0001`–`0022`), 87 OpenAPI paths (`85` `/api/v1/*` + `/health`, `/ready`) | Ruff, Mypy, Pytest (`S-01`–`S-12`, `R-01`–`R-15`), PG 16 RLS integration & migration check |
| **Database & Multi-Tenancy** | PostgreSQL 16 + `pgvector` + `pgcrypto`; non-superuser `convora_app` (`NOBYPASSRLS`) with `FORCE ROW LEVEL SECURITY` and transaction-local `app.org_id` | `tests/integration/test_cnv*_postgres.py`, AST raw-SQL guard, `alembic check` |
| **Auth, RBAC & Audit** | Argon2id (`asyncio.to_thread`), `__Host-convora_sid` cookies, CSRF + `Origin` checks, 7-role/27-permission RBAC, AES-256-GCM TOTP MFA with dual-key DEK rotation, append-only sanitized `audit_logs`, PG HMAC rate limiter | `tests/auth/*`, `tests/security/*`, `tests/integration/test_cnv048_postgres.py` |
| **Speech & Consent** | Append-only consent records & withdrawal derived-data purge, self-contained 4s MediaRecorder chunk rotation, magic-byte validation, `ffmpeg` normalization (`-protocol_whitelist file`), `faster-whisper` / gated `http_whisper` / stub STT, `/api/v1/speech/health`, optional `pyannote` diarization | `tests/speech/*`, `tests/unit/test_stt_http_whisper.py`, `docs/evidence/CNV-030-der-evaluation.md` |
| **AI, RAG & Workflows** | Provider-neutral `LLMAdapter`, SSRF-guarded Ollama & opt-in OpenAI-compatible HTTPS clients, isolated-session daily quotas, prompt-injection delimiting, Luhn/PII masking, Sales Copilot, Support Assistant, CRM, Analytics/CSV exports, savepoint-safe workflows & human approvals | `tests/ai/*`, `tests/unit/test_openai_compat_adapter.py`, `tests/knowledge/*`, `tests/regression/test_r01_to_r15.py` |
| **Deployment Config** | Docker Compose locally (`infra/docker-compose.yml`); Render Free Docker API (`infra/render.yaml`), Cloudflare Pages same-site proxy (`apps/web/functions/_proxy.ts`), Neon PostgreSQL (`apps/api/app/core/db.py`) | Manifest & proxy unit tests, `infra/scripts/smoke_check.py`, live staging `deploy-staging.yml` & `zap-baseline.yml` |

---

## 2. Preserved Legacy Prototype (`legacy/streamlit_prototype/`)

The original single-user Streamlit prototype (formerly under `codebase/`) is preserved cleanly under [`legacy/streamlit_prototype/`](../legacy/streamlit_prototype/) with its own characterization test suite (`.github/workflows/legacy.yml`) and isolated dependencies so strangler-migration milestones never broke historical behavior.

For full design specifications and acceptance gates, see [`docs/blueprint/CONVORA_AI_Blueprint.md`](blueprint/CONVORA_AI_Blueprint.md) and [`docs/api/README.md`](api/README.md).
