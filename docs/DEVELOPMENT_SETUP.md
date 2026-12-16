# Development Setup Guide

This guide covers setting up, migrating, running, and testing **CONVORA AI** (`apps/api`, `apps/web`, `infra/docker-compose.yml`, and `legacy/streamlit_prototype/`).

---

## 1. Prerequisites

- **Git** (`git --version`)
- **Python 3.12+** (CI runs Python 3.12; Windows local `.venv` verified on Python 3.13)
- **Node.js 22+** and **npm**
- **Docker Desktop / Docker Engine** with Compose v2 (`docker compose`)
- **FFmpeg** *(optional locally for `.mp3`/`.m4a`/`.webm` audio normalization; `.wav` files work directly)*
- **Ollama / Gemini API Key** *(optional for live AI)* — pull a local Ollama model or configure a free-tier `GEMINI_API_KEY`; live AI endpoints fail closed with `503` when no real provider is active rather than returning fake text

> [!NOTE]
> On Windows, if `git` or `gh` are installed inside Visual Studio / GitHub CLI bundles, ensure their `cmd`/`bin` directories are present in your PowerShell `$env:PATH`.

---

## 2. Clone & Environment Setup

```bash
git clone https://github.com/mitali2701/Real_time_sales_call_ai.git
cd Real_time_sales_call_ai
cp .env.example .env
```

Generate local secrets (never commit `.env` or share secrets):

```python
python -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32)); print('DATA_ENCRYPTION_KEY=' + secrets.token_hex(32))"
```

Key runtime variables consumed by [`apps/api/app/config.py`](../apps/api/app/config.py):

| Variable | Local Value | Notes |
|---|---|---|
| `APP_ENV` | `local` | Rejects placeholder keys & requires Secure cookies when non-local/test. |
| `DATABASE_URL` | `postgresql+asyncpg://convora_app:<pass>@127.0.0.1:5432/convora` | Non-superuser app role subject to PostgreSQL `FORCE ROW LEVEL SECURITY`. |
| `DATABASE_URL_MIGRATIONS` | `postgresql+asyncpg://postgres:<pass>@127.0.0.1:5432/convora` | Superuser/owner DSN used exclusively for Alembic migrations & RLS integration tests. |
| `SECRET_KEY` | 64 hex chars | Session & HMAC rate-limit bucket signing key. |
| `DATA_ENCRYPTION_KEY` | 64 hex chars | AES-256-GCM TOTP envelope encryption key. |
| `SESSION_COOKIE_SECURE` | `false` (HTTP localhost) | Must be `true` outside `local`/`test`. |
| `EMAIL_TRANSPORT` | `console` | Writes verification/reset links to console/JSONL outbox locally. |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Private/loopback allow-listed Ollama endpoint. |
| `ALLOW_CLOUD_INFERENCE` | `false` | Cloud inference disabled by default. |

---

## 3. PostgreSQL 16 + pgvector & Alembic Migrations

Start PostgreSQL 16 (`pgvector/pgvector:pg16`, bound only to `127.0.0.1:5432`):

```bash
docker compose -f infra/docker-compose.yml up -d db
```

Install pinned backend dependencies into `.venv`:

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r apps/api/requirements.lock
```

Apply all Alembic migrations (`0001` through `0022`) and verify ORM parity:

```bash
cd apps/api
alembic upgrade head
alembic check
```

Ensure `convora_app` has the password configured in `DATABASE_URL`:

```bash
docker compose -f infra/docker-compose.yml exec db \
  psql -U postgres -d convora -c "ALTER ROLE convora_app WITH PASSWORD 'change-me-local-only';"
```

---

## 4. Running the API & Web Frontend

**Terminal 1 — FastAPI backend (`apps/api`):**

```bash
cd apps/api
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — React / Vite SPA (`apps/web`):**

```bash
cd apps/web
npm ci
npm run dev
```

Navigate to `http://127.0.0.1:5173`. Vite proxies `/api/*`, `/health`, and `/ready` to `http://127.0.0.1:8000`.

### Optional Full-Stack Docker Compose

```bash
docker compose -f infra/docker-compose.yml up --build
```

---

## 5. Running Test Suites

### Backend (`apps/api/`)

```bash
ruff check .
mypy app
pytest --cov=app --cov-fail-under=80 -v
```

- When `DATABASE_URL_MIGRATIONS` is configured against PostgreSQL 16 with migrations applied, `pytest` automatically executes PostgreSQL RLS & transaction integration tests (`tests/integration/test_cnv*_postgres.py`). Without a live Postgres DSN, those PG-specific tests skip cleanly while unit, security (`S-01`–`S-12`), and regression (`R-01`–`R-15`) suites run in full.

### Frontend (`apps/web/`)

```bash
npm run lint
npm run typecheck
npm test
npm run build
```

Playwright end-to-end + Axe WCAG (`F-08`–`F-10`):

```bash
npx playwright install --with-deps chromium
npm run test:e2e:vertical
```

### Legacy Prototype (`legacy/streamlit_prototype/`)

```bash
pip install -r legacy/streamlit_prototype/requirements-dev.txt
python -m pytest legacy/streamlit_prototype/tests -v -rxX
streamlit run legacy/streamlit_prototype/app.py
```

---

## 6. Troubleshooting

| Issue | Resolution |
|---|---|
| `permission denied` or empty query results under Postgres | Confirm migrations (`alembic upgrade head`) ran, `ALTER ROLE convora_app` password matches `DATABASE_URL`, and tenant context (`app.org_id`) is active inside `tenant_session_scope`. |
| `ValueError: A non-placeholder SECRET_KEY ... is required` | Never use `replace-with...` or `local-dev-only...` values when `APP_ENV` is not `local` or `test`. |
| `/ready` returns `200` with `model_adapter: deterministic_fallback` | Ollama is not reachable on `OLLAMA_BASE_URL`; deterministic rule-based AI fallback is intentionally active. |
| Email verification link not arriving locally | With `EMAIL_TRANSPORT=console`, check backend stdout or the configured `EMAIL_CONSOLE_OUTBOX_PATH` JSONL file. |
| External signup/invite returns `503` in deployed Free Beta | Hosted staging/production runs Resend sandbox (`onboarding@resend.dev`) at $0 without a custom verified domain, so external recipients are rejected before DB commit (`email-sandbox-restricted`). Use an owner-verified test email or explore `/demo` without signup. |
