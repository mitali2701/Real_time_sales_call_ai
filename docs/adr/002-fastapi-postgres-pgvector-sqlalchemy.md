# ADR-002: FastAPI + PostgreSQL 16+ (`pgvector`) + SQLAlchemy 2 + Alembic (Blueprint D2, D8)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D2`, `D8`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 5.1–5.2](../blueprint/CONVORA_AI_Blueprint.md#51-architectural-style), [Section 11](../blueprint/CONVORA_AI_Blueprint.md#11-database-and-dbms-architecture), [Diagrams `d02_fe_be.mmd`](../blueprint/diagrams/d02_fe_be.mmd), [`d14a_er_core.mmd`](../blueprint/diagrams/d14a_er_core.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

CONVORA AI requires a typed HTTP API for multi-tenant SaaS workflows, async I/O for Ollama/model orchestration and file handling, OpenAPI schema generation for the frontend, transactional relational integrity, hybrid full-text + vector retrieval (`RAG`), and background job execution within free-first infrastructure constraints.

## Decision

1. **Backend Framework:** Use **FastAPI** with **Pydantic v2** (`extra="forbid"` boundary validation and RFC 9457 `application/problem+json` errors).
2. **Database & Vectors:** Use **PostgreSQL 16+** with **`pgvector` (0.8.0+)** and **`pgcrypto`** so relational records, `tsvector` full-text indexes, and `1024`-dim `vector` embeddings share a single ACID transaction and Row-Level Security boundary.
3. **ORM & Migrations:** Use **SQLAlchemy 2 (async)** with `asyncpg` and **Alembic**, validating empty-DB upgrades and `alembic check` in CI (`ci-api.yml`).
4. **Job Queue (`D8`):** Start with a PostgreSQL `jobs` table using `FOR UPDATE SKIP LOCKED` rather than adding Redis before measured throughput demands it.

## Alternatives Considered

- **Django + DRF:** Stronger built-in admin, but heavier ORM conventions around async PostgreSQL transaction-local RLS (`set_config('app.org_id', ..., true)`).
- **External Vector Store (Qdrant / Chroma) + SQLite/MySQL:** Duplicates tenant-filtering synchronization and risks cross-tenant vector leaks without single-transaction RLS.
- **Redis + Celery from Day 1:** Adds extra paid/managed infrastructure complexity on free-tier hosting before workload volume justifies it.

## Consequences

- Python runtime keeps speech (`faster-whisper`) and AI orchestration cleanly shareable across API and worker processes.
- All vector queries run in the same RLS-protected PostgreSQL transaction as metadata queries.
- Local development uses `infra/docker-compose.yml` (`pgvector/pgvector:pg16`).

## Security Considerations

- Application database connections use a non-owner `convora_app` role (`NOBYPASSRLS`) and enforce TLS (`ssl="require"` or stricter) outside `local`/`test` environments.
- Raw `text()` SQL queries on tenant tables are prohibited in repository code outside vetted RLS/migration helpers.

## Linked Backlog Issues

- [`CNV-007` (#9)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9) — Database foundation and core migration
- [`CNV-019` (#33)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/33) — Knowledge ingestion and job queue
- [`CNV-020` (#34)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/34) — Embeddings, vector index and hybrid retrieval
- [`CNV-023` (#37)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37) — LLM adapter interface and Ollama HTTP adapter
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
