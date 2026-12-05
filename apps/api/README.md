# CONVORA AI — FastAPI Backend (`apps/api/`)

Modular-monolith backend service built with FastAPI, Pydantic v2, SQLAlchemy 2 (async), and Alembic.

## Current Milestone State (`CNV-005`)
- **Implemented:** Application skeleton (`app/main.py`, `app/config.py`, `app/errors.py`, `app/deps.py`), domain module package layout matching Blueprint Section 5.3, `/health` and `/api/v1/health` liveness endpoints, `/ready` readiness stub, and unit tests.
- **Database foundation & core migrations (`CNV-007`):** Scheduled in the next task.
- **Authentication, RBAC, tenancy, RAG, AI adapters, CRM:** Scheduled in Milestones `M1`–`M5`.

## Local Run & Test Commands

```powershell
# From apps/api/
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pytest
ruff check .
mypy app
```
