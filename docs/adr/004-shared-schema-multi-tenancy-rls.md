# ADR-004: Shared-Schema Multi-Tenancy Enforced by PostgreSQL RLS (Blueprint D4)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D4`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 11.2](../blueprint/CONVORA_AI_Blueprint.md#112-row-level-security-pattern), [Section 12.4](../blueprint/CONVORA_AI_Blueprint.md#124-tenant-isolation), [Diagrams `d05_tenant.mmd`](../blueprint/diagrams/d05_tenant.mmd), [`d15_security.mmd`](../blueprint/diagrams/d15_security.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

CONVORA AI stores sensitive business catalogues, transcripts, customer records, leads, and vector chunks for multiple tenant organizations. Free/starter PostgreSQL deployments cannot economically maintain separate database instances or schemas per tenant at initial scale, yet application-only `WHERE org_id = ...` filtering leaves a single missed predicate vulnerable to cross-tenant data leakage.

## Decision

Adopt a **shared-database, shared-schema** multi-tenant architecture with defence-in-depth enforcement across every layer:

1. Every tenant-owned table includes `org_id uuid not null` (indexed leading with `org_id`) and composite foreign keys `(org_id, id)` for parent-child integrity.
2. Tenant context is derived exclusively from the server-side authenticated session (`POST /auth/switch-org` re-verifies membership); client-supplied `org_id` values are ignored for tenant data.
3. Repositories filter explicitly by `org_id`, AND PostgreSQL enforces **Row-Level Security (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`)** using transaction-local `SELECT set_config('app.org_id', :org_id, true)`.
4. Application runtime connects as non-owner `convora_app` (`NOSUPERUSER`, `NOBYPASSRLS`) while schema migrations run separately under the owner migration role (`DATABASE_URL_MIGRATIONS`).

## Alternatives Considered

- **Database-per-tenant:** High operational and connection-pooling overhead incompatible with free/low-cost Neon/Postgres deployments.
- **Schema-per-tenant:** Complicates Alembic migrations across hundreds of schemas and degrades connection pooling efficiency.
- **Application-level filtering only (no RLS):** Single repository bug exposes cross-tenant rows; lacks database-enforced second line of defence.

## Consequences

- Unset `app.org_id` (`NULLIF(current_setting('app.org_id', true), '')::uuid`) fails closed and returns zero rows for tenant tables.
- Transaction-local `set_config(..., true)` remains compatible with transaction-mode connection poolers (such as Neon).
- Cross-tenant resource `{id}` lookups return HTTP `404` to avoid existence leakage.

## Security Considerations

- Mandatory CI tenancy test suite (`CNV-012`, tests `B-10`–`B-13`, `A-09`) must prove zero cross-tenant reads/writes/vector hits across all tenant tables before release.

## Linked Backlog Issues

- [`CNV-007` (#9)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9) — Database foundation and core migration
- [`CNV-011` (#16)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/16) — Organisation, membership, invitations, permission matrix
- [`CNV-012` (#17)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/17) — Tenant context, RLS and tenancy test suite
- [`CNV-013` (#19)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/19) — Audit logging service
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
