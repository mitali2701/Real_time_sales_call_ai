# CONVORA AI

**Every Conversation. Smarter Decisions.**

> **Repository:** [`mitali2701/Real_time_sales_call_ai`](https://github.com/mitali2701/Real_time_sales_call_ai)  
> **Release Target:** `0.1.0` (Milestones M0–M5 merged on `dev`; M6 Release & Deployment finalizing)  
> **License:** [MIT License](LICENSE)

---

## Overview

**CONVORA AI** is a multi-tenant, local-first AI conversation intelligence, grounded knowledge retrieval, light CRM, support, and human-approved workflow platform built via strangler migration from the original single-user Streamlit prototype (preserved under [`legacy/streamlit_prototype/`](legacy/streamlit_prototype/)).

Key architectural guarantees verified in the codebase and CI:
- **PostgreSQL 16 + pgvector + Forced Row-Level Security (RLS):** Shared-schema multi-tenancy with server-derived `TenantContext` (`FORCE ROW LEVEL SECURITY` on all tenant-scoped tables under non-superuser `convora_app` role).
- **Cookie Sessions, Argon2id & TOTP MFA:** `__Host-` session cookies (`HttpOnly`, `SameSite=Lax`, CSRF + `Origin` protection), database-backed rate limits, optional TOTP MFA with AES-256-GCM encrypted secrets, and append-only audit logs with secret/PII masking.
- **Grounded Real-Provider AI Chain & Fail-Closed Design:** Provider-neutral `LLMAdapter` supporting Google Gemini free-tier primary (`gemini-3.8-flash`) -> secondary (`gemini-3.5-flash-lite`) -> optional SSRF-guarded Ollama fallback (`LLMUnsafeUrlError`), per-org daily token/request quotas, prompt-injection delimiting, calibrated hybrid RAG (`bge-m3` cosine + PostgreSQL FTS via RRF), and honest HTTP `503` unavailability when every real provider is offline (never fabricating AI output).
- **Configuration-Driven Industry Templates:** Versioned 12-section JSON Schema templates with tenant-isolated snapshots (`general`, `car_showroom`, and `mobile_retail` as Class A end-to-end workflows; 7 additional Class B seeded templates).

---

## Quick Start — Run the Complete Stack from Scratch

Full platform prerequisites and Windows/Linux details: [`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md).

### Prerequisites

- **Docker & Docker Compose** (runs PostgreSQL 16 + `pgvector` and optional API container)
- **Python 3.12+** (tested on Python 3.12 CI and Python 3.13 Windows)
- **Node.js 22+** and `npm`
- **FFmpeg** (required for MP3/M4A/WebM audio decoding; synthetic WAV uploads work without it)
- **AI Provider (Free-Tier Gemini or Local Ollama):** configure free-tier `GEMINI_API_KEY` (`LLM_PROVIDER=gemini`, `ALLOW_CLOUD_INFERENCE=true`) or pull local `qwen3:8b` / `gemma4:e4b` via Ollama; if all real providers are offline, `/ready` reports `model_adapter: unavailable` and live AI endpoints fail closed with HTTP `503` rather than generating fake responses.

### 1. Start PostgreSQL 16 + pgvector

From the repository root (`CONVORA_AI/`):

```bash
cp .env.example .env
# Edit .env and set strong random hex values for SECRET_KEY and DATA_ENCRYPTION_KEY
docker compose -f infra/docker-compose.yml up -d db
```

### 2. Set up the Backend (`apps/api/`)

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate

pip install -r apps/api/requirements.lock
```

Run database migrations (as owner/migration role) and ensure the non-superuser `convora_app` runtime role has its configured password:

```bash
cd apps/api
export DATABASE_URL_MIGRATIONS="postgresql+asyncpg://postgres:change-me-local-only@127.0.0.1:5432/convora"
export DATABASE_URL="postgresql+asyncpg://convora_app:change-me-local-only@127.0.0.1:5432/convora"
export SECRET_KEY="<64-hex-chars>"
export DATA_ENCRYPTION_KEY="<64-hex-chars>"
export APP_ENV="local"
export SESSION_COOKIE_SECURE="false"

alembic upgrade head
```

If using a custom password for `convora_app` locally, update the role once inside Postgres:

```bash
docker compose -f ../../infra/docker-compose.yml exec db \
  psql -U postgres -d convora -c "ALTER ROLE convora_app WITH PASSWORD 'change-me-local-only';"
```

Start the FastAPI backend:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify health & readiness:
- `GET http://127.0.0.1:8000/health` -> `200 {"status": "ok", ...}`
- `GET http://127.0.0.1:8000/ready` -> `200 {"status": "ready", "database": "ok", "model_adapter": "..."}`
- Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

### 3. Start the Frontend (`apps/web/`, [`apps/web/package.json`](apps/web/package.json))

In a second terminal:

```bash
cd apps/web
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Vite proxies `/api`, `/health`, and `/ready` to `http://127.0.0.1:8000` automatically.

### 4. Seed Synthetic Industry Demo Data *(Optional)*

After creating an organization via `/register` and verifying via console email outbox (`EMAIL_TRANSPORT=console`), list or seed synthetic demo packs idempotently:

```bash
cd apps/api
python -m app.business.seeds --list-industries
python -m app.business.seeds --org-id <ORG_UUID> --actor-user-id <USER_UUID> --industry car_showroom
```

---

## Verification & Test Suites

Run from `apps/api/`:

```bash
ruff check .
mypy app
pytest --cov=app --cov-fail-under=80 -v        # includes security (S-01..S-12), regression (R-01..R-15) & PG16 RLS when DATABASE_URL_MIGRATIONS is set
pytest tests/security -v
pytest tests/regression -v
```

Run from `apps/web/`:

```bash
npm run lint
npm run typecheck
npm test
npm run build
npm run test:e2e:vertical   # requires live API + Postgres (see .github/workflows/e2e.yml)
```

Run legacy Streamlit characterization tests from repo root:

```bash
pip install -r legacy/streamlit_prototype/requirements-dev.txt
python -m pytest legacy/streamlit_prototype/tests -v -rxX
```

---

## Feature Status Matrix (Class A – E)

Classification strictly reflects code and verification currently committed on `dev` (`0.1.0`):

| Area | Class | Verified State |
|---|---|---|
| **Auth, Sessions, MFA, RBAC & Audit Logs** (`CNV-009`–`CNV-015`) | **Class A** | Cookie sessions (`__Host-`), Argon2id, 7-role/27-permission RBAC, PostgreSQL 16 `FORCE ROW LEVEL SECURITY`, AES-256-GCM TOTP MFA, append-only sanitized audit log, CSRF/Origin checks. |
| **Templates (`general`, `car_showroom`, `mobile_retail`) & Onboarding** (`CNV-016`–`CNV-017`) | **Class A** | JSON Schema validated templates, immutable tenant snapshots, 7-step resumable wizard, branch config, explicit `"ENABLE CLOUD INFERENCE"` cloud opt-in gate, retention policies. |
| **Products, Offers & Knowledge Base Hybrid RAG** (`CNV-018`–`CNV-022`) | **Class A** | Catalogue CRUD + offer windows, `.txt`/`.pdf`/`.docx`/`.csv` upload validation (XXE/zip-bomb/formula sanitization), Postgres job queue (`FOR UPDATE SKIP LOCKED`), pgvector + FTS RRF search. |
| **Consent, Speech Pipeline, Analysis & Copilot** (`CNV-023`–`CNV-029`, `CNV-031`–`CNV-032`) | **Class A** | Consent gate & withdrawal purge, audio magic-byte validation, Whisper/fallback transcription, structured PII-masked analysis, LLM router/circuit-breaker/fallback, Sales Copilot confirm-to-create-lead. |
| **CRM, Real Dashboard, Support Tickets, AI Assistant, Analytics & Workflows** (`CNV-033`–`CNV-039`, `CNV-042`) | **Class A** | Customers, leads, tasks, tags, SQL dashboard counts, CSV-injection-safe analytics exports, support tickets & handoff, KB+catalogue grounded assistant, replay-safe workflow engine & human-only approvals. |
| **Security, Regression & Accessibility Suites** (`CNV-040`–`CNV-041`, `CNV-045`) | **Class A** | `S-01`–`S-12` security suite, `R-01`–`R-15` regression suite, Playwright vertical slice + `@axe-core/playwright` WCAG 2.0/2.1 AA scans (`F-08`–`F-10`), CodeQL, Gitleaks, dependency review, SBOM. |
| **Deployment Config & Staging Workflow** (`CNV-043`–`CNV-044`) | **Class A** | `infra/render.yaml` Blueprint, Cloudflare Pages same-site `/api` proxy & `_headers`, `/ready` DB+AI probe, `DemoStatusBanner`, `.github/workflows/deploy-staging.yml`, `zap-baseline.yml`, `infra/scripts/smoke_check.py` — live isolated staging verified (`docs/reports/STAGING_DEPLOYMENT_SECURITY_REPORT.md`). |
| **Seeded Class B Industry Templates** (`CNV-016`) | **Class B** | `ecommerce`, `education`, `real_estate`, `healthcare_admin`, `travel_hospitality`, `banking_support`, `b2b_services` seeded with schema definitions and disclaimers (`healthcare_admin`, `banking_support`); domain-specific custom workflows beyond core templates are not built. |
| **Speaker Diarization Engine** (`CNV-030`) | **Class B** | Verified against AMI multi-speaker evaluation sample at `16.80%` DER (`0.25s` NIST collar; `20.81%` strict `0.0s` collar — see `docs/evidence/CNV-030-der-evaluation.md`); CI runs stub backend without gated `pyannote` weights / `HF_TOKEN`. |
| **Live SIP Dialer & Email/Calendar Sync** (`AppShell` UI) | **Class C / D** | Intentionally disabled non-interactive roadmap rows labelled **`Not yet available`** (`F-10`). No telephony/SIP or external email/calendar OAuth integration exists. |
| **Compliance Certifications (SOC 2 / ISO 27001 / HIPAA / PCI-DSS)** | **Class E** | **Not implemented / not claimed.** Only technical controls aligned with OWASP ASVS architectural hygiene are documented in [`docs/security/asvs.md`](docs/security/asvs.md). |

---

## Documentation & Runbooks

- **Architecture Overview:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) & Blueprint [`docs/blueprint/CONVORA_AI_Blueprint.md`](docs/blueprint/CONVORA_AI_Blueprint.md)
- **Development Setup:** [`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md)
- **API Route Reference:** [`docs/api/README.md`](docs/api/README.md) (`92` OpenAPI route paths: `90` `/api/v1/*` + `/health` + `/ready`)
- **Security Controls & ASVS Notes:** [`docs/security/asvs.md`](docs/security/asvs.md), [`docs/security/ci-gates.md`](docs/security/ci-gates.md)
- **Operational Runbooks:** [`docs/runbooks/rollback.md`](docs/runbooks/rollback.md), [`docs/runbooks/README.md`](docs/runbooks/README.md)
- **Live GitHub Status Tracker:** [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md)

---

## Known Limitations

1. **Staging Live; Production Promotion & Zero-Cost Free-Tier Email Sandbox Scope:** Isolated staging (`convora-ai-web-staging`, `convora-api-staging`, Neon `convora-staging-ci`) is deployed and automated via `.github/workflows/deploy-staging.yml` and `zap-baseline.yml`. In free-tier operation without a paid custom domain, outbound email runs on Resend sandbox (`EMAIL_FROM=onboarding@resend.dev`), which only delivers to the Resend account owner's verified email and fails closed with HTTP `503` (`email-sandbox-restricted`, rolling back uncommitted registration/invitation rows and showing no false success banner) for external addresses. Visitors can evaluate workflows immediately without email signup via the read-only `/demo` experience (`apps/web/src/pages/public/DemoPage.tsx`). Full general external email delivery awaits owner custom-domain verification.
2. **AI Provider Configuration & Free-Tier STT Scope:** Live generative AI routes require either `GEMINI_API_KEY` (`LLM_PROVIDER=gemini`, `ALLOW_CLOUD_INFERENCE=true`) or a private/tunneled Ollama host (`OLLAMA_ENABLED=true`). When no real AI provider is configured (e.g., current unpromoted production), `/ready` reports `model_adapter: unavailable` and live AI endpoints return an honest `503` error instead of canned text, while public `/demo` presents explicitly labeled sample previews. On Render Free (512 MB RAM), speech transcription runs in honest `stub` mode (`/api/v1/speech/health`) unless an HTTPS Whisper endpoint (`STT_BACKEND=http_whisper`) or >= 2 GB `faster_whisper` worker is attached.
3. **Diarization in Container CI:** Real `pyannote` diarization requires an authorized `HF_TOKEN` and model download; default Compose/CI runs `DIARIZATION_BACKEND=stub` while preserving speaker role correction APIs.
4. **In-App Notifications & Browser Audio:** Audio upload + self-contained segmented MediaRecorder chunk capture works over HTTPS / localhost; external email delivery defaults to console JSONL outbox locally (`EMAIL_TRANSPORT=console`) and requires an HTTPS email provider (`EMAIL_TRANSPORT=https` + `EMAIL_API_URL`/`EMAIL_API_KEY`) outside `local`/`test`.
5. **No Regulatory Certification Claimed:** CONVORA AI `0.1.0` makes no claim of HIPAA, PCI-DSS, GDPR formal certification, or SOC 2 compliance.

---

## License

Verified in [`LICENSE`](LICENSE): **MIT License**, Copyright (c) 2025 `mitali2701`.
