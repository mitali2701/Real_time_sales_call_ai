# CONVORA AI — Staging UAT Sign-Off & Release Preflight Report

- **Repository:** `mitali2701/Real_time_sales_call_ai`
- **Brand:** CONVORA AI — *Every Conversation. Smarter Decisions.*
- **Verified Staging Commit (`dev` HEAD):** `5c9556a62cf1a532155814a824307cf58a40ea3e`
- **Untouched Release Branch (`main` HEAD):** `9b7039e0658116e6a946f96b74e1dc6f4ffd8ec7`
- **Staging Frontend:** `https://staging.convora-ai-web-staging.pages.dev`
- **Staging Backend:** `https://convora-api-staging.onrender.com`
- **Report Date (UTC):** `2026-12-15`

---

## A. Executive Summary & Verdicts

| Gate | Verdict | Rationale |
|---|---|---|
| **Staging Functional & UI UAT** | **PARTIALLY COMPLETE — CORE WORKFLOWS PASS WITH SANDBOX & SAFETY GATES** | All `20` Chrome-tested + owner-confirmed functional workflows (`UAT-01`, `UAT-03`–`UAT-20`, `UAT-22`) **PASS** on staging `5c9556a6`. External email flows (`UAT-02`, external team invites in `UAT-21`) remain **BLOCKED** by Resend sandbox (`EMAIL_FROM=onboarding@resend.dev`), and destructive GDPR cascade deletion (`UAT-21`) was **NOT EXECUTED** in staging for data safety. |
| **Staging Infrastructure & Security** | **PASS** | Neon `convora-staging-ci` (`PostgreSQL 16.16`, `0022_audit_fk_indexes_hardening`, `31` forced-RLS tables, `convora_app` `NOBYPASSRLS`), Render `convora-api-staging` (`/health` `200`, `/ready` `200` `openai_compatible_primary`), Cloudflare Pages `convora-ai-web-staging` (strict CSP, `HSTS`, `XFO: DENY`), and post-merge `dev` CI (`deploy-staging` `49360632205`, `security` `49360632228`, `zap-baseline` `49360632369`) are all green. |
| **Production Readiness** | **CONDITIONAL HOLD — AWAITING EMAIL DOMAIN DECISION & EXPLICIT RELEASE AUTHORIZATION** | Engineering scope on `dev` (`79` commits ahead of `main`) is verified and healthy on staging. However, `main` (`9b7039e0`) and production (`convora-api-u7vv` running `deterministic_fallback`, `convora-ai-web` missing PR `#191`–`#194` public/UI updates) have not yet been promoted, and general public email verification/invites remain **BLOCKED** until either a verified custom domain replaces `onboarding@resend.dev` or a sandbox-only/owner-gated beta limitation is explicitly accepted. |

---

## B. Staging Environment & Chrome UAT Verification (`5c9556a6`)

### 1. Live Staging Checks Performed in Chrome & HTTP Audits (`2026-12-15`)

- **Public Routes & Legal Pages (`/`, `/demo`, `/privacy`, `/terms`):** Warm Ivory (`#FAF8F5`) / Deep Plum UI verified at `1440x900` and `375x812`; `DemoStatusBanner` reports `/ready: ready · db: ok` (`model_adapter: openai_compatible_primary`).
- **Authentication & Session Persistence (`/login`, `/dashboard`):** Reload on `/dashboard` preserved session (`GET /api/v1/me [200]`); UI `Sign out` (`POST /api/v1/auth/logout [204]`) returned to `/login` and subsequent unauthenticated `/dashboard` navigation redirected to `/login` (`401`).
- **Live Groq AI & Hybrid RAG (`/assistant`, `/knowledge`, `/conversations/:id`):**
  - `POST /api/v1/assistant/ask [200]` returned live `openai/gpt-oss-120b` (`tier: primary`) grounded response with `2` retrieved citations, and safely refused a prompt-injection probe (`Injection Guard Active`, `0%` confidence, zero secret leakage).
  - `POST /api/v1/knowledge/search [200]` verified vector + keyword RRF retrieval against `Convora Synthetic KB` (`indexed`, `v1`).
  - `/conversations/:id` verified Consent Gate (`recording: granted`, `transcription: granted`), Whisper segments, Conversation Analysis (`Intent: product_enquiry`, `Sentiment: positive (0.92)`), Human Handoff UI, and live Sales Copilot recommendations (`Convora Starter Plan`).
- **Operations, Governance & Export (`/crm`, `/products`, `/tickets`, `/workflows`, `/analytics`, `/settings/*`, `/onboarding`):**
  - `/crm`: `Leads Pipeline (2)`, `Customers (2)`, stage selector, timeline events, tags, and tasks queue inspected cleanly.
  - `/products`: `CONVORA-STARTER-01` (`Convora Starter Plan`, `USD 49.00`, `active`) and template schema inspected cleanly.
  - `/tickets`: Created synthetic `[UAT-TEST] Verification inquiry` (`POST /api/v1/tickets [201]`), filtered `Closed`/`All`, and closed (`PATCH /api/v1/tickets/{id} [200]`) with zero external emails sent.
  - `/workflows`: Inspected rule `kh`, execution history (`200`), and `Approvals Inbox` (`200`) without executing external side effects.
  - `/analytics`: Switched `Leads by Stage` -> `Top Intents` (`200`) and executed `Export CSV` (`POST /api/v1/exports [202]` -> `GET /api/v1/exports/{id}/download [200]`, `text/csv`).
  - `/settings/audit`: Filtered `action=assistant.ask` (`200`) and verified keyboard `Tab` focus onto `region "Audit logs table"` with visible focus ring.
  - `/settings/org`, `/onboarding`, `/settings/team`, `/settings/security`: Inspected org template snapshot (`General Sales and Customer Support`), `2 / 7` wizard state, `Last owner` team guard, and TOTP MFA status without modifying secrets or sending invites.
  - **Mobile (`375x812`):** Verified zero page-level horizontal overflow across `/dashboard`, `/analytics`, `/conversations`, and `/settings/audit` with working mobile navigation drawer.
  - **Console & Network Errors:** `0` JS `pageerror`s and `0` unexpected HTTP `>=400` responses during all authenticated checks (only expected `401` on unauthenticated `/api/v1/me` probes).

### 2. Owner-Confirmed Manual UAT Items (`2026-12-15`)

The repository owner manually executed and confirmed **PASS** on the remaining previously unexecuted non-destructive staging checks (no fabricated screenshots or telemetry claimed):

- **TOTP / MFA pairing & verification** (`UAT-04`)
- **Live browser microphone capture** (`UAT-10`)
- **Transcript speaker role correction & PII redaction** (`UAT-11`)
- **Remaining non-destructive interactive manual checks** (`UAT-05`, `UAT-06`, `UAT-07` flows)

---

## C. Updated `UAT-01` to `UAT-22` Matrix

> **Honesty rule:** Overall staging UAT is **NOT** marked 100% PASS because external email delivery (`UAT-02`, external `UAT-21` invites) remains **BLOCKED** by the Resend sandbox and destructive GDPR cascade deletion (`UAT-21`) was intentionally **NOT EXECUTED** in staging.

| ID | Test Case | Status | Verification Evidence / Attribution |
|---|---|---|---|
| `UAT-01` | Public landing and demo | **PASS** | Verified on staging `5c9556a6` in Chrome UI (`/`, `/demo`, `/privacy`, `/terms`). |
| `UAT-02` | Registration and email verification | **BLOCKED** | External recipient delivery blocked (`403`) by Resend sandbox `EMAIL_FROM=onboarding@resend.dev`; `/auth/verify/resend` (`202`) & owner verification tested earlier (`2026-12-14`) + automated CI. |
| `UAT-03` | Login, refresh persistence and logout | **PASS** | Verified on staging `5c9556a6` in Chrome UI (`/dashboard` reload, `Sign out` `[204]`, `/dashboard` -> `/login` redirect). |
| `UAT-04` | Password reset and TOTP MFA | **PASS** | `/settings/security` verified in Chrome on `5c9556a6` + manual TOTP/MFA confirmed PASS by owner + `/auth/password-reset/request` (`202`) + CI (`test_cnv015_mfa.py`). *(External password-reset email recipients remain gated by Resend sandbox in `UAT-02`.)* |
| `UAT-05` | 7-step onboarding wizard | **PASS** | Inspected `/onboarding` Steps 3 & 7 on `5c9556a6` Chrome UI + owner confirmation + automated E2E/CI. |
| `UAT-06` | Industry templates and organization settings | **PASS** | Inspected `/settings/org` on `5c9556a6` Chrome UI + owner confirmation + automated CI. |
| `UAT-07` | Products and Services CRUD | **PASS** | Inspected `/products` (`Convora Starter Plan`) on `5c9556a6` Chrome UI + prior staging CRUD (`2026-12-14`) + E2E/CI. |
| `UAT-08` | Knowledge upload and hybrid RAG | **PASS** | Verified `Convora Synthetic KB` & live `POST /api/v1/knowledge/search` in Chrome on `5c9556a6` + upload verified earlier on staging. |
| `UAT-09` | Conversation consent and audio upload / Whisper | **PASS** | Consent Gate, upload UI, & Whisper segments verified in Chrome on `5c9556a6`; live `whisper-large-v3-turbo` upload verified earlier on unchanged backend (`1d5edd2`) + CI. |
| `UAT-10` | Live browser microphone capture | **PASS** | `Live Browser Capture` UI & `Permissions-Policy: microphone=(self)` verified on `5c9556a6` + live microphone test confirmed PASS by owner (`2026-12-15`). |
| `UAT-11` | Transcript speaker correction and redaction | **PASS** | Role correction controls & transcript view verified on `5c9556a6` + manual correction/redaction checks confirmed PASS by owner (`2026-12-15`) + CI (`CNV-028`, `CNV-031`). |
| `UAT-12` | Conversation analysis | **PASS** | Verified `Intent: product_enquiry`, `Sentiment: positive (0.92)` on `5c9556a6` Chrome UI + live Groq `openai/gpt-oss-120b` analysis (`5808f92` / `1d5edd2`). |
| `UAT-13` | Sales Copilot | **PASS** | Verified live AI copilot card, follow-ups, draft & `Convora Starter Plan` in Chrome on `5c9556a6`. |
| `UAT-14` | AI Customer Assistant and prompt-injection refusal | **PASS** | Verified live on `5c9556a6` Chrome UI (`openai/gpt-oss-120b` grounded reply + citations, and prompt-injection safe refusal `0%`). |
| `UAT-15` | CRM customers, leads, tasks, tags and timeline | **PASS** | Verified `/crm` pipeline, customers, timeline, tags & task filter in Chrome on `5c9556a6` + prior staging lead creation + CI. |
| `UAT-16` | Support tickets and escalation | **PASS** | Verified `/tickets` create (`[201]`), filter, close (`[200]`), and Human Handoff UI in Chrome on `5c9556a6`. |
| `UAT-17` | Workflows and human approvals | **PASS** | Verified `/workflows` rule detail, execution history (`[200]`), & `Approvals Inbox` (`[200]`) in Chrome on `5c9556a6` + CI engine suite. |
| `UAT-18` | Dashboard real SQL counts | **PASS** | Verified live SQL KPIs & reload persistence on `/dashboard` in Chrome on `5c9556a6`. |
| `UAT-19` | Analytics and audited CSV export | **PASS** | Verified chart switching (`Top Intents`) & real CSV download (`202` -> `200`, `text/csv`) on `/analytics` in Chrome on `5c9556a6`. |
| `UAT-20` | Audit logs viewer and filtering | **PASS** | Verified `/settings/audit` filter (`action=assistant.ask`) & keyboard `Tab` scroll-region focus in Chrome on `5c9556a6`. |
| `UAT-21` | Team invitations, RBAC and GDPR cascade delete | **BLOCKED** | `/settings/team` `Last owner` protection verified in Chrome on `5c9556a6` & RBAC/RLS verified in PG16 CI (**PASS**); **External team invite email is BLOCKED** by Resend sandbox; **GDPR cascade deletion is NOT EXECUTED** in staging for safety (covered by automated CI). |
| `UAT-22` | Mobile responsiveness at 375px | **PASS** | Verified `375x812` across `/dashboard`, `/analytics`, `/conversations`, `/settings/audit` & public/auth pages (`0` horizontal overflow, working drawer). |

---

## D. Read-Only Release Preflight Audit (`2026-12-15`)

| Audit Domain | Result | Observed Evidence |
|---|---|---|
| **Git Branches & PR Queue** | **PASS (Safe State)** | `origin/dev` at `5c9556a6`; `origin/main` untouched at `9b7039e0` (`79` commits behind `dev`); `0` open PRs prior to this report PR; Issue `#85` remains `OPEN`. |
| **CI & Automated Suites** | **PASS** | Latest `dev` (`5c9556a6`): `deploy-staging` (`49360632205`), `security` (`49360632228`), `zap-baseline` (`49360632369`) green. Latest `ci-web` & `e2e` on PR `#194` HEAD `958a95a0` (`49359764311`, `49359764326`) green. Latest `ci-api` on last backend change `b71c3fcb` (`49246740049`) green. Local `apps/api`: `ruff` (`0`), `mypy` (`0` across `108` files), `pytest tests/unit tests/security tests/regression` (`122 passed`, only `test_s09` fails locally solely because gitignored `.env` exists on disk). |
| **Staging Health & Security Headers** | **PASS** | `https://convora-api-staging.onrender.com/ready` -> `200` (`database: ok`, `openai_compatible_primary`); `https://staging.convora-ai-web-staging.pages.dev/` -> `200` with strict CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `HSTS`; CORS `Origin: https://evil.example` rejected (`400`, no `ACAO`). |
| **Production Health vs Drift (`main`)** | **DRIFT IDENTIFIED (Untouched)** | `https://convora-api-u7vv.onrender.com/health` -> `200` (`environment: production`), `/ready` -> `200` (`database: ok`, `model_adapter: deterministic_fallback`). `https://convora-ai-web.pages.dev/` -> `200` (`HTML len=483`, serving pre-PR `#191`–`#194` `main` build). |
| **Database Migrations & RLS** | **PASS** | Schema chain at `0022_audit_fk_indexes_hardening`; staging Neon PG `16.16` confirmed with `pgcrypto`, `vector`, `convora_app` (`NOBYPASSRLS`), `31` forced-RLS tables, and PITR restore + DEK rotation drills in [`CNV-048-drills.md`](CNV-048-drills.md). Production DB/credentials untouched. |
| **Deployment Config (`infra/render.yaml`, `wrangler.toml`)** | **PASS** | `infra/render.yaml` keeps fail-closed free-tier defaults (`ALLOW_CLOUD_INFERENCE=false`, `STT_BACKEND=stub`, secrets `sync: false`); `apps/web/wrangler.toml` keeps `API_ORIGIN` server-side in Pages Functions proxy (`VITE_API_BASE_URL=/api/v1`). |
| **Public Pages (`/`, `/demo`, `/privacy`, `/terms`)** | **PASS** | Verified live (`200`, strict CSP, Customer-facing SaaS copy + synthetic read-only `/demo` + December 2026 Privacy/Terms) on staging `5c9556a6`. |
| **Email Provider / Domain Verification** | **BLOCKED (External Gate)** | `EMAIL_FROM=onboarding@resend.dev` sandbox remains active; external public signup verification, password reset, and teammate invites return HTTP `403` for non-owner recipients until a custom sender domain is DNS-verified in Resend ([`docs/runbooks/deploy.md`](../runbooks/deploy.md#resend-email-modes-zero-cost-sandbox-vs-custom-domain)). |
| **Non-Blocking Findings** | **LOW / INFO** | (1) `/robots.txt` and `/sitemap.xml` hit the Cloudflare Pages SPA fallback (`HTML len=1171`) because [`apps/web/public/`](../../apps/web/public/) contains only `_headers`. (2) Chrome DevTools logged `autocomplete` suggestion notices on `/settings/audit` and `/settings/security`. (3) Manual `/settings/privacy` renders `HTTP 404 Page not found` (retention & consent controls live on `/onboarding` Step 7 and `/conversations/:id`). (4) Unrelated non-required `Workers Builds: real-time-sales-call-ai` Git check fails at repo root without impacting Cloudflare Pages `convora-ai-web`. (5) External offline AES-256 `pg_dump`, 3rd-party pentest, and legal review remain open in [`docs/RELEASE_CHECKLIST.md`](../RELEASE_CHECKLIST.md). |

---

## E. Production Safety Confirmation

- `origin/main` was **not** modified (`9b7039e0658116e6a946f96b74e1dc6f4ffd8ec7`).
- Production frontend (`https://convora-ai-web.pages.dev`) and production backend (`https://convora-api-u7vv.onrender.com`) were probed read-only and **not** modified or redeployed.
- Production databases, Render/Cloudflare/Resend secrets, DNS records, and Resend configuration were **not** modified.
- Destructive GDPR cascade deletion was **not** executed; external emails were **not** sent.
- No release tag (`v0.1.0`) was created and GitHub Issue `#85` remains `OPEN`.
