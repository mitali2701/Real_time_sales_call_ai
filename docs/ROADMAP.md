# CONVORA AI — Development Roadmap

> **Tagline:** *Every Conversation. Smarter Decisions.*  
> **Repository:** [`mitali2701/Real_time_sales_call_ai`](https://github.com/mitali2701/Real_time_sales_call_ai)  
> **Strategy:** Strangler migration inside the existing repository across 7 milestones (M0–M6), prioritizing an end-to-end vertical slice (42 Class A issues) with 6 Class B enhancements.

---

## Milestone Overview

| Milestone | Focus | Issues | Class A | Class B |
|---|---|---|---|---|
| **M0 — Repository Foundation and Baseline Audit** | `CNV-001` – `CNV-008` | 8 | 8 | 0 |
| **M1 — Identity and Tenancy** | `CNV-009` – `CNV-015` | 7 | 6 | 1 |
| **M2 — Configuration and Knowledge** | `CNV-016` – `CNV-022` | 7 | 6 | 1 |
| **M3 — AI and Speech** | `CNV-023` – `CNV-030` | 8 | 7 | 1 |
| **M4 — UI and CRM** | `CNV-031` – `CNV-035` | 5 | 5 | 0 |
| **M5 — Workflows and Security** | `CNV-036` – `CNV-042` | 7 | 5 | 2 |
| **M6 — Release 0.1.0** | `CNV-043` – `CNV-048` | 6 | 5 | 1 |

---

## M0 — Repository Foundation and Baseline Audit

- **Objective:** Establish an audited, reproducible, and protected repository baseline before feature implementation begins.
- **Scope:** Compare local and committed codebases, enforce GitHub governance (branch protection, templates, labels, milestones), fix the legacy prototype imports without changing behavior, freeze legacy behavior with characterization tests, restructure into target layout via `git mv`, add CI/security gates, initialize PostgreSQL + pgvector core migrations, and record ADRs.
- **Dependencies:** None (starting milestone; requires verified GitHub auth and owner confirmation of baseline case a/b).
- **Deliverables:** `docs/audit/baseline.md`, `.github/` templates & workflows, runnable `legacy/streamlit_prototype/`, pytest characterization suite, `apps/api` & `apps/web` skeletons, `infra/docker-compose.yml`, Alembic initial core migration, ADRs 001–006.
- **Exit Criteria:** Direct pushes to `main` are blocked; legacy prototype starts and characterization tests pass in CI; `git log --follow` preserves file history; CI workflows reject planted secrets; `alembic upgrade head && alembic check` succeeds cleanly on an empty PostgreSQL + pgvector instance.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-001` | [#1](https://github.com/mitali2701/Real_time_sales_call_ai/issues/1) | Resolve repository baseline | `P0` | `A` |
| `CNV-002` | [#2](https://github.com/mitali2701/Real_time_sales_call_ai/issues/2) | Repository governance | `P0` | `A` |
| `CNV-003` | [#3](https://github.com/mitali2701/Real_time_sales_call_ai/issues/3) | Make the prototype runnable without behaviour change | `P0` | `A` |
| `CNV-004` | [#5](https://github.com/mitali2701/Real_time_sales_call_ai/issues/5) | Characterisation tests for the legacy prototype | `P0` | `A` |
| `CNV-005` | [#6](https://github.com/mitali2701/Real_time_sales_call_ai/issues/6) | Repository restructure and skeletons | `P0` | `A` |
| `CNV-006` | [#8](https://github.com/mitali2701/Real_time_sales_call_ai/issues/8) | CI skeleton and security scans | `P0` | `A` |
| `CNV-007` | [#9](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9) | Database foundation and core migration | `P0` | `A` |
| `CNV-008` | [#11](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11) | Blueprint and architecture decision records | `P1` | `A` |

## M1 — Identity and Tenancy

- **Objective:** Deliver secure multi-tenant authentication, RBAC authorization, PostgreSQL Row-Level Security (RLS), audit logging, and the React authentication shell.
- **Scope:** User registration, email verification, Argon2id password hashing, server-side HttpOnly session cookies, CSRF protection, password reset, logout-all, Postgres-backed rate limiting, organization/invitation management, RBAC permission matrix enforcement, transaction-local `app.org_id` with PostgreSQL RLS, append-only audit logs, React auth shell, and optional TOTP MFA (Class B).
- **Dependencies:** M0 Foundation (`CNV-007` database foundation, `CNV-005` repo layout).
- **Deliverables:** `apps/api/app/auth/*`, `apps/api/app/orgs/*`, `apps/api/app/core/permissions.py`, `tenancy.py`, `rate_limit.py`, `audit.py`, Alembic RLS migrations, `tests/tenancy/*`, `apps/web/*` auth pages.
- **Exit Criteria:** Cross-tenant isolation test suite passes with zero cross-tenant reads/writes across every tenant table; RBAC permission matrix tests pass for all roles; auth security tests (B-01 to B-13, S-03, S-05, S-06) pass in CI; users can register, verify, and log in through the web shell.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-009` | [#13](https://github.com/mitali2701/Real_time_sales_call_ai/issues/13) | Registration, email verification, login, logout, sessions | `P0` | `A` |
| `CNV-010` | [#14](https://github.com/mitali2701/Real_time_sales_call_ai/issues/14) | Password reset, logout-all, rate limiting | `P0` | `A` |
| `CNV-011` | [#16](https://github.com/mitali2701/Real_time_sales_call_ai/issues/16) | Organisation, membership, invitations, permission matrix | `P0` | `A` |
| `CNV-012` | [#17](https://github.com/mitali2701/Real_time_sales_call_ai/issues/17) | Tenant context, RLS and tenancy test suite | `P0` | `A` |
| `CNV-013` | [#19](https://github.com/mitali2701/Real_time_sales_call_ai/issues/19) | Audit logging service | `P0` | `A` |
| `CNV-014` | [#20](https://github.com/mitali2701/Real_time_sales_call_ai/issues/20) | Frontend shell and authentication pages | `P0` | `A` |
| `CNV-015` | [#29](https://github.com/mitali2701/Real_time_sales_call_ai/issues/29) | TOTP multi-factor authentication | `P2` | `B` |

## M2 — Configuration and Knowledge

- **Objective:** Enable organizations to configure their industry template, product/offer catalog, and indexed knowledge base for grounded hybrid RAG retrieval.
- **Scope:** Data-driven industry template JSON schemas (full templates for General, Car Showroom, Mobile Retail + 7 seeded), 7-step onboarding wizard (API & UI), products/services/offers CRUD with composite tenant FKs, Postgres SKIP LOCKED job queue for PDF/TXT ingestion (plus DOCX/CSV in Class B), heading-aware chunking, 1024-dim embeddings + pgvector HNSW + tsvector RRF hybrid retrieval with relevance threshold, and Knowledge Base management UI.
- **Dependencies:** M1 Identity and Tenancy (`CNV-011`, `CNV-012`, `CNV-014`).
- **Deliverables:** `apps/api/app/business/*`, `apps/api/app/orgs/setup.py`, `apps/api/app/knowledge/*`, `apps/api/app/core/jobs.py`, `apps/web/src/pages/onboarding/*`, `products/*`, `knowledge/*`.
- **Exit Criteria:** Applying an industry template updates org settings and product attribute validation without code changes; onboarding wizard completes end-to-end; uploaded documents reach `indexed` with chunks or `failed` with reason; hybrid retrieval enforces `org_id` isolation and refuses out-of-scope queries below threshold.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-016` | [#30](https://github.com/mitali2701/Real_time_sales_call_ai/issues/30) | Industry template schema and templates | `P0` | `A` |
| `CNV-017` | [#31](https://github.com/mitali2701/Real_time_sales_call_ai/issues/31) | Onboarding wizard (API and UI) | `P0` | `A` |
| `CNV-018` | [#32](https://github.com/mitali2701/Real_time_sales_call_ai/issues/32) | Products, services and offers | `P0` | `A` |
| `CNV-019` | [#33](https://github.com/mitali2701/Real_time_sales_call_ai/issues/33) | Knowledge ingestion and job queue | `P0` | `A` |
| `CNV-020` | [#34](https://github.com/mitali2701/Real_time_sales_call_ai/issues/34) | Embeddings, vector index and hybrid retrieval | `P0` | `A` |
| `CNV-021` | [#35](https://github.com/mitali2701/Real_time_sales_call_ai/issues/35) | Knowledge base UI | `P1` | `A` |
| `CNV-022` | [#36](https://github.com/mitali2701/Real_time_sales_call_ai/issues/36) | DOCX and CSV ingestion | `P2` | `B` |

## M3 — AI and Speech

- **Objective:** Deliver reliable local-first AI inference, speech transcription, consent/retention enforcement, conversation analysis, and grounded Sales Copilot suggestions.
- **Scope:** `LLMAdapter` protocol and Ollama HTTP adapter with strict timeouts/allow-lists, model router with circuit breaker and deterministic fallback, Pydantic output schemas with prompt-injection guards, content-sniffed audio validation + `ffmpeg` normalization + `faster-whisper` worker + temp TTL sweeper, consent gate and daily retention cascade jobs, `ConversationAnalysis` v1 pipeline, grounded Sales Copilot service, and optional `pyannote` diarization (Class B).
- **Dependencies:** M0 (`CNV-007`), M1 (`CNV-012`), M2 (`CNV-018`, `CNV-019`, `CNV-020`).
- **Deliverables:** `apps/api/app/ai/*`, `apps/api/app/speech/*`, `apps/api/app/consent/*`, `apps/api/app/conversations/analysis.py`, `apps/api/app/ai/agents/sales_copilot.py`.
- **Exit Criteria:** No hardcoded local paths or unhandled model hangs; stopping Ollama degrades cleanly to secondary/deterministic fallback; prompt-injection corpus triggers zero unauthorized tool calls; consent gate blocks unconsented capture; recommended products and prices come strictly from DB/RAG sources.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-023` | [#37](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37) | LLM adapter interface and Ollama HTTP adapter | `P0` | `A` |
| `CNV-024` | [#38](https://github.com/mitali2701/Real_time_sales_call_ai/issues/38) | Model router, secondary model, deterministic fallback | `P0` | `A` |
| `CNV-025` | [#40](https://github.com/mitali2701/Real_time_sales_call_ai/issues/40) | Output schemas, prompts and injection guards | `P0` | `A` |
| `CNV-026` | [#42](https://github.com/mitali2701/Real_time_sales_call_ai/issues/42) | Speech pipeline: validation, normalisation, transcription | `P0` | `A` |
| `CNV-027` | [#44](https://github.com/mitali2701/Real_time_sales_call_ai/issues/44) | Consent records, gate and retention jobs | `P0` | `A` |
| `CNV-028` | [#46](https://github.com/mitali2701/Real_time_sales_call_ai/issues/46) | Conversation analysis pipeline | `P0` | `A` |
| `CNV-029` | [#48](https://github.com/mitali2701/Real_time_sales_call_ai/issues/48) | Sales Copilot service | `P0` | `A` |
| `CNV-030` | [#51](https://github.com/mitali2701/Real_time_sales_call_ai/issues/51) | Automatic diarization engine | `P2` | `B` |

## M4 — UI and CRM

- **Objective:** Connect live/uploaded conversation intelligence to the React dashboard, CRM pipeline, real SQL analytics, and end-to-end Playwright verification.
- **Scope:** Conversations API & UI with browser `MediaRecorder` chunked upload and speaker role correction, Sales Copilot side panel with confirm-to-create-lead (idempotent), CRM customers/leads/tasks/activity timeline with role scoping, real SQL dashboard counts (no placeholder stats), and Playwright vertical-slice E2E suite in CI.
- **Dependencies:** M1 (`CNV-012`, `CNV-014`), M2 (`CNV-016`), M3 (`CNV-026`, `CNV-027`, `CNV-029`).
- **Deliverables:** `apps/api/app/conversations/*`, `apps/api/app/crm/*`, `apps/api/app/analytics/*`, `apps/web/src/pages/conversations/*`, `crm/*`, `overview/*`, `apps/web/src/features/copilot/*`, `apps/web/tests/e2e/*`, `.github/workflows/e2e.yml`.
- **Exit Criteria:** Playwright vertical-slice E2E passes in CI (register → verify → onboard → product → knowledge → consented audio → analysis → confirmed lead → dashboard counts); dashboard counts match SQL records; Sales role sees assigned leads only.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-031` | [#53](https://github.com/mitali2701/Real_time_sales_call_ai/issues/53) | Conversations API and UI: live assistant, upload, transcript | `P0` | `A` |
| `CNV-032` | [#55](https://github.com/mitali2701/Real_time_sales_call_ai/issues/55) | Sales Copilot panel and confirm-to-create-lead flow | `P0` | `A` |
| `CNV-033` | [#56](https://github.com/mitali2701/Real_time_sales_call_ai/issues/56) | CRM: customers, leads, tasks, timeline | `P0` | `A` |
| `CNV-034` | [#58](https://github.com/mitali2701/Real_time_sales_call_ai/issues/58) | Dashboard overview with real counts | `P1` | `A` |
| `CNV-035` | [#60](https://github.com/mitali2701/Real_time_sales_call_ai/issues/60) | Playwright E2E for the vertical slice | `P0` | `A` |

## M5 — Workflows and Security

- **Objective:** Add customer support escalation, AI Customer Assistant console, multi-industry validation, full security verification, and complete legacy regression parity.
- **Scope:** Support tickets with human handoff, grounded AI Customer Assistant console (`/assistant/ask`) with citation/price verification, scripted Car Showroom & Mobile Retail journeys + smoke tests for seeded templates, analytics breakdowns/CSV export (Class B), full security suite (S-01..S-12) & OWASP ZAP baseline, complete legacy regression suite R-01..R-15, and approval-gated automation engine (Class B).
- **Dependencies:** M2 (`CNV-016`, `CNV-020`), M3 (`CNV-025`, `CNV-028`, `CNV-029`), M4 (`CNV-033`, `CNV-034`).
- **Deliverables:** `apps/api/app/support/*`, `apps/api/app/ai/agents/support.py`, `apps/api/app/business/seeds/*`, `apps/api/app/workflows/*`, `tests/security/*`, `tests/regression/*`, `tests/industry/*`, `docs/security/asvs.md`.
- **Exit Criteria:** All 15 legacy regression tests (R-01..R-15) pass; security suite S-01..S-12 passes with zero open high-severity findings; both primary industry templates execute end-to-end from the same codebase; assistant escalates rather than hallucinating unsupported policies/prices.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-036` | [#62](https://github.com/mitali2701/Real_time_sales_call_ai/issues/62) | Support tickets, escalation and human handoff | `P1` | `A` |
| `CNV-037` | [#64](https://github.com/mitali2701/Real_time_sales_call_ai/issues/64) | AI Customer Assistant console | `P0` | `A` |
| `CNV-038` | [#66](https://github.com/mitali2701/Real_time_sales_call_ai/issues/66) | Industry workflows: Car Showroom and Mobile Retail | `P1` | `A` |
| `CNV-039` | [#68](https://github.com/mitali2701/Real_time_sales_call_ai/issues/68) | Analytics breakdowns and exports | `P2` | `B` |
| `CNV-040` | [#70](https://github.com/mitali2701/Real_time_sales_call_ai/issues/70) | Security test suite and ZAP baseline | `P0` | `A` |
| `CNV-041` | [#72](https://github.com/mitali2701/Real_time_sales_call_ai/issues/72) | Complete regression suite R-01 to R-15 | `P0` | `A` |
| `CNV-042` | [#75](https://github.com/mitali2701/Real_time_sales_call_ai/issues/75) | Automation engine with approvals | `P2` | `B` |

## M6 — Release 0.1.0

- **Objective:** Deploy the demonstrable v0.1.0 vertical slice, automate staging verification, complete accessibility/bug burn-down, finalize verified documentation, and tag `v0.1.0`.
- **Scope:** Free-tier demo deployment (Cloudflare Pages, Render Free API, Neon Postgres) with transparent sleeping/AI-mode banners, automated staging deploy & `/ready` smoke checks, P0/P1 bug burn-down + WCAG/axe accessibility & honest-UI audit, verified README/runbooks/Class A–E status table, `v0.1.0` release PR (`dev` → `main`) & tag, plus backup/restore & key rotation drills (Class B).
- **Dependencies:** M4 (`CNV-035`) and M5 (`CNV-040`, `CNV-041`).
- **Deliverables:** `infra/render.yaml`, `.github/workflows/deploy-*.yml`, `README.md`, `CHANGELOG.md`, `docs/runbooks/*`, tagged `v0.1.0` release on `main`.
- **Exit Criteria:** All required CI checks green; zero open P0/P1 defects; accessibility scan clean on key pages; documentation walkthrough verified on a clean Windows/Docker setup; `v0.1.0` tagged on `main` with explicit Class D/E limitations documented.
- **Associated Issues:**

| Task ID | GitHub Issue | Title | Priority | Class |
|---|---|---|---|---|
| `CNV-043` | [#77](https://github.com/mitali2701/Real_time_sales_call_ai/issues/77) | Demo deployment | `P0` | `A` |
| `CNV-044` | [#79](https://github.com/mitali2701/Real_time_sales_call_ai/issues/79) | Staging workflow, smoke tests, health checks | `P0` | `A` |
| `CNV-045` | [#81](https://github.com/mitali2701/Real_time_sales_call_ai/issues/81) | Bug burn-down and accessibility pass | `P1` | `A` |
| `CNV-046` | [#83](https://github.com/mitali2701/Real_time_sales_call_ai/issues/83) | Documentation and release notes | `P0` | `A` |
| `CNV-047` | [#85](https://github.com/mitali2701/Real_time_sales_call_ai/issues/85) | Release checklist and v0.1.0 tag | `P0` | `A` |
| `CNV-048` | [#88](https://github.com/mitali2701/Real_time_sales_call_ai/issues/88) | Backup and restore rehearsal, key rotation drill | `P2` | `B` |
