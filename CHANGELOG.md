# Changelog

All notable changes to **CONVORA AI** (*Every Conversation. Smarter Decisions.*) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [0.1.0] - 2026-12-17 (Zero-Cost Public Beta Release on `main`)

### Added

- **Foundation & Governance (`M0` — `CNV-001`..`CNV-008`):** Strangler-migration monorepo preserving [`legacy/streamlit_prototype/`](legacy/streamlit_prototype/) with characterization tests; FastAPI (`apps/api/`) + React/TypeScript/Vite (`apps/web/`) + Docker Compose PostgreSQL 16 + `pgvector`; Alembic migration chain `0001`–`0023`; CI gates (`ci-api`, `ci-web`, `legacy`, `security` with CodeQL, Gitleaks planted-secret test, pip-audit/dependency-review, CycloneDX SBOM).
- **Identity, Multi-Tenancy & Audit Security (`M1` — `CNV-009`..`CNV-015`):**
  - Cookie sessions (`__Host-convora_sid`, `HttpOnly`, `SameSite=Lax`, CSRF + `Origin` validation), Argon2id password hashing, PostgreSQL HMAC-keyed rate limits, email verification, password reset.
  - Organizations, memberships, hashed single-use invitations, 7-role / 27-permission RBAC matrix (`owner` through `read_only`), last-owner protection.
  - PostgreSQL 16 `FORCE ROW LEVEL SECURITY` across all tenant tables (`convora_app` role), `TenantContextMiddleware`, AST raw-SQL guard.
  - Append-only sanitized `audit_logs` (`503` fail-closed on critical writes) and AES-256-GCM TOTP MFA with recovery codes and dual-key `DATA_ENCRYPTION_KEY` rotation (`CNV-048`).
- **Configuration, Catalogue & Hybrid RAG (`M2` — `CNV-016`..`CNV-022`):**
  - 10 JSON Schema validated industry templates (Class A: `general`, `car_showroom`, `mobile_retail`; Class B seeded: 7 domains with compliance notices on `healthcare_admin` & `banking_support`).
  - Resumable 7-step Onboarding Wizard (`branches`, typed `"ENABLE CLOUD INFERENCE"` cloud opt-in gate, retention settings).
  - Authoritative SQL Catalogue (`products`, `offers`), `.txt`/`.pdf`/`.docx`/`.csv` upload parsing & sanitization (XXE/zip-bomb/CSV-formula stripping), PostgreSQL `FOR UPDATE SKIP LOCKED` job queue, and pgvector HNSW + GIN FTS RRF hybrid retrieval with abstention calibration.
- **Local-First AI & Speech Pipeline (`M3` — `CNV-023`..`CNV-030`):**
  - Provider-neutral `LLMAdapter`, SSRF-guarded `OllamaHttpLLMAdapter`, `ModelRouter` (primary -> secondary -> deterministic `FallbackRules` -> human escalation), per-org atomic daily quotas, prompt-injection delimiting, Luhn/PII masking.
  - Append-only consent records, withdrawal derived-data purge preserving consent audit proof, retention deletion ordering protecting Knowledge Base files, audio validation/normalisation/transcription (`CNV-026`), structured `ConversationAnalysisV1`, grounded `SalesCopilot` suggestions, and speaker diarization (`CNV-030` — `16.80%` NIST `0.25s` collar DER / `20.81%` strict `0.0s` collar DER on offline AMI evaluation sample).
- **Frontend Product & CRM Slice (`M4` — `CNV-031`..`CNV-035`):**
  - Conversations UI (consented MediaRecorder chunked upload + file upload, polling, XSS-safe transcript, speaker role correction), Sales Copilot confirm-to-create-lead, CRM (`customers`, `leads`, `tasks`, `tags`), live SQL dashboard metrics, and Docker Compose Playwright vertical-slice E2E.
- **Support, Industry Workflows, Analytics, Security & Automation (`M5` — `CNV-036`..`CNV-042`):**
  - Support tickets & human handoff (`POST /tickets/{id}/confirm`), grounded AI Customer Assistant (`/assistant/ask` with source citations & refusal-to-draft).
  - Analytics time-series/breakdowns (`/analytics/{metric}`) and CSV-formula-safe audited exports (`/exports`).
  - Idempotent workflow automation (`lead.created`, `ticket.escalated`, retry budget, unique `(org_id, workflow_id, idempotency_key)`) and human-only approvals.
  - Security test suite (`S-01`–`S-12`), regression suite (`R-01`–`R-15`), and OWASP ASVS notes (`docs/security/asvs.md`).
- **Deployment, Accessibility, Documentation & Drills (`M6` — `CNV-043`..`CNV-048`):**
  - `infra/render.yaml`, Cloudflare Pages same-site proxy (`apps/web/functions/`), `_headers`, `/ready` DB + AI probe, `DemoStatusBanner`, `.github/workflows/deploy-staging.yml`, `infra/scripts/smoke_check.py`.
  - WCAG 2.0/2.1 AA Playwright `@axe-core/playwright` checks (`F-08`), keyboard onboarding run (`F-09`), non-interactive `"Not yet available"` roadmap labels (`F-10`).
  - Updated `README.md`, `docs/DEVELOPMENT_SETUP.md`, complete 87-path `docs/api/README.md`, `docs/runbooks/*`, drill evidence (`docs/evidence/CNV-048-drills.md`), and [`docs/RELEASE_CHECKLIST.md`](docs/RELEASE_CHECKLIST.md).
- **Free-Tier Gemini AI Upgrade, UI Redesign & Master Completion (`PR #194`, `PR #196`, `PR #197`+):**
  - Migrated all pages to the Warm Ivory / Deep Plum design system with accessible keyboard navigation (`AppShell` notifications + `Escape` focus return, scrollable tables) and explicit Resend sandbox error handling without silent DB state or false success (`PR #194`, `PR #196`).
  - Replaced deterministic AI text fallback on live AI endpoints with Google Gemini free-tier primary (`gemini-3.8-flash`) -> secondary (`gemini-3.5-flash-lite`) -> optional Ollama fallback -> fail-closed HTTP `503` unavailability, verified live on isolated staging (`PR #197`).
  - Added `/api/v1/me/password`, `/api/v1/me/export`, `/api/v1/privacy/export`, `/api/v1/org/retention/purge`, `SttHealthOut.ffmpeg_available`, standalone Org AI/Retention/Purge settings UI, CRM Customer Edit + GDPR controls, Security password change + data export, route lazy-splitting, and a live 7-role HTTP RBAC matrix suite.
- **Post-Promotion Hardening, Staging Verification & Configurable Cloud AI/STT (`PR #175`–`PR #184`):**
  - Sanitized email delivery failure logging without exposing PII, tokens, or API keys (`PR #175`).
  - Offloaded Argon2id password hashing via `asyncio.to_thread` and added defensive global `500` exception handler preserving `X-Request-ID` and security headers (`PR #176`).
  - Added semantic `id`, `name`, and `autocomplete` attributes across frontend forms (`PR #177`).
  - Bound GitHub `staging` environment and fixed OWASP ZAP Docker container `/home/zap` permissions, plus `COOP: same-origin` / `CORP: same-origin` headers and CodeQL v4.39.6 lockstep bump (`PR #178`, `PR #179`, `PR #180`).
  - Migrated frontend lint rules to `eslint-plugin-react-hooks@7.1.1` and resolved all 17 React 19 hooks violations across 14 components (`PR #181`).
  - Added fail-closed `OpenAICompatibleLLMAdapter` (`LLM_PROVIDER=openai_compatible` behind `ALLOW_CLOUD_INFERENCE=true` + SSRF protection) and honest UI AI status copy (`PR #182`).
  - Added gated `HttpWhisperTranscriber` (`STT_BACKEND=http_whisper` behind `ALLOW_CLOUD_INFERENCE=true` + SSRF protection), configurable CPU/int8 lazy-loaded `FasterWhisperTranscriber`, `GET /api/v1/speech/health`, and honest stub UI alert (`PR #184`).
- **Free-Tier Zero-Cost Public Beta Onboarding, Email & Speech Hardening (`PR #201`–`PR #205`):**
  - Added optional Brevo Transactional v3 HTTPS email sender (`EMAIL_TRANSPORT=brevo`) alongside Resend, with fail-closed database rollback on `EmailSandboxRestrictedError` (`PR #201`, `PR #196`).
  - Published explicit Gemini Free Tier (`Used to improve our products: Yes`) and Groq Speech-to-Text retention disclosures across `/privacy` and `/terms` (`PR #202`).
  - Added Groq Whisper 25 MB normalized 16 kHz mono WAV guardrails (`max_cloud_audio_bytes`) on `SttHealthOut` and surfaced `job.last_error` honestly in conversation transcription UI without false-success notifications (`PR #204`).
  - Implemented GitHub OAuth 2.0 Authorization Code + PKCE (`S256`) authentication backed by server-side single-use `oauth_states` (`0023_github_oauth_identities`), explicit `mode=link` account linking (`/me/oauth`, `/settings/security`), anti-account-takeover email collision protection (`account_exists_use_password`), MFA challenge CSRF retrieval (`GET /api/v1/auth/mfa/session`), single-use `delivery_mode=link` team invitations, and `MAX_ORGS_PER_USER` workspace quotas (`PR #205`).
- **Pre-Release Comprehensive Audit Remediation (`PR #158`, `PR #159`, `PR #160`, Batch 4):**
  - Database & security hardening (`0022_audit_fk_indexes_hardening`): column-targeted `ON DELETE SET NULL (<col>)` FKs, missing FK indexes, retention KB preservation, consent withdrawal `conv:delete` guard, per-org rate-limit dependency ordering, CRM `sales` horizontal IDOR closure, `OllamaEmbeddingAdapter` SSRF protection, and `find_unprotected_routes` recursive traversal.
  - Backend reliability & AI hardening: graceful `EmbeddingError` degradation in Copilot/Assistant, isolated quota/usage session commits releasing `FOR UPDATE` locks before LLM calls, workflow retry savepoints & atomic approval locking, tenant-scoped inline KB job execution, Argon2id `asyncio.to_thread` offloading, and SQL CRM deduplication/joins.
  - Frontend contract & UX fixes: self-contained 4s MediaRecorder chunk rotation with MIME-matched extensions, Sales Copilot `verified_price` contract alignment, global 401 session eviction & per-user MFA cache isolation, CSP-safe SVG analytics bars, string/`Retry-After` alerts, and `/forgot-password` access for signed-in users.
  - Deployment & CI fixes: Render production `EMAIL_TRANSPORT=https` + dynamic `$PORT` + `ffmpeg`, Neon `asyncpg` `channel_binding`/`options`/`verify-full` TLS normalization, fixed `deploy-staging.yml` Cloudflare gating (Node 22 + pinned Wrangler), fixed `ai-eval.yml` pip install, and hardened Cloudflare Pages `_proxy.ts` with tests.

### Known Limitations, Unverified Items & Class D / E Gaps

- **Zero-Cost Production Beta Deployed & Verified on `main`:** Production (`https://convora-ai-web.pages.dev` via Cloudflare Pages `952f6331-6bfa-40f4-9511-acbc758b3a32`, `https://convora-api-u7vv.onrender.com` via Render `dep-dchr256q1p3s73dhr320`) and isolated staging (`https://staging.convora-ai-web-staging.pages.dev`, `https://convora-api-staging.onrender.com`) are deployed with Neon PostgreSQL `0023_github_oauth_identities`, 31 forced-RLS tables, and restricted `convora_app` (`NOBYPASSRLS`). Live production smoke checks and authenticated Chrome UAT verified GitHub OAuth 2.0 PKCE onboarding, `gemini_primary` (`gemini-3.8-flash`) grounded Q&A, CRM, Tickets, Workflows, Analytics CSV export, Audit Logs, and `375px` responsive layout.
- **External Email Delivery Restricted Until Custom Domain Verified:** Resend sandbox (`EMAIL_FROM=onboarding@resend.dev`) and Brevo without an authenticated custom domain cannot reliably deliver verification/password-reset emails to arbitrary public addresses without DNS verification (SPF/DKIM/DMARC). Zero-cost public onboarding is provided via **GitHub OAuth (`PR #205`)** and **single-use shareable invite links**, while password-based verification emails remain enforced for password signups.
- **Free-Tier AI, Speech & Hosting Constraints:** Live text AI (`gemini-3.8-flash` -> `gemini-3.5-flash-lite`) and Groq Speech-to-Text (`http_whisper`, `whisper-large-v3-turbo`, 25 MB normalized WAV clip limit, 10 RPM / 100 RPD free quota) are configured and verified on both **staging** and **production** (`/ready` reports `gemini_primary`; `/api/v1/speech/health` reports `ready: true`, `ffmpeg_available: true`). Live browser multipart `.wav` upload and transcription polling passed on staging and in automated mocked CI/unit tests, whereas production Chrome UI `.wav` file-picker upload was **NOT EXECUTED** due to browser automation `workspace_roots` sandbox restrictions. Do not send confidential customer/PII data to consumer/free-tier AI services. Neon Free enforces a 6-hour history window (manual snapshots only), and Render Free (512 MB RAM) sleeps after idle (~30–50s wake-up) without `preDeployCommand` or co-located local LLM/faster-whisper weights.
- **Encrypted Dump Archive (NOT VERIFIED Externally):** Automated PostgreSQL 16 scratch restore & `dek-v1` -> `dek-v2` MFA key rotation (`CNV-048`) and Neon staging PITR branch restore are verified; external `pg_dump | openssl enc` archive verification awaits operator storage/credentials.
- **Stub Diarization in Container CI:** CI E2E runs `DIARIZATION_BACKEND=stub` (genuine pyannote evaluation `16.80%` NIST collar DER / `20.81%` strict `0.0s` collar DER documented separately in `docs/evidence/CNV-030-der-evaluation.md`).
- **Class C / D Disabled Placeholders:** UI explicitly marks `Cloud Dialer & SIP` and `Email & Calendar Sync` as **`Not yet available`**.
- **Class E Non-Claims:** No SOC 2, ISO 27001, HIPAA, PCI-DSS, or independent third-party penetration-test / legal privacy certification is claimed in `0.1.0`.
