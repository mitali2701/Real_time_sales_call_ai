# CONVORA AI — Project Completion Master Audit

**Audit Date:** 2026-12-16  
**Repository:** `mitali2701/Real_time_sales_call_ai`  
**Verified Base Commit (`origin/dev`):** `439ff102763751b60b74335d37b93c71c244ae7f` (PR #197 merged)  
**Production Branch (`origin/main`):** `9b7039e0658116e6a946f96b74e1dc6f4ffd8ec7` (untouched)  
**Open Promotion PR:** `#198` (`chore/promote-dev-to-main` → `main`, `6bddc003c3ba1ea202ce4cabab4327880d767ff1`, UNMERGED)  
**Open Issue:** `#85` (`[CNV-047] Release checklist and v0.1.0 tag`)  
**Live Staging Readiness (`https://convora-api-staging.onrender.com/ready`):** `{"status":"ready","database":"ok","model_adapter":"gemini_primary"}`  
**Live Production Readiness (`https://convora-api-u7vv.onrender.com/ready`):** `{"status":"ready","database":"ok","model_adapter":"deterministic_fallback"}` (pre-promotion baseline)

---

## 1. Executive Summary

CONVORA AI has a solid, security-hardened core architecture across multi-tenant PostgreSQL 16 (31 RLS-forced tables, 22 Alembic migrations), authentication (Argon2id, MFA/TOTP, CSRF, Postgres rate limiting), RAG knowledge ingestion, conversation intelligence, CRM/tickets/workflows, Warm Ivory / Deep Plum UI, and the newly merged Gemini primary/secondary → Ollama provider chain (`#197`) with runtime deterministic fallback removed.

However, this project-wide inspection identified concrete gaps across four layers that should be resolved cleanly before final production promotion:

1. **Public & Onboarding Copy Drift:** `PrivacyPage.tsx`, `TermsPage.tsx`, `LandingPage.tsx`, `OnboardingWizardPage.tsx`, `README.md`, `CHANGELOG.md`, `ARCHITECTURE.md`, `DEVELOPMENT_SETUP.md`, `api/README.md`, `model_outage.md`, `RELEASE_CHECKLIST.md`, `PROJECT_STATUS.md`, `security/asvs.md`, `security/ci-gates.md`, `EMBEDDING_MODELS.md`, and `adr/006` contain outdated claims of deterministic runtime AI fallback or Groq-only inference.
2. **Backend-Implemented Features Missing UI or Operational Wiring:**
   - Notifications (`GET /api/v1/notifications`, `POST /api/v1/notifications/{id}/read`, `NotificationOut`) are completely unwired in `apps/web`, and `SqlWorkflowRepository.mark_notification_read` has a shared read-state bug on org-wide (`user_id IS NULL`) rows.
   - Owner GDPR cascade deletion (`POST /api/v1/privacy/delete`) has no frontend trigger (`CrmPage` / `OrgSettingsPage`).
   - Standalone AI settings & retention policy (`GET/PUT /api/v1/org/ai-settings`, `GET/PUT /api/v1/org/retention`) and `GET /api/v1/ai/health` are unreachable outside `OnboardingWizardPage`.
   - `PATCH /api/v1/customers/{id}` and customer detail `leads`/`tasks` lists are unused in `CrmPage`.
   - `DailyRetentionScheduler` and `PostgresRateLimitBackend.purge_expired` exist in backend modules but are not wired into runtime/manual trigger execution; `audit_days` retention config is not enforced.
3. **Frontend UX, Modal, Permission & Bundle Defects:**
   - Zero route-level `React.lazy()` code splitting (`apps/web/src/App.tsx`) produces a single ~792 kB JS bundle.
   - Delete modals (`ConversationsPage`, `ProductsPage`, `KnowledgePage`) occlude mutation errors behind `fixed inset-0 z-50` backdrops.
   - Missing confirmation dialogs on destructive actions (`TeamSettingsPage` remove/revoke, `ProductsPage` remove offer, `MfaSettingsPanel` disable MFA & regenerate recovery codes).
   - `SalesCopilotPanel` desyncs `<select>` state when inline customer creation succeeds before a failed lead creation; `OnboardingWizardPage` blocks editing tone/escalation when `cloudOptIn` is already enabled.
4. **Security Header, CI Trigger & QA Matrix Gaps:**
   - `infra/nginx.web.conf` drops server security headers inside `location /assets/`, `vite.config.ts` omits `microphone=(self)` and COOP/CORP, `apps/web/functions/_proxy.ts` error responses & `/health`/`/ready` omit hardening headers (`nosniff`, `no-store`).
   - `.github/workflows/ci-api.yml` does not trigger on PR changes to `infra/**`, `docs/**`, `README.md`, or `_headers`, even though API tests assert against those files; `deploy-staging.yml` falls back to `convora-ai-web` (prod) if `CLOUDFLARE_PAGES_PROJECT` is unset; `zap-baseline.yml` races `deploy-staging.yml`.
   - Full parameterized 7-role HTTP RBAC matrix tests (`owner`, `admin`, `manager`, `sales`, `support`, `analyst`, `read_only`) exist only for `/org*` routes, not across non-org feature routers.
   - Missing backend endpoints for GDPR user/customer data export, logged-in password change, user self-delete (`DELETE /me`), and org cascade delete (`org:delete`, `crm:delete`, `support:delete` remain unused permission strings).

---

## 2. Feature Inventory Status

| Domain | Status | Evidence & Notes |
|---|---|---|
| Auth, Sessions, Argon2id, MFA/TOTP, CSRF | **DONE** | `apps/api/app/auth/` — HTTP-only `__Host-convora_sid`, Origin/CSRF enforcement, session revoke. Logged-in `POST /me/password` missing. |
| RBAC (7 roles, 27 permissions) | **PARTIAL** | `app/core/permissions.py` enforces 7 roles; `org:delete`, `crm:delete`, `support:delete` have no endpoints; non-org routes lack 7-role HTTP test matrix. |
| Tenant Isolation & Postgres 16 RLS | **DONE** | 22 Alembic migrations (`0022` head); `ENABLE` + `FORCE ROW LEVEL SECURITY` on all 31 tenant tables for `convora_app`. Minor FK/index gaps noted below. |
| Public Landing, `/demo`, Privacy, Terms | **PARTIAL** | Implemented with Warm Ivory / Deep Plum UI & zero unauthenticated API calls; copy still mentions Groq/fallback summaries instead of Gemini/503. |
| Dashboard & Onboarding Wizard | **PARTIAL** | SQL KPIs + 7-step setup persist cleanly; `OnboardingWizardPage` has Step 6 cloud phrase re-typing bug & lacks `isLoading`/file check; `DashboardPage` hardcodes `Ready` badge. |
| Knowledge Upload & Hybrid RAG | **DONE** | Validated uploads (PDF/DOCX/TXT/MD/CSV), chunk indexing, retrieval with confidence/refusal gate. Modal error occlusion + minor UI polish needed. |
| Speech, Audio, Diarization | **PARTIAL** | Upload validation, FFmpeg 16kHz mono normalization, PII masking, diarization, `HttpWhisperTranscriber` (`http_whisper`) & `FasterWhisperTranscriber` implemented; Render Free uses `STT_BACKEND=stub` (512 MB RAM constraint); no async worker polls `speech.transcribe` if `speech_process_inline=False`. |
| Gemini Primary/Secondary → Ollama Chain | **DONE** | `GeminiLLMAdapter` (`/v1/interactions`, `/v1/models`), fail-closed `503 ai/provider-unavailable`, verified live on staging. Free-tier optimization analysis documented in §5. |
| AI Assistant, Copilot, Analysis | **DONE** | Grounded prompts, price/citation guards, DB provenance (`provider` + `model` + `tier`), zero fake fallback at runtime. |
| CRM (Customers, Leads, Tasks, Tags) | **PARTIAL** | Core CRUD + timeline exist; `PATCH /customers/{id}`, customer detail `leads`/`tasks`, task `lead_id`/`description`, and `SalesCopilotPanel` failure resync missing in UI. |
| Support Tickets & Escalations | **PARTIAL** | Draft -> Human Confirm -> Open/Resolved workflow works; reviewer cannot edit draft subject/priority/assignee before confirming in UI. |
| Workflows, Approvals & Notifications | **PARTIAL** | Rules, executions, human approvals, and notifications backend work; `Notifications` completely missing in `apps/web`, org-wide `user_id IS NULL` read-ack bug in `SqlWorkflowRepository`. |
| Analytics, CSV Export & Audit Logs | **DONE** | Real SQL breakdowns + audited CSV export + cursor-paginated `audit_logs` (`REVOKE UPDATE/DELETE` + trigger). UI `AuditLogsPage` lacks `result` filter & `diff_summary` viewer. |
| Email Delivery (Resend Sandbox) | **PARTIAL** | Honest fail-closed `503 email-sandbox-restricted` + DB rollback verified. Zero-cost Resend sandbox blocks external non-owner recipients until custom domain DNS is verified. |
| Privacy Retention, Cascade Delete & Export | **PARTIAL** | `POST /privacy/delete` & `GET/PUT /org/retention` exist on backend without UI wiring; `DailyRetentionScheduler` unstarted; GDPR data export & `DELETE /me`/`DELETE /org` missing. |

---

## 3. Detailed Defect Register (Priority & Dependencies)

### Critical / P0
- **AUD-01 (P0):** Outdated `"deterministic fallback"` / Groq-only copy in `apps/web/src/pages/public/PrivacyPage.tsx:128-131`, `TermsPage.tsx:73-74`, `LandingPage.tsx:58`, `OnboardingWizardPage.tsx:1124,1138`. *Fix:* Update to accurately describe Gemini / Ollama / fail-closed `503`.
- **AUD-02 (P0):** Outdated documentation across `README.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`, `docs/DEVELOPMENT_SETUP.md`, `docs/PROJECT_STATUS.md`, `docs/RELEASE_CHECKLIST.md`, `docs/api/README.md`, `docs/runbooks/deploy.md`, `docs/runbooks/model_outage.md`, `docs/runbooks/rollback.md`, `docs/runbooks/restore.md`, `docs/runbooks/README.md`, `docs/security/README.md`, `docs/security/asvs.md`, `docs/security/ci-gates.md`, `docs/adr/006-*`, `docs/ai/EMBEDDING_MODELS.md`. *Fix:* Reconcile every file with live verified runtime state.
- **AUD-03 (P0):** Local working tree drift guard (`apps/api/app/ai/adapters/repository.py` and `health.py` must match clean committed `439ff10` without stale tuple-return reversion).

### High / P1
- **FE-01 (P1):** Wire `GET /notifications` & `POST /notifications/{id}/read` into `apps/web/src/api/endpoints.ts` & `AppShell.tsx` notification popover + fix `SqlWorkflowRepository.mark_notification_read` broadcast `user_id IS NULL` bug (`apps/api/app/workflows/repository.py:578-595`).
- **FE-02 (P1):** Wire owner GDPR cascade delete (`POST /privacy/delete`), `PATCH /customers/{id}`, and customer `leads`/`tasks` tabs into `CrmPage.tsx` (`endpoints.ts`).
- **FE-03 (P1):** Expose `GET/PUT /org/ai-settings`, `GET/PUT /org/retention`, and `GET /api/v1/ai/health` inside `OrgSettingsPage.tsx`.
- **FE-04 (P1):** Fix delete modal error occlusion (`ConversationsPage.tsx`, `ProductsPage.tsx`, `KnowledgePage.tsx`).
- **FE-05 (P1):** Add missing destructive `ConfirmDialog` flows (`TeamSettingsPage.tsx`, `ProductsPage.tsx` offers with per-row pending state, `MfaSettingsPanel.tsx` disable MFA / regenerate recovery codes + copy/download recovery codes).
- **FE-06 (P1):** Fix `SalesCopilotPanel.tsx` inline customer creation `customersQuery` invalidation on lead error (`lines 98-130`) and `OnboardingWizardPage.tsx` `cloudConfirmPhrase` bug (`lines 353, 442-446`), missing Step 4 file validation, and missing `isLoading` state.
- **FE-07 (P1):** Route-level `React.lazy()` code splitting in `apps/web/src/App.tsx` + vendor chunking in `vite.config.ts`.
- **BE-01 (P1):** Add parameterized 7-role HTTP RBAC & ownership-scope test matrix (`tests/orgs/test_seven_role_rbac_matrix.py`) across all non-org routers.
- **BE-02 (P1):** Implement GDPR data export (`GET /api/v1/privacy/export` for owner + `GET /api/v1/me/export` for user) and logged-in password change (`POST /api/v1/me/password`) with UI wiring in `SecurityPage.tsx` / `CrmPage.tsx` / `OrgSettingsPage.tsx` (zero destructive migrations needed).
- **BE-03 (P1):** Wire `POST /api/v1/org/retention/purge` (owner manual retention purge trigger calling existing `run_retention_purge_for_org`) + wire `DailyRetentionScheduler` / `PostgresRateLimitBackend.purge_expired` safely behind opt-in worker/cleanup hooks cleanly documented.
- **SEC-01 (P1):** Fix header inheritance in `infra/nginx.web.conf:14-17`, align `apps/web/vite.config.ts:22`, harden proxy error responses (`apps/web/functions/_proxy.ts`) and `/health`/`/ready` headers (`apps/api/app/main.py`).
- **CI-01 (P1):** Expand `.github/workflows/ci-api.yml` path filters to include `infra/**`, `docs/**`, `README.md`, `CHANGELOG.md`, `_headers`, workflows; fix `deploy-staging.yml` fallback project name & wait window; expand `infra/scripts/smoke_check.py` header checks.

### Medium / P2
- **FE-08 (P2):** Fix `ConversationDetailPage.tsx` active-job upload disable, dynamic `max_audio_bytes` from `/speech/health`, show existing `handoff_reason`, unique React keys (`DemoPage.tsx` too), long title wrapping.
- **FE-09 (P2):** Enhance `AuditLogsPage.tsx` (org switch reset, `result` filter, `diff_summary`/`actor_user_id` viewer, cursor history stack), `TicketsPage.tsx` (edit draft before confirm), `WorkflowsPage.tsx` (approvals filter + `payload_json`/`decision_reason`), `AppShell.tsx` mobile `Escape` + focus return, `DashboardPage.tsx` honest status badge, `DemoPage.tsx` query validation, token/radius polish (`KnowledgePage`, `DemoPage`, `TeamSettingsPage`, `OrgSettingsPage`, `ForbiddenPage`, `NotFoundPage`).
- **BE-04 (P2):** `inspect_stt_health` FFmpeg availability check (`shutil.which("ffmpeg")`) cleanly surfacing missing binary in local/non-Docker setups; clean DB FK/index hardening assessment (document safely or evaluate additive migration only if Alembic clean-boot test confirms compatibility).

---

## 4. Free-Tier Constraints & Gemini Optimization Analysis

1. **Verified Free-Tier Gemini Limits (Google AI Studio, `2026-12-16`):**
   - `gemini-3.8-flash`: **5 RPM · 250K TPM · 20 RPD** (active GA; observed transient upstream HTTP `503 service_unavailable` on live staging `/v1/interactions`, though `/v1/models/gemini-3.8-flash` returned `200`).
   - `gemini-3.5-flash-lite`: **15 RPM · 250K TPM · 500 RPD** (active GA; recommended by Google docs for high throughput; **succeeded live on staging** for both `/assistant` and Sales Copilot failover).
   - `gemini-3.1-flash-lite`: **15 RPM · 250K TPM · 500 RPD** (active GA; verified `/v1/models` + structured outputs).
   - `gemini-4-hydrogen`: **5 RPM · 250K TPM · 20 RPD** (active GA).
   - `gemini-2.5-flash`: Deprecated (`auto-routes` to `gemini-3.5-flash-lite`).
   - **Recommendation:** Keeping `gemini-3.8-flash` (primary) → `gemini-3.5-flash-lite` (secondary) maximizes reasoning quality while auto-recovering onto the 500 RPD tier when `3.8-flash` returns `429` or `503`. However, for higher primary reliability and 25× larger daily primary quota on Free Tier (without frequent primary failover latency), operators can optionally set `GEMINI_PRIMARY_MODEL=gemini-3.5-flash-lite` and `GEMINI_SECONDARY_MODEL=gemini-3.1-flash-lite` via Render env vars with zero code edits.
2. **Render Free (`512 MB RAM`, ephemeral disk, idle sleep):** Cannot run Ollama weights (`5–10 GB`) or `faster-whisper` (`75–500 MB`). `OLLAMA_ENABLED=false`, `EMBEDDING_BACKEND=local`, and `STT_BACKEND=stub` remain required defaults unless connected to a private/tunneled Ollama host or cloud HTTPS Whisper (`STT_BACKEND=http_whisper`, e.g., Groq free tier with `whisper-large-v3-turbo`, subject to 25 MB / RPM / RPD caps).
3. **Resend Free Sandbox:** Zero-cost default (`onboarding@resend.dev`) limits outbound email to the account owner's verified email and returns HTTP `403` (handled fail-closed with `503 email-sandbox-restricted`) for external recipients until a custom domain DNS is verified.
