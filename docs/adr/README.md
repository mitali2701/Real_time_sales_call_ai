# Architecture Decision Records (`docs/adr/`)

> **Authoritative Blueprint:** [`CONVORA_AI_Blueprint.md`](../blueprint/CONVORA_AI_Blueprint.md) ([PDF](../blueprint/CONVORA_AI_Blueprint.pdf))
>
> **Backlog & Tracking:** [`docs/BACKLOG.md`](../BACKLOG.md) | [`docs/ROADMAP.md`](../ROADMAP.md) | Issue [`#11` (`CNV-008`)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

This directory records Architecture Decision Records (`ADR-001` through `ADR-006`) corresponding to **Decisions D1–D6** in Blueprint Section 1.4 and the model-licence evaluation in Section 9.2. The permanent Blueprint (`docs/blueprint/*`) was preserved from the repository foundation (`PR #105`) without modification.

| ADR | Blueprint Ref | Decision Title | Status | Linked Backlog Issues |
|---|---|---|---|---|
| [ADR-001](001-strangler-migration-monorepo.md) | `D1` | Strangler migration inside the existing repository | Accepted | `CNV-003` ([#3](https://github.com/mitali2701/Real_time_sales_call_ai/issues/3)), `CNV-004` ([#5](https://github.com/mitali2701/Real_time_sales_call_ai/issues/5)), `CNV-005` ([#6](https://github.com/mitali2701/Real_time_sales_call_ai/issues/6)), `CNV-041` ([#72](https://github.com/mitali2701/Real_time_sales_call_ai/issues/72)) |
| [ADR-002](002-fastapi-postgres-pgvector-sqlalchemy.md) | `D2`, `D8` | FastAPI + PostgreSQL 16+ (`pgvector`) + SQLAlchemy 2 (async) + Alembic | Accepted | `CNV-007` ([#9](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9)), `CNV-019` ([#33](https://github.com/mitali2701/Real_time_sales_call_ai/issues/33)), `CNV-020` ([#34](https://github.com/mitali2701/Real_time_sales_call_ai/issues/34)) |
| [ADR-003](003-react-typescript-vite-frontend.md) | `D3` | React + TypeScript + Vite SPA replacing Streamlit gradually | Accepted | `CNV-014` ([#20](https://github.com/mitali2701/Real_time_sales_call_ai/issues/20)), `CNV-031` ([#53](https://github.com/mitali2701/Real_time_sales_call_ai/issues/53)), `CNV-035` ([#60](https://github.com/mitali2701/Real_time_sales_call_ai/issues/60)) |
| [ADR-004](004-shared-schema-multi-tenancy-rls.md) | `D4` | Shared-schema multi-tenancy enforced with PostgreSQL Row-Level Security | Accepted | `CNV-007` ([#9](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9)), `CNV-011` ([#16](https://github.com/mitali2701/Real_time_sales_call_ai/issues/16)), `CNV-012` ([#17](https://github.com/mitali2701/Real_time_sales_call_ai/issues/17)), `CNV-013` ([#19](https://github.com/mitali2701/Real_time_sales_call_ai/issues/19)) |
| [ADR-005](005-server-side-cookie-sessions-argon2id.md) | `D5` | Server-side sessions in `HttpOnly` cookies with Argon2id | Accepted | `CNV-009` ([#13](https://github.com/mitali2701/Real_time_sales_call_ai/issues/13)), `CNV-010` ([#14](https://github.com/mitali2701/Real_time_sales_call_ai/issues/14)), `CNV-015` ([#29](https://github.com/mitali2701/Real_time_sales_call_ai/issues/29)) |
| [ADR-006](006-local-first-ai-adapter-and-model-licences.md) | `D6`, `D7`, Sec 9.2 | Local-first AI adapter layer, deterministic fallback, and model licences | Accepted | `CNV-023` ([#37](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37)), `CNV-024` ([#38](https://github.com/mitali2701/Real_time_sales_call_ai/issues/38)), `CNV-025` ([#40](https://github.com/mitali2701/Real_time_sales_call_ai/issues/40)), `CNV-029` ([#48](https://github.com/mitali2701/Real_time_sales_call_ai/issues/48)) |

## Link Check

Verify all relative Markdown links across the repository:

```powershell
python scripts/check_markdown_links.py
```
