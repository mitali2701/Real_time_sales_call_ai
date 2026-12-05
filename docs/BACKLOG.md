# CONVORA AI — Product & Engineering Backlog

> **Source of Truth:** [`issues.json`](https://github.com/mitali2701/Real_time_sales_call_ai/issues) & live GitHub Issues on [`mitali2701/Real_time_sales_call_ai`](https://github.com/mitali2701/Real_time_sales_call_ai)  
> **Total Tasks:** 48 (`CNV-001` through `CNV-048` — 42 Class A, 6 Class B)  
> **Note:** Original task IDs (`CNV-001`–`CNV-048`) are preserved verbatim. Backlog statuses are tracked in GitHub; see the live issue tracker and [`docs/PROJECT_STATUS.md`](PROJECT_STATUS.md) for current state.

---

## Summary Table

| Task ID | GitHub Issue | Title | Milestone | Priority | Class | Area | Type | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|---|
| `CNV-001` | [#1](https://github.com/mitali2701/Real_time_sales_call_ai/issues/1) | Resolve repository baseline | M0 Foundation | `P0` | `A` | `repo` | `chore` | none | Closed (PR #106) |
| `CNV-002` | [#2](https://github.com/mitali2701/Real_time_sales_call_ai/issues/2) | Repository governance | M0 Foundation | `P0` | `A` | `repo` | `chore` | none | Open (Not Started) |
| `CNV-003` | [#3](https://github.com/mitali2701/Real_time_sales_call_ai/issues/3) | Make the prototype runnable without behaviour change | M0 Foundation | `P0` | `A` | `legacy` | `chore` | CNV-001 (#1) | Open (Not Started) |
| `CNV-004` | [#5](https://github.com/mitali2701/Real_time_sales_call_ai/issues/5) | Characterisation tests for the legacy prototype | M0 Foundation | `P0` | `A` | `legacy` | `test` | CNV-003 (#3) | Open (Not Started) |
| `CNV-005` | [#6](https://github.com/mitali2701/Real_time_sales_call_ai/issues/6) | Repository restructure and skeletons | M0 Foundation | `P0` | `A` | `repo` | `chore` | CNV-004 (#5) | Open (Not Started) |
| `CNV-006` | [#8](https://github.com/mitali2701/Real_time_sales_call_ai/issues/8) | CI skeleton and security scans | M0 Foundation | `P0` | `A` | `devops` | `ci` | CNV-002 (#2), CNV-005 (#6) | Open (Not Started) |
| `CNV-007` | [#9](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9) | Database foundation and core migration | M0 Foundation | `P0` | `A` | `db` | `feature` | CNV-005 (#6) | Open (Not Started) |
| `CNV-008` | [#11](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11) | Blueprint and architecture decision records | M0 Foundation | `P1` | `A` | `docs` | `docs` | CNV-005 (#6) | Open (Not Started) |
| `CNV-009` | [#13](https://github.com/mitali2701/Real_time_sales_call_ai/issues/13) | Registration, email verification, login, logout, sessions | M1 Identity and Tenancy | `P0` | `A` | `auth` | `feature` | CNV-007 (#9) | Open (Not Started) |
| `CNV-010` | [#14](https://github.com/mitali2701/Real_time_sales_call_ai/issues/14) | Password reset, logout-all, rate limiting | M1 Identity and Tenancy | `P0` | `A` | `auth` | `feature` | CNV-009 (#13) | Open (Not Started) |
| `CNV-011` | [#16](https://github.com/mitali2701/Real_time_sales_call_ai/issues/16) | Organisation, membership, invitations, permission matrix | M1 Identity and Tenancy | `P0` | `A` | `orgs` | `feature` | CNV-009 (#13) | Open (Not Started) |
| `CNV-012` | [#17](https://github.com/mitali2701/Real_time_sales_call_ai/issues/17) | Tenant context, RLS and tenancy test suite | M1 Identity and Tenancy | `P0` | `A` | `tenancy` | `security` | CNV-007 (#9), CNV-011 (#16) | Open (Not Started) |
| `CNV-013` | [#19](https://github.com/mitali2701/Real_time_sales_call_ai/issues/19) | Audit logging service | M1 Identity and Tenancy | `P0` | `A` | `audit` | `feature` | CNV-007 (#9) | Open (Not Started) |
| `CNV-014` | [#20](https://github.com/mitali2701/Real_time_sales_call_ai/issues/20) | Frontend shell and authentication pages | M1 Identity and Tenancy | `P0` | `A` | `web` | `feature` | CNV-009 (#13) | Open (Not Started) |
| `CNV-015` | [#29](https://github.com/mitali2701/Real_time_sales_call_ai/issues/29) | TOTP multi-factor authentication | M1 Identity and Tenancy | `P2` | `B` | `auth` | `feature` | CNV-009 (#13) | Open (Not Started) |
| `CNV-016` | [#30](https://github.com/mitali2701/Real_time_sales_call_ai/issues/30) | Industry template schema and templates | M2 Configuration and Knowledge | `P0` | `A` | `business` | `feature` | CNV-011 (#16) | Open (Not Started) |
| `CNV-017` | [#31](https://github.com/mitali2701/Real_time_sales_call_ai/issues/31) | Onboarding wizard (API and UI) | M2 Configuration and Knowledge | `P0` | `A` | `onboarding` | `feature` | CNV-014 (#20), CNV-016 (#30) | Open (Not Started) |
| `CNV-018` | [#32](https://github.com/mitali2701/Real_time_sales_call_ai/issues/32) | Products, services and offers | M2 Configuration and Knowledge | `P0` | `A` | `business` | `feature` | CNV-016 (#30) | Open (Not Started) |
| `CNV-019` | [#33](https://github.com/mitali2701/Real_time_sales_call_ai/issues/33) | Knowledge ingestion and job queue | M2 Configuration and Knowledge | `P0` | `A` | `knowledge` | `feature` | CNV-012 (#17) | Open (Not Started) |
| `CNV-020` | [#34](https://github.com/mitali2701/Real_time_sales_call_ai/issues/34) | Embeddings, vector index and hybrid retrieval | M2 Configuration and Knowledge | `P0` | `A` | `knowledge` | `feature` | CNV-019 (#33) | Open (Not Started) |
| `CNV-021` | [#35](https://github.com/mitali2701/Real_time_sales_call_ai/issues/35) | Knowledge base UI | M2 Configuration and Knowledge | `P1` | `A` | `web` | `feature` | CNV-020 (#34), CNV-014 (#20) | Open (Not Started) |
| `CNV-022` | [#36](https://github.com/mitali2701/Real_time_sales_call_ai/issues/36) | DOCX and CSV ingestion | M2 Configuration and Knowledge | `P2` | `B` | `knowledge` | `feature` | CNV-019 (#33) | Open (Not Started) |
| `CNV-023` | [#37](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37) | LLM adapter interface and Ollama HTTP adapter | M3 AI and Speech | `P0` | `A` | `ai` | `feature` | CNV-007 (#9) | Open (Not Started) |
| `CNV-024` | [#38](https://github.com/mitali2701/Real_time_sales_call_ai/issues/38) | Model router, secondary model, deterministic fallback | M3 AI and Speech | `P0` | `A` | `ai` | `feature` | CNV-023 (#37) | Open (Not Started) |
| `CNV-025` | [#40](https://github.com/mitali2701/Real_time_sales_call_ai/issues/40) | Output schemas, prompts and injection guards | M3 AI and Speech | `P0` | `A` | `ai` | `security` | CNV-023 (#37) | Open (Not Started) |
| `CNV-026` | [#42](https://github.com/mitali2701/Real_time_sales_call_ai/issues/42) | Speech pipeline: validation, normalisation, transcription | M3 AI and Speech | `P0` | `A` | `speech` | `feature` | CNV-019 (#33), CNV-027 (#44) | Open (Not Started) |
| `CNV-027` | [#44](https://github.com/mitali2701/Real_time_sales_call_ai/issues/44) | Consent records, gate and retention jobs | M3 AI and Speech | `P0` | `A` | `privacy` | `feature` | CNV-012 (#17) | Open (Not Started) |
| `CNV-028` | [#46](https://github.com/mitali2701/Real_time_sales_call_ai/issues/46) | Conversation analysis pipeline | M3 AI and Speech | `P0` | `A` | `ai` | `feature` | CNV-024 (#38), CNV-025 (#40), CNV-026 (#42) | Open (Not Started) |
| `CNV-029` | [#48](https://github.com/mitali2701/Real_time_sales_call_ai/issues/48) | Sales Copilot service | M3 AI and Speech | `P0` | `A` | `ai` | `feature` | CNV-018 (#32), CNV-020 (#34), CNV-028 (#46) | Open (Not Started) |
| `CNV-030` | [#51](https://github.com/mitali2701/Real_time_sales_call_ai/issues/51) | Automatic diarization engine | M3 AI and Speech | `P2` | `B` | `speech` | `feature` | CNV-026 (#42) | Open (Not Started) |
| `CNV-031` | [#53](https://github.com/mitali2701/Real_time_sales_call_ai/issues/53) | Conversations API and UI: live assistant, upload, transcript | M4 UI and CRM | `P0` | `A` | `web` | `feature` | CNV-026 (#42), CNV-027 (#44), CNV-014 (#20) | Open (Not Started) |
| `CNV-032` | [#55](https://github.com/mitali2701/Real_time_sales_call_ai/issues/55) | Sales Copilot panel and confirm-to-create-lead flow | M4 UI and CRM | `P0` | `A` | `web` | `feature` | CNV-029 (#48), CNV-033 (#56) | Open (Not Started) |
| `CNV-033` | [#56](https://github.com/mitali2701/Real_time_sales_call_ai/issues/56) | CRM: customers, leads, tasks, timeline | M4 UI and CRM | `P0` | `A` | `crm` | `feature` | CNV-012 (#17), CNV-016 (#30) | Open (Not Started) |
| `CNV-034` | [#58](https://github.com/mitali2701/Real_time_sales_call_ai/issues/58) | Dashboard overview with real counts | M4 UI and CRM | `P1` | `A` | `analytics` | `feature` | CNV-033 (#56) | Open (Not Started) |
| `CNV-035` | [#60](https://github.com/mitali2701/Real_time_sales_call_ai/issues/60) | Playwright E2E for the vertical slice | M4 UI and CRM | `P0` | `A` | `qa` | `test` | CNV-031 (#53), CNV-032 (#55), CNV-033 (#56), CNV-034 (#58) | Open (Not Started) |
| `CNV-036` | [#62](https://github.com/mitali2701/Real_time_sales_call_ai/issues/62) | Support tickets, escalation and human handoff | M5 Workflows and Security | `P1` | `A` | `support` | `feature` | CNV-033 (#56) | Open (Not Started) |
| `CNV-037` | [#64](https://github.com/mitali2701/Real_time_sales_call_ai/issues/64) | AI Customer Assistant console | M5 Workflows and Security | `P0` | `A` | `ai` | `feature` | CNV-020 (#34), CNV-025 (#40), CNV-036 (#62) | Open (Not Started) |
| `CNV-038` | [#66](https://github.com/mitali2701/Real_time_sales_call_ai/issues/66) | Industry workflows: Car Showroom and Mobile Retail | M5 Workflows and Security | `P1` | `A` | `industry` | `feature` | CNV-016 (#30), CNV-029 (#48), CNV-037 (#64) | Open (Not Started) |
| `CNV-039` | [#68](https://github.com/mitali2701/Real_time_sales_call_ai/issues/68) | Analytics breakdowns and exports | M5 Workflows and Security | `P2` | `B` | `analytics` | `feature` | CNV-034 (#58) | Open (Not Started) |
| `CNV-040` | [#70](https://github.com/mitali2701/Real_time_sales_call_ai/issues/70) | Security test suite and ZAP baseline | M5 Workflows and Security | `P0` | `A` | `qa` | `security` | CNV-012 (#17), CNV-025 (#40) | Open (Not Started) |
| `CNV-041` | [#72](https://github.com/mitali2701/Real_time_sales_call_ai/issues/72) | Complete regression suite R-01 to R-15 | M5 Workflows and Security | `P0` | `A` | `qa` | `test` | CNV-028 (#46) | Open (Not Started) |
| `CNV-042` | [#75](https://github.com/mitali2701/Real_time_sales_call_ai/issues/75) | Automation engine with approvals | M5 Workflows and Security | `P2` | `B` | `workflows` | `feature` | CNV-033 (#56) | Open (Not Started) |
| `CNV-043` | [#77](https://github.com/mitali2701/Real_time_sales_call_ai/issues/77) | Demo deployment | M6 Release 0.1.0 | `P0` | `A` | `deploy` | `devops` | CNV-035 (#60), CNV-040 (#70) | Open (Not Started) |
| `CNV-044` | [#79](https://github.com/mitali2701/Real_time_sales_call_ai/issues/79) | Staging workflow, smoke tests, health checks | M6 Release 0.1.0 | `P0` | `A` | `devops` | `ci` | CNV-043 (#77) | Open (Not Started) |
| `CNV-045` | [#81](https://github.com/mitali2701/Real_time_sales_call_ai/issues/81) | Bug burn-down and accessibility pass | M6 Release 0.1.0 | `P1` | `A` | `web` | `fix` | CNV-040 (#70) | Open (Not Started) |
| `CNV-046` | [#83](https://github.com/mitali2701/Real_time_sales_call_ai/issues/83) | Documentation and release notes | M6 Release 0.1.0 | `P0` | `A` | `docs` | `docs` | CNV-043 (#77) | Open (Not Started) |
| `CNV-047` | [#85](https://github.com/mitali2701/Real_time_sales_call_ai/issues/85) | Release checklist and v0.1.0 tag | M6 Release 0.1.0 | `P0` | `A` | `repo` | `release` | CNV-044 (#79), CNV-046 (#83) | Open (Not Started) |
| `CNV-048` | [#88](https://github.com/mitali2701/Real_time_sales_call_ai/issues/88) | Backup and restore rehearsal, key rotation drill | M6 Release 0.1.0 | `P2` | `B` | `ops` | `devops` | CNV-043 (#77) | Open (Not Started) |

---

## Detailed Task Specifications

### CNV-001 — Resolve repository baseline

- **GitHub Issue:** [#1](https://github.com/mitali2701/Real_time_sales_call_ai/issues/1)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `repo` | **Type:** `chore`
- **Status:** Closed (PR #106)
- **Dependencies:** none
- **Description:** Know exactly what code exists before changing anything. Compare the committed code with the owner's local project; import any missing files by PR, or record that the Agile docs are aspirational.
- **Expected Files / Modules:** `docs/audit/baseline.md`
- **Acceptance Criteria:** Decision (a) or (b) from Section 2.5 recorded; discrepancy table updated.
- **Testing Requirements:** none (documentation)
- **Security Considerations:** No secrets, no personal data copied from the local folder.

### CNV-002 — Repository governance

- **GitHub Issue:** [#2](https://github.com/mitali2701/Real_time_sales_call_ai/issues/2)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `repo` | **Type:** `chore`
- **Status:** Open (Not Started)
- **Dependencies:** none
- **Description:** Make unsafe changes hard. Create `dev`; protect `main` and `dev` (PR required, status checks required, no force push, linear history); CODEOWNERS; issue and PR templates; labels; milestones M0 to M6.
- **Expected Files / Modules:** `.github/ISSUE_TEMPLATE/*, .github/PULL_REQUEST_TEMPLATE.md, .github/CODEOWNERS`
- **Acceptance Criteria:** A direct push to `main` is rejected; templates appear on new issues and PRs.
- **Testing Requirements:** Manual check recorded as a screenshot
- **Security Considerations:** Enable secret scanning and push protection in repository settings.

### CNV-003 — Make the prototype runnable without behaviour change

- **GitHub Issue:** [#3](https://github.com/mitali2701/Real_time_sales_call_ai/issues/3)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `legacy` | **Type:** `chore`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-001 (#1)
- **Description:** Fix finding F1 and F2 so the baseline starts. Create `stt/`, `utils/`, `nlp/`, `ai_reasoning/` packages from the flat files; create `audio/` at runtime; add `.gitignore` (venv, audio, reports, .env); fix README run steps.
- **Expected Files / Modules:** `codebase/* (moved within), .gitignore, README.md`
- **Acceptance Criteria:** `streamlit run` starts; imports resolve; no logic changes in the diff.
- **Testing Requirements:** Smoke import test
- **Security Considerations:** Do not fix F3 to F8 here; that hides the baseline. Track them in CNV-004.

### CNV-004 — Characterisation tests for the legacy prototype

- **GitHub Issue:** [#5](https://github.com/mitali2701/Real_time_sales_call_ai/issues/5)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `legacy` | **Type:** `test`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-003 (#3)
- **Description:** Freeze current behaviour before refactoring. Mock Whisper and Ollama; test prompt building, JSON extraction, fallback result, report writers; record findings F3 to F11 as `xfail` tests with issue links.
- **Expected Files / Modules:** `codebase/tests/*, .github/workflows/legacy.yml`
- **Acceptance Criteria:** Tests pass in CI; each known defect has a failing-by-design test marked `xfail`.
- **Testing Requirements:** pytest
- **Security Considerations:** Tests must not call a real model or write outside a temp directory.

### CNV-005 — Repository restructure and skeletons

- **GitHub Issue:** [#6](https://github.com/mitali2701/Real_time_sales_call_ai/issues/6)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `repo` | **Type:** `chore`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-004 (#5)
- **Description:** Create the target layout while keeping history. `git mv codebase legacy/streamlit_prototype`; add `apps/api`, `apps/web`, `infra`, `docs` skeletons with README stubs; update workflow paths.
- **Expected Files / Modules:** `legacy/*, apps/*, infra/*, docs/*`
- **Acceptance Criteria:** `git log --follow` shows pre-move history for each legacy file; legacy tests still green.
- **Testing Requirements:** Legacy CI job
- **Security Considerations:** No file content changes in the move commit.

### CNV-006 — CI skeleton and security scans

- **GitHub Issue:** [#8](https://github.com/mitali2701/Real_time_sales_call_ai/issues/8)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `devops` | **Type:** `ci`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-002 (#2), CNV-005 (#6)
- **Description:** Gate every PR. `ci-api`, `ci-web`, `security` workflows (ruff, mypy, pytest, build, pip-audit, npm audit, gitleaks, CodeQL); required checks configured.
- **Expected Files / Modules:** `.github/workflows/*`
- **Acceptance Criteria:** A PR with a planted fake secret fails the build; a clean PR passes.
- **Testing Requirements:** Planted-secret test, dependency review
- **Security Considerations:** Workflows use least-privilege `permissions` and pinned action versions.

### CNV-007 — Database foundation and core migration

- **GitHub Issue:** [#9](https://github.com/mitali2701/Real_time_sales_call_ai/issues/9)
- **Milestone:** M0 Foundation
- **Priority:** `P0` | **Class:** `A` | **Area:** `db` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-005 (#6)
- **Description:** Create the PostgreSQL base with tenancy primitives. Compose service with pgvector; SQLAlchemy async base; Alembic; migration for organizations, users, roles, memberships, sessions, audit_logs; app and owner roles.
- **Expected Files / Modules:** `apps/api/app/core/db.py, apps/api/alembic/*, infra/docker-compose.yml`
- **Acceptance Criteria:** Migration applies to an empty database; `alembic check` clean; ER matches Section 11.
- **Testing Requirements:** B-14
- **Security Considerations:** App role is not the owner and has no BYPASSRLS; TLS enforced outside local.

### CNV-008 — Blueprint and architecture decision records

- **GitHub Issue:** [#11](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)
- **Milestone:** M0 Foundation
- **Priority:** `P1` | **Class:** `A` | **Area:** `docs` | **Type:** `docs`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-005 (#6)
- **Description:** Make decisions reviewable. Commit this blueprint (Markdown and PDF) and ADRs 001 to 006 (D1 to D6).
- **Expected Files / Modules:** `docs/blueprint/*, docs/adr/*`
- **Acceptance Criteria:** Files merged via PR; ADRs link the issue backlog.
- **Testing Requirements:** link check
- **Security Considerations:** No credentials in diagrams or examples.

### CNV-009 — Registration, email verification, login, logout, sessions

- **GitHub Issue:** [#13](https://github.com/mitali2701/Real_time_sales_call_ai/issues/13)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `auth` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-007 (#9)
- **Description:** Secure identity (FR-AUTH-01 to 03). Argon2id; verification tokens; server-side sessions in hashed form; cookie flags; CSRF; HTTPS email adapter with console sink.
- **Expected Files / Modules:** `apps/api/app/auth/*, tests/auth/*`
- **Acceptance Criteria:** Section 12.2 controls implemented; AC-02 evidence produced.
- **Testing Requirements:** B-01 to B-05, B-09, S-03, S-06
- **Security Considerations:** Never log tokens or passwords; generic error messages.

### CNV-010 — Password reset, logout-all, rate limiting

- **GitHub Issue:** [#14](https://github.com/mitali2701/Real_time_sales_call_ai/issues/14)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `auth` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-009 (#13)
- **Description:** Complete the account lifecycle (FR-AUTH-04, FR-AUTH-06). Reset flow; session revocation on reset; Postgres-backed rate limiter for auth, upload and AI routes.
- **Expected Files / Modules:** `apps/api/app/auth/*, apps/api/app/core/rate_limit.py`
- **Acceptance Criteria:** Reset tokens single use and expiring; limits enforced with correct headers.
- **Testing Requirements:** B-04, B-06, S-05
- **Security Considerations:** Responses do not reveal whether an email exists.

### CNV-011 — Organisation, membership, invitations, permission matrix

- **GitHub Issue:** [#16](https://github.com/mitali2701/Real_time_sales_call_ai/issues/16)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `orgs` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-009 (#13)
- **Description:** Multi-user organisations with RBAC (FR-ORG-02, FR-ORG-03). Org API; invitations with expiry; `permissions.py` implementing Section 6.3; route dependency that requires a permission; CI check that fails on unprotected routes.
- **Expected Files / Modules:** `apps/api/app/orgs/*, apps/api/app/core/permissions.py`
- **Acceptance Criteria:** Matrix test passes for all roles and routes.
- **Testing Requirements:** B-07, B-08
- **Security Considerations:** Cannot remove the last owner; role changes are audited.

### CNV-012 — Tenant context, RLS and tenancy test suite

- **GitHub Issue:** [#17](https://github.com/mitali2701/Real_time_sales_call_ai/issues/17)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `tenancy` | **Type:** `security`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-007 (#9), CNV-011 (#16)
- **Description:** Make cross-tenant access impossible by construction (Section 12.4). Tenant middleware; transaction-local `app.org_id`; RLS enabled and forced; base repository; catalogue-driven tenancy tests over every tenant table.
- **Expected Files / Modules:** `apps/api/app/core/tenancy.py, alembic RLS migration, tests/tenancy/*`
- **Acceptance Criteria:** Suite shows zero cross-tenant success; unset context returns zero rows.
- **Testing Requirements:** B-10 to B-13
- **Security Considerations:** Ban raw `text()` on tenant tables with a lint rule; review policies by a second person.

### CNV-013 — Audit logging service

- **GitHub Issue:** [#19](https://github.com/mitali2701/Real_time_sales_call_ai/issues/19)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `audit` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-007 (#9)
- **Description:** Append-only record of security events (FR-AUD-01). Audit service; events for auth, role, consent, delete, export and AI tool calls; fail-closed on write errors for security events.
- **Expected Files / Modules:** `apps/api/app/core/audit.py`
- **Acceptance Criteria:** Events appear with request IDs and no sensitive payloads.
- **Testing Requirements:** AC-17 tests
- **Security Considerations:** Audit table has its own RLS policy; no content, tokens or PII in details.

### CNV-014 — Frontend shell and authentication pages

- **GitHub Issue:** [#20](https://github.com/mitali2701/Real_time_sales_call_ai/issues/20)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P0` | **Class:** `A` | **Area:** `web` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-009 (#13)
- **Description:** Usable, branded entry to the product. Vite, React, TypeScript, Tailwind tokens; router and guards; generated API client; register, login, reset, verify pages; error and loading primitives.
- **Expected Files / Modules:** `apps/web/*`
- **Acceptance Criteria:** A user can register, verify, log in and reach an empty dashboard.
- **Testing Requirements:** F-01, F-02, F-07
- **Security Considerations:** No tokens in browser storage; strict CSP header configured.

### CNV-015 — TOTP multi-factor authentication

- **GitHub Issue:** [#29](https://github.com/mitali2701/Real_time_sales_call_ai/issues/29)
- **Milestone:** M1 Identity and Tenancy
- **Priority:** `P2` | **Class:** `B` | **Area:** `auth` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-009 (#13)
- **Description:** Optional second factor (FR-AUTH-05). Enrolment, challenge, recovery codes, step-up for sensitive actions.
- **Expected Files / Modules:** `apps/api/app/auth/mfa.py, apps/web/src/features/security/*`
- **Acceptance Criteria:** Login requires a valid code when enabled; recovery codes work once.
- **Testing Requirements:** B-04 extension
- **Security Considerations:** Secrets encrypted at rest; codes rate limited.

### CNV-016 — Industry template schema and templates

- **GitHub Issue:** [#30](https://github.com/mitali2701/Real_time_sales_call_ai/issues/30)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P0` | **Class:** `A` | **Area:** `business` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-011 (#16)
- **Description:** Make industries data (Section 10.1). JSON schema for templates; General, Car Showroom, Mobile Retail templates complete; seven others seeded; template snapshot on org setup.
- **Expected Files / Modules:** `apps/api/app/business/templates/*`
- **Acceptance Criteria:** Templates validate; applying a template updates settings and product forms.
- **Testing Requirements:** unit tests per template
- **Security Considerations:** Template content is code-reviewed; no executable content in templates.

### CNV-017 — Onboarding wizard (API and UI)

- **GitHub Issue:** [#31](https://github.com/mitali2701/Real_time_sales_call_ai/issues/31)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P0` | **Class:** `A` | **Area:** `onboarding` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-014 (#20), CNV-016 (#30)
- **Description:** Complete business setup (FR-ORG-01). Seven steps from Section 7.2 with persisted progress and per-step validation.
- **Expected Files / Modules:** `apps/api/app/orgs/setup.py, apps/web/src/pages/onboarding/*`
- **Acceptance Criteria:** AC-05 demonstrated end to end.
- **Testing Requirements:** E2E onboarding, F-09
- **Security Considerations:** Cloud-model opt-in requires typed confirmation and defaults to off.

### CNV-018 — Products, services and offers

- **GitHub Issue:** [#32](https://github.com/mitali2701/Real_time_sales_call_ai/issues/32)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P0` | **Class:** `A` | **Area:** `business` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-016 (#30)
- **Description:** Authoritative source of prices and attributes (FR-BIZ-01, FR-BIZ-02). CRUD with template-validated attributes; offers with validity windows; table UI; CSV import is class B.
- **Expected Files / Modules:** `apps/api/app/business/products.py, apps/web/src/pages/products/*`
- **Acceptance Criteria:** AC-06 evidence; unique SKU per organisation.
- **Testing Requirements:** API and UI tests, B-13
- **Security Considerations:** Composite foreign keys prevent cross-tenant references; CSV import validated.

### CNV-019 — Knowledge ingestion and job queue

- **GitHub Issue:** [#33](https://github.com/mitali2701/Real_time_sales_call_ai/issues/33)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P0` | **Class:** `A` | **Area:** `knowledge` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-012 (#17)
- **Description:** Safely turn documents into chunks (FR-KB-01, FR-KB-02). Upload validation; PDF and TXT parsing in a resource-limited worker; heading-aware chunking; document versions; Postgres job queue with SKIP LOCKED.
- **Expected Files / Modules:** `apps/api/app/knowledge/*, apps/api/app/core/jobs.py`
- **Acceptance Criteria:** A document reaches `indexed` with chunks, or `failed` with a reason.
- **Testing Requirements:** unit and integration tests, S-04
- **Security Considerations:** Strip hidden text; flag injection phrases; page, size and time caps.

### CNV-020 — Embeddings, vector index and hybrid retrieval

- **GitHub Issue:** [#34](https://github.com/mitali2701/Real_time_sales_call_ai/issues/34)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P0` | **Class:** `A` | **Area:** `knowledge` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-019 (#33)
- **Description:** Grounded retrieval with a relevance gate (FR-KB-03, FR-KB-04). Embedding adapter; `vector(1024)` column and HNSW index; tsvector and GIN; RRF fusion; iterative scan; threshold from evaluation set.
- **Expected Files / Modules:** `apps/api/app/knowledge/retrieval.py`
- **Acceptance Criteria:** Retrieval returns scored hits with sources; below-threshold returns none.
- **Testing Requirements:** A-04, A-06, A-09
- **Security Considerations:** `org_id` supplied from context only; cross-tenant test included.

### CNV-021 — Knowledge base UI

- **GitHub Issue:** [#35](https://github.com/mitali2701/Real_time_sales_call_ai/issues/35)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P1` | **Class:** `A` | **Area:** `web` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-020 (#34), CNV-014 (#20)
- **Description:** Let admins manage and test knowledge. Upload, status, versions, delete, reindex, retrieval tester showing scores.
- **Expected Files / Modules:** `apps/web/src/pages/knowledge/*`
- **Acceptance Criteria:** Admin can upload, watch indexing, test a query and delete.
- **Testing Requirements:** F-05, F-07
- **Security Considerations:** Show only text; escape everything; deletion confirmed in UI.

### CNV-022 — DOCX and CSV ingestion

- **GitHub Issue:** [#36](https://github.com/mitali2701/Real_time_sales_call_ai/issues/36)
- **Milestone:** M2 Configuration and Knowledge
- **Priority:** `P2` | **Class:** `B` | **Area:** `knowledge` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-019 (#33)
- **Description:** Broader document support. Parsers for DOCX and CSV with the same safety limits.
- **Expected Files / Modules:** `apps/api/app/knowledge/parsers/*`
- **Acceptance Criteria:** Both types index and retrieve correctly.
- **Testing Requirements:** parser tests, S-04
- **Security Considerations:** Disable macros, external links and embedded objects.

### CNV-023 — LLM adapter interface and Ollama HTTP adapter

- **GitHub Issue:** [#37](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-007 (#9)
- **Description:** Replace the subprocess call (F6). `LLMAdapter` protocol; Ollama HTTP adapter with connect, first-token and total timeouts; health probe; structured output; model config from the database.
- **Expected Files / Modules:** `apps/api/app/ai/adapters/*`
- **Acceptance Criteria:** Works on any host; no hardcoded paths; timeouts enforced.
- **Testing Requirements:** A-02, R-13, R-14
- **Security Considerations:** Base URL allow-listed to private addresses; no public Ollama.

### CNV-024 — Model router, secondary model, deterministic fallback

- **GitHub Issue:** [#38](https://github.com/mitali2701/Real_time_sales_call_ai/issues/38)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-023 (#37)
- **Description:** Reliable AI under failure (Section 9.1). Router, circuit breaker, per-org queueing, rules and templates fallback, `ai_usage_logs` (metadata only), quotas.
- **Expected Files / Modules:** `apps/api/app/ai/router.py, apps/api/app/ai/fallback/*`
- **Acceptance Criteria:** AC-13 evidence; every failure ends in fallback or escalation.
- **Testing Requirements:** A-01 to A-03, A-12
- **Security Considerations:** Usage logs hold no prompt text; quotas enforced before the model call.

### CNV-025 — Output schemas, prompts and injection guards

- **GitHub Issue:** [#40](https://github.com/mitali2701/Real_time_sales_call_ai/issues/40)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `security`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-023 (#37)
- **Description:** Fix F5, F7 and F8 in the new stack. Pydantic schemas; per-task prompts with delimited untrusted data; repair retry; output validators for prices, policies and PII; adversarial corpus.
- **Expected Files / Modules:** `apps/api/app/ai/schemas/*, ai/prompts/*, ai/guards/*`
- **Acceptance Criteria:** Injection corpus produces no tool call and no instruction-following.
- **Testing Requirements:** A-04 to A-08
- **Security Considerations:** Model output never reaches SQL, HTML or shell.

### CNV-026 — Speech pipeline: validation, normalisation, transcription

- **GitHub Issue:** [#42](https://github.com/mitali2701/Real_time_sales_call_ai/issues/42)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `speech` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-019 (#33), CNV-027 (#44)
- **Description:** Reliable transcription (FR-CONV-02, FR-CONV-04). Content sniffing; size and duration caps; ffmpeg normalisation; `faster-whisper` worker; temp storage with TTL sweeper; timestamps.
- **Expected Files / Modules:** `apps/api/app/speech/*`
- **Acceptance Criteria:** R-01, R-02 and R-04 pass; temp audio deleted after success and by TTL after failure.
- **Testing Requirements:** S-04, R-01 to R-04
- **Security Considerations:** Random file names; parse in a resource-limited process; no client names on disk.

### CNV-027 — Consent records, gate and retention jobs

- **GitHub Issue:** [#44](https://github.com/mitali2701/Real_time_sales_call_ai/issues/44)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `privacy` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-012 (#17)
- **Description:** No capture without consent (FR-CONV-01, FR-PRIV-01 to 03). Consent API and records; gate in upload and live flows; retention policies; daily deletion job; delete cascade.
- **Expected Files / Modules:** `apps/api/app/consent/*`
- **Acceptance Criteria:** AC-15 and AC-16 evidence.
- **Testing Requirements:** B-17, B-18, consent tests
- **Security Considerations:** Append-only consent history; deletion audited without content.

### CNV-028 — Conversation analysis pipeline

- **GitHub Issue:** [#46](https://github.com/mitali2701/Real_time_sales_call_ai/issues/46)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-024 (#38), CNV-025 (#40), CNV-026 (#42)
- **Description:** Intent, sentiment, entities, requirements, objections, summary (FR-CONV-07). Analysers with rule fallbacks; closed intent enum from the template; persistence of `ConversationAnalysis` v1 with provenance.
- **Expected Files / Modules:** `apps/api/app/conversations/analysis.py`
- **Acceptance Criteria:** R-08 to R-12 pass; schema valid in every case including fallback.
- **Testing Requirements:** R-08 to R-12, A-01
- **Security Considerations:** Sensitive-data masking before persistence.

### CNV-029 — Sales Copilot service

- **GitHub Issue:** [#48](https://github.com/mitali2701/Real_time_sales_call_ai/issues/48)
- **Milestone:** M3 AI and Speech
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-018 (#32), CNV-020 (#34), CNV-028 (#46)
- **Description:** Grounded suggestions (FR-CONV-08). SQL catalogue filter, LLM ranking, objection playbooks, reply drafts, next questions with history de-duplication, sources attached.
- **Expected Files / Modules:** `apps/api/app/ai/agents/sales_copilot.py`
- **Acceptance Criteria:** Every recommended product exists and matches the filters; no price outside the database.
- **Testing Requirements:** A-05, A-10, R-15
- **Security Considerations:** Draft-only tools; acts as the invoking user.

### CNV-030 — Automatic diarization engine

- **GitHub Issue:** [#51](https://github.com/mitali2701/Real_time_sales_call_ai/issues/51)
- **Milestone:** M3 AI and Speech
- **Priority:** `P2` | **Class:** `B` | **Area:** `speech` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-026 (#42)
- **Description:** Automatic speaker labels (FR-CONV-06). `pyannote` community pipeline adapter; word-to-speaker merge; role mapping suggestions; fallback to single speaker.
- **Expected Files / Modules:** `apps/api/app/speech/diarization.py`
- **Acceptance Criteria:** DER measured on the labelled set and recorded.
- **Testing Requirements:** A-14, R-05
- **Security Considerations:** Gated model fetched with a build-time token only; attribution included in NOTICE.

### CNV-031 — Conversations API and UI: live assistant, upload, transcript

- **GitHub Issue:** [#53](https://github.com/mitali2701/Real_time_sales_call_ai/issues/53)
- **Milestone:** M4 UI and CRM
- **Priority:** `P0` | **Class:** `A` | **Area:** `web` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-026 (#42), CNV-027 (#44), CNV-014 (#20)
- **Description:** Replace the legacy UI path with consented, browser-based capture (FR-CONV-03, FR-CONV-05). Conversation endpoints; MediaRecorder chunk upload; job polling; transcript view with role correction.
- **Expected Files / Modules:** `apps/api/app/conversations/*, apps/web/src/pages/conversations/*`
- **Acceptance Criteria:** AC-09 and AC-10 (class A) evidence.
- **Testing Requirements:** R-01 to R-03, F-04, F-06
- **Security Considerations:** Transcript rendered as text; consent banner cannot be bypassed.

### CNV-032 — Sales Copilot panel and confirm-to-create-lead flow

- **GitHub Issue:** [#55](https://github.com/mitali2701/Real_time_sales_call_ai/issues/55)
- **Milestone:** M4 UI and CRM
- **Priority:** `P0` | **Class:** `A` | **Area:** `web` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-029 (#48), CNV-033 (#56)
- **Description:** Close the loop from suggestion to CRM (FR-CONV-08, FR-CRM-02). Panel with questions, objection help, product cards with sources, reply drafts, Create lead with confirmation and idempotency key.
- **Expected Files / Modules:** `apps/web/src/features/copilot/*`
- **Acceptance Criteria:** AC-14 evidence.
- **Testing Requirements:** B-16, E2E
- **Security Considerations:** Lead creation requires explicit user action; AI output shown as text.

### CNV-033 — CRM: customers, leads, tasks, timeline

- **GitHub Issue:** [#56](https://github.com/mitali2701/Real_time_sales_call_ai/issues/56)
- **Milestone:** M4 UI and CRM
- **Priority:** `P0` | **Class:** `A` | **Area:** `crm` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-012 (#17), CNV-016 (#30)
- **Description:** Core CRM (FR-CRM-01, FR-CRM-03, FR-CRM-04). API and UI for customers, leads (template stages), activity timeline, follow-up tasks, tags; assignment by role.
- **Expected Files / Modules:** `apps/api/app/crm/*, apps/web/src/pages/crm/*`
- **Acceptance Criteria:** Create, update, assign, move stages; Sales sees assigned leads only.
- **Testing Requirements:** B-08, B-10, B-16
- **Security Considerations:** Resource-level checks; duplicate customer detection by contact.

### CNV-034 — Dashboard overview with real counts

- **GitHub Issue:** [#58](https://github.com/mitali2701/Real_time_sales_call_ai/issues/58)
- **Milestone:** M4 UI and CRM
- **Priority:** `P1` | **Class:** `A` | **Area:** `analytics` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-033 (#56)
- **Description:** Honest metrics (FR-ANA-01). Counts of conversations, leads, tasks and tickets with date and branch filters computed by SQL; empty states.
- **Expected Files / Modules:** `apps/api/app/analytics/*, apps/web/src/pages/overview/*`
- **Acceptance Criteria:** Numbers equal database counts; no placeholder values anywhere.
- **Testing Requirements:** F-07, API tests
- **Security Considerations:** Aggregates filtered by org and role scope.

### CNV-035 — Playwright E2E for the vertical slice

- **GitHub Issue:** [#60](https://github.com/mitali2701/Real_time_sales_call_ai/issues/60)
- **Milestone:** M4 UI and CRM
- **Priority:** `P0` | **Class:** `A` | **Area:** `qa` | **Type:** `test`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-031 (#53), CNV-032 (#55), CNV-033 (#56), CNV-034 (#58)
- **Description:** Prove integration. Register, verify, onboard, add product, upload knowledge, record or upload consented audio, view analysis, create lead, see dashboard.
- **Expected Files / Modules:** `apps/web/tests/e2e/*, .github/workflows/e2e.yml`
- **Acceptance Criteria:** Passes in CI against Compose stack with stub AI.
- **Testing Requirements:** AC-18
- **Security Considerations:** Test data synthetic; no real audio of real people.

### CNV-036 — Support tickets, escalation and human handoff

- **GitHub Issue:** [#62](https://github.com/mitali2701/Real_time_sales_call_ai/issues/62)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P1` | **Class:** `A` | **Area:** `support` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-033 (#56)
- **Description:** Support workflow (FR-SUP-01, FR-CONV-10). Ticket API and queue UI; escalation reasons; handoff flag on conversations; assignment.
- **Expected Files / Modules:** `apps/api/app/support/*, apps/web/src/pages/tickets/*`
- **Acceptance Criteria:** Escalation from the assistant creates a ticket draft that a person confirms.
- **Testing Requirements:** API and UI tests
- **Security Considerations:** Ticket content treated as untrusted text.

### CNV-037 — AI Customer Assistant console

- **GitHub Issue:** [#64](https://github.com/mitali2701/Real_time_sales_call_ai/issues/64)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P0` | **Class:** `A` | **Area:** `ai` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-020 (#34), CNV-025 (#40), CNV-036 (#62)
- **Description:** Grounded Q and A (Section 13.3). `/assistant/ask`; relevance gate; verification of citations, prices and policies; escalation; console UI.
- **Expected Files / Modules:** `apps/api/app/ai/agents/support.py, apps/web/src/pages/assistant/*`
- **Acceptance Criteria:** AC-08 evidence.
- **Testing Requirements:** A-04 to A-08
- **Security Considerations:** No outbound message without a human; sources shown.

### CNV-038 — Industry workflows: Car Showroom and Mobile Retail

- **GitHub Issue:** [#66](https://github.com/mitali2701/Real_time_sales_call_ai/issues/66)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P1` | **Class:** `A` | **Area:** `industry` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-016 (#30), CNV-029 (#48), CNV-037 (#64)
- **Description:** Prove configurability (Section 10). Seeded demo organisations per template; end-to-end scripted journeys; smoke tests for the seven seeded templates.
- **Expected Files / Modules:** `apps/api/app/business/seeds/*, tests/industry/*`
- **Acceptance Criteria:** Both journeys pass; switching templates changes forms, intents and KPIs without code changes.
- **Testing Requirements:** industry tests
- **Security Considerations:** Synthetic data only; healthcare and finance templates show disclaimers.

### CNV-039 — Analytics breakdowns and exports

- **GitHub Issue:** [#68](https://github.com/mitali2701/Real_time_sales_call_ai/issues/68)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P2` | **Class:** `B` | **Area:** `analytics` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-034 (#58)
- **Description:** Trends, objections, popular products, CSV export. Metric endpoints; charts; export job with permission and audit.
- **Expected Files / Modules:** `apps/api/app/analytics/*`
- **Acceptance Criteria:** Exports contain only the caller's permitted data and are audited.
- **Testing Requirements:** API tests
- **Security Considerations:** CSV injection prevention (prefix risky cells).

### CNV-040 — Security test suite and ZAP baseline

- **GitHub Issue:** [#70](https://github.com/mitali2701/Real_time_sales_call_ai/issues/70)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P0` | **Class:** `A` | **Area:** `qa` | **Type:** `security`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-012 (#17), CNV-025 (#40)
- **Description:** Section 12.9 gates. XSS, CSRF, upload, rate limit, injection corpus, log-scan, port check; ZAP baseline against staging; ASVS tracker.
- **Expected Files / Modules:** `tests/security/*, docs/security/asvs.md`
- **Acceptance Criteria:** AC-19 evidence; findings triaged in issues.
- **Testing Requirements:** S-01 to S-12
- **Security Considerations:** Findings of high severity block release.

### CNV-041 — Complete regression suite R-01 to R-15

- **GitHub Issue:** [#72](https://github.com/mitali2701/Real_time_sales_call_ai/issues/72)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P0` | **Class:** `A` | **Area:** `qa` | **Type:** `test`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-028 (#46)
- **Description:** Protect existing sales-call features. Implement all 15 mapped tests with fixtures; manual real-model evaluation job.
- **Expected Files / Modules:** `tests/regression/*`
- **Acceptance Criteria:** All 15 pass in CI with stubs; evaluation job reports WER and sample outputs.
- **Testing Requirements:** R-01 to R-15
- **Security Considerations:** Fixtures are synthetic or consented.

### CNV-042 — Automation engine with approvals

- **GitHub Issue:** [#75](https://github.com/mitali2701/Real_time_sales_call_ai/issues/75)
- **Milestone:** M5 Workflows and Security
- **Priority:** `P2` | **Class:** `B` | **Area:** `workflows` | **Type:** `feature`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-033 (#56)
- **Description:** Section 13.5 (FR-AUTO-01, FR-AUTO-02). Two triggers, three actions, idempotency, retries, approvals inbox, execution history.
- **Expected Files / Modules:** `apps/api/app/workflows/*`
- **Acceptance Criteria:** A lead-created event creates a follow-up task exactly once, even when replayed.
- **Testing Requirements:** B-16 extension, replay tests
- **Security Considerations:** Sensitive actions require approval; AI cannot approve.

### CNV-043 — Demo deployment

- **GitHub Issue:** [#77](https://github.com/mitali2701/Real_time_sales_call_ai/issues/77)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P0` | **Class:** `A` | **Area:** `deploy` | **Type:** `devops`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-035 (#60), CNV-040 (#70)
- **Description:** Public demo within free-tier limits (Section 14). Cloudflare Pages, Render Free API, Neon database; same-site cookie solution; tunnel or fallback-mode banner; synthetic seed data.
- **Expected Files / Modules:** `infra/render.yaml, apps/web config`
- **Acceptance Criteria:** AC-21 evidence; banner states sleeping and AI mode.
- **Testing Requirements:** smoke test, S-10
- **Security Considerations:** No Ollama or database port public; secrets in provider stores.

### CNV-044 — Staging workflow, smoke tests, health checks

- **GitHub Issue:** [#79](https://github.com/mitali2701/Real_time_sales_call_ai/issues/79)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P0` | **Class:** `A` | **Area:** `devops` | **Type:** `ci`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-043 (#77)
- **Description:** Repeatable releases. `deploy-staging.yml`, migrations step, `/ready`, smoke tests, rollback notes.
- **Expected Files / Modules:** `.github/workflows/deploy-*.yml`
- **Acceptance Criteria:** A merge to `dev` deploys and verifies staging automatically.
- **Testing Requirements:** AC-20, AC-21
- **Security Considerations:** Deploy credentials are environment-scoped secrets.

### CNV-045 — Bug burn-down and accessibility pass

- **GitHub Issue:** [#81](https://github.com/mitali2701/Real_time_sales_call_ai/issues/81)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P1` | **Class:** `A` | **Area:** `web` | **Type:** `fix`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-040 (#70)
- **Description:** Raise quality of the slice. Fix defects from E2E and security runs; axe scan; keyboard run; honest-UI audit.
- **Expected Files / Modules:** `various`
- **Acceptance Criteria:** No open P0 or P1 defects; axe clean on key pages.
- **Testing Requirements:** F-08, F-09, F-10
- **Security Considerations:** Re-run the security suite after fixes.

### CNV-046 — Documentation and release notes

- **GitHub Issue:** [#83](https://github.com/mitali2701/Real_time_sales_call_ai/issues/83)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P0` | **Class:** `A` | **Area:** `docs` | **Type:** `docs`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-043 (#77)
- **Description:** Documentation that matches reality (AC-23). README rewrite with correct run steps; runbooks; API docs; known limitations; classification A to E status table.
- **Expected Files / Modules:** `README.md, docs/*`
- **Acceptance Criteria:** A new developer can run the stack from the README alone.
- **Testing Requirements:** doc walkthrough
- **Security Considerations:** Do not claim features, certifications or compliance that are not evidenced.

### CNV-047 — Release checklist and v0.1.0 tag

- **GitHub Issue:** [#85](https://github.com/mitali2701/Real_time_sales_call_ai/issues/85)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P0` | **Class:** `A` | **Area:** `repo` | **Type:** `release`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-044 (#79), CNV-046 (#83)
- **Description:** Controlled first milestone. PR `dev` to `main`; checklist of Section 20 (milestone subset); tag `v0.1.0`; release notes.
- **Expected Files / Modules:** `CHANGELOG.md`
- **Acceptance Criteria:** All required checks green; checklist completed; tag created from `main`.
- **Testing Requirements:** CI
- **Security Considerations:** Release notes list unverified items and class D and E gaps.

### CNV-048 — Backup and restore rehearsal, key rotation drill

- **GitHub Issue:** [#88](https://github.com/mitali2701/Real_time_sales_call_ai/issues/88)
- **Milestone:** M6 Release 0.1.0
- **Priority:** `P2` | **Class:** `B` | **Area:** `ops` | **Type:** `devops`
- **Status:** Open (Not Started)
- **Dependencies:** CNV-043 (#77)
- **Description:** Prove recovery. Restore a dump to scratch; compare counts; rotate the data key and verify decryption of old data.
- **Expected Files / Modules:** `docs/runbooks/*`
- **Acceptance Criteria:** Both drills completed with recorded results.
- **Testing Requirements:** manual with evidence
- **Security Considerations:** Dumps encrypted; scratch database destroyed after.
