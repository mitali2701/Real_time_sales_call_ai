# Changelog

All notable changes to **CONVORA AI** (*Every Conversation. Smarter Decisions.*) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [0.1.0] - 2026-12-13 (Release Candidate on `dev` -> `main` PR)

### Added

- **Foundation & Governance (`M0` — `CNV-001`..`CNV-008`):** Strangler-migration monorepo preserving [`legacy/streamlit_prototype/`](legacy/streamlit_prototype/) with characterization tests; FastAPI (`apps/api/`) + React/TypeScript/Vite (`apps/web/`) + Docker Compose PostgreSQL 16 + `pgvector`; Alembic migration chain `0001`–`0022`; CI gates (`ci-api`, `ci-web`, `legacy`, `security` with CodeQL, Gitleaks planted-secret test, pip-audit/dependency-review, CycloneDX SBOM).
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
  - Updated `README.md`, `docs/DEVELOPMENT_SETUP.md`, complete 86-path `docs/api/README.md`, `docs/runbooks/*`, drill evidence (`docs/evidence/CNV-048-drills.md`), and [`docs/RELEASE_CHECKLIST.md`](docs/RELEASE_CHECKLIST.md).
- **Pre-Release Comprehensive Audit Remediation (`PR #158`, `PR #159`, `PR #160`, Batch 4):**
  - Database & security hardening (`0022_audit_fk_indexes_hardening`): column-targeted `ON DELETE SET NULL (<col>)` FKs, missing FK indexes, retention KB preservation, consent withdrawal `conv:delete` guard, per-org rate-limit dependency ordering, CRM `sales` horizontal IDOR closure, `OllamaEmbeddingAdapter` SSRF protection, and `find_unprotected_routes` recursive traversal.
  - Backend reliability & AI hardening: graceful `EmbeddingError` degradation in Copilot/Assistant, isolated quota/usage session commits releasing `FOR UPDATE` locks before LLM calls, workflow retry savepoints & atomic approval locking, tenant-scoped inline KB job execution, Argon2id `asyncio.to_thread` offloading, and SQL CRM deduplication/joins.
  - Frontend contract & UX fixes: self-contained 4s MediaRecorder chunk rotation with MIME-matched extensions, Sales Copilot `verified_price` contract alignment, global 401 session eviction & per-user MFA cache isolation, CSP-safe SVG analytics bars, string/`Retry-After` alerts, and `/forgot-password` access for signed-in users.
  - Deployment & CI fixes: Render production `EMAIL_TRANSPORT=https` + dynamic `$PORT` + `ffmpeg`, Neon `asyncpg` `channel_binding`/`options`/`verify-full` TLS normalization, fixed `deploy-staging.yml` Cloudflare gating (Node 22 + pinned Wrangler), fixed `ai-eval.yml` pip install, and hardened Cloudflare Pages `_proxy.ts` with tests.

### Known Limitations, Unverified Items & Class D / E Gaps

- **Unverified Production Cloudflare Pages Deploy, Live Auth/Email Flow & Live ZAP Scan (`NOT VERIFIED`):** Hosted Neon (`convora-staging`, PostgreSQL 16 + `0022_audit_fk_indexes_hardening`, `convora_app` `NOBYPASSRLS`) and Render Free (`convora-api-u7vv.onrender.com` `/health` + `/ready`) are deployed and verified, and a Cloudflare Pages preview deployment succeeded on `convora-ai-web`. However, Cloudflare Pages Production (`main`) deployment, Render `APP_BASE_URL`/`ALLOWED_ORIGINS` origin alignment, live registration/email-verification flow, GitHub `staging` secrets/`STAGING_URL` automation, and live `zap-baseline.yml` scanning remain `NOT VERIFIED`.
- **Unverified External Encrypted Dump on Hosted Neon:** Automated scratch-DB migration, row-count verification, `DROP DATABASE`, and `dek-v1` -> `dek-v2` MFA key rotation ran cleanly in PostgreSQL 16 CI (`CNV-048`), while `pg_dump | openssl enc` against a hosted Neon instance awaits operator credentials.
- **Offline Deterministic AI Mode & Stub Diarization in Container CI:** Inference degrades safely to deterministic `FallbackRules` when Ollama is absent, and CI E2E runs `DIARIZATION_BACKEND=stub` (genuine pyannote evaluation `16.80%` NIST collar DER / `20.81%` strict collar DER documented separately in `docs/evidence/CNV-030-der-evaluation.md`).
- **Class C / D Disabled Placeholders:** UI explicitly marks `Cloud Dialer & SIP` and `Email & Calendar Sync` as **`Not yet available`**.
- **Class E Non-Claims:** No SOC 2, ISO 27001, HIPAA, PCI-DSS, or independent third-party penetration-test / legal privacy certification is claimed in `0.1.0`.
- **Pending Release Promotion:** Promotion PR `dev` -> `main` and `v0.1.0` tag from `main` await owner review & sign-off per `main` branch protection rules.
