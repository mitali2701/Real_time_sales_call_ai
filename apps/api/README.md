# CONVORA AI — FastAPI Backend (`apps/api/`)

Modular-monolith backend service built with FastAPI, Pydantic v2, SQLAlchemy 2 (async), and Alembic.

## Current Milestone State (`CNV-009`)
- **Implemented:** FastAPI application wiring (`app/main.py`, `app/config.py`, `app/errors.py`, `app/deps.py`), PostgreSQL foundation & RLS (`app/core/db.py`, `app/core/models.py`, Alembic `0001_core_foundation` & `0002_auth_email_tokens`), and CNV-009 authentication (`POST /api/v1/auth/register`, `GET /api/v1/auth/verify`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/me`) with Argon2id hashing, single-use verification tokens, HTTPS/console email transport, hashed server-side sessions in `__Host-convora_sid`, and CSRF/Origin/Fetch-Metadata guards.
- **Password reset, logout-all, rate limits (`CNV-010`), org RBAC (`CNV-011`), audit service (`CNV-013`), AI/RAG/CRM:** Scheduled in subsequent `M1`–`M5` tasks.

## Local Run & Test Commands

```powershell
# From apps/api/
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pytest
ruff check .
mypy app
```
