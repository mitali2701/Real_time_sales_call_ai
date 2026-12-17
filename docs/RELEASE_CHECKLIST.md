# Release Readiness Checklist — CONVORA AI `0.1.0` (`CNV-047`)

This checklist tracks the **M6 Milestone Subset** of Blueprint Section 20 honestly against verified evidence in the repository. Items requiring external production infrastructure, legal counsel, or third-party audits remain explicitly unchecked (`[ ]`).

## M6 `0.1.0` Milestone Verification Subset

| Category | Check | Status | Verification Evidence |
|---|---|---|---|
| Security | Tenant isolation (`FORCE ROW LEVEL SECURITY`) & server-derived context verified against PG 16 | `[x]` | `apps/api/tests/integration/test_cnv012_postgres.py` + AST guard in CI |
| Security | Security suite (`S-01`–`S-12`), CodeQL (Python + JS/TS), Gitleaks planted-secret test, pip-audit/SBOM green | `[x]` | `apps/api/tests/security/test_cnv040_security_suite.py`, `.github/workflows/security.yml` |
| Security | Envelope DEK key rotation (`dek-v1` -> `dek-v2`) implemented and drilled in PostgreSQL 16 | `[x]` | `apps/api/tests/unit/test_cnv048_key_rotation.py`, `apps/api/tests/integration/test_cnv048_postgres.py` |
| Quality | Full regression suite `R-01`–`R-15` implemented and passing in CI | `[x]` | `apps/api/tests/regression/test_r01_to_r15.py` |
| Quality | Playwright vertical-slice E2E + `@axe-core/playwright` (`F-08`), keyboard run (`F-09`), honest UI (`F-10`) green | `[x]` | `apps/web/tests/e2e/vertical-slice.spec.ts`, `.github/workflows/e2e.yml` |
| Operations | Operational runbooks (`deploy`, `rollback`, `restore`, `key_rotation`, `suspend_tenant`, `model_outage`) committed | `[x]` | [`docs/runbooks/README.md`](runbooks/README.md) |
| Documentation | `README.md`, `docs/DEVELOPMENT_SETUP.md`, complete `docs/api/README.md`, Class A–E matrix & limitations match code | `[x]` | `apps/api/tests/unit/test_cnv046_docs_consistency.py`, `README.md` |
| Deployment (Staging) | Isolated Neon staging PG 16 (`convora-staging-ci`, `0023`), Render `convora-api-staging`, Cloudflare Pages `convora-ai-web-staging`, & GitHub `staging` workflow (`STAGING_URL`) green | `[x]` | `.github/workflows/deploy-staging.yml` (`49775091071`, `ae5e6d5a`), `docs/reports/ZERO_COST_PUBLIC_BETA_LAUNCH_READINESS.md` |
| Security (Staging DAST) | Live OWASP ZAP baseline scan executed against `https://staging.convora-ai-web-staging.pages.dev` (`0` High findings) | `[x]` | `.github/workflows/zap-baseline.yml` (runs `49144051466`, `49216758301`) |
| Reliability (Staging PITR) | Neon staging PITR branch restore rehearsal (`PG 16.16`, `pgcrypto`, `vector`, `0022`, `convora_app` `NOBYPASSRLS`, 31 forced-RLS tables) & branch teardown | `[x]` | Verified on `convora-staging-ci` (`restore-drill-cnv048`) |
| Deployment (Production) | Production `convora-ai-web` (`https://convora-ai-web.pages.dev`) + `convora-api-u7vv` live on `main` (`db7524bd`), Neon `royal-star-79531199` migrated to `0023` + `convora_app` (`NOBYPASSRLS`) | `[x]` | `.github/workflows/deploy-production.yml` (`49826741258`), Render `dep-dchr256q1p3s73dhr320`, Cloudflare Pages `952f6331`, `smoke_check.py` + authenticated Chrome UAT |
| Live AI / STT Inference | Staging & Production Gemini (`gemini_primary`: `gemini-3.8-flash`) + Groq Whisper (`http_whisper`, `whisper-large-v3-turbo`, `ffmpeg_available: true`) live; staging `.wav` upload + mocked CI green (prod browser file-picker `.wav` upload NOT EXECUTED under MCP sandbox) | `[x]` | Prod `/ready` (`gemini_primary`), `/api/v1/speech/health` (`ready: true`), live Chrome Gemini grounded Q&A |
| Release | `CHANGELOG.md`, Section 20 subset checklist, and owner-approved `dev -> main` runtime promotion (`PR #198` / `#208`) | `[x]` | [`CHANGELOG.md`](../CHANGELOG.md), `PR #198` (`b318e583`), `PR #208` (`db7524bd`) |

## Unverified / External-Gated & Post-0.1.0 Items (Explicitly Pending)

| Category | Item | Status | Current Blocker / Gap |
|---|---|---|---|
| Email Delivery | Verified custom sender domain in Resend/Brevo (SPF/DKIM/DMARC) replacing sandbox `EMAIL_FROM=onboarding@resend.dev` | `[ ]` | Strict ₹0 budget without custom domain; external email verification & invites work via GitHub OAuth / single-use invite links |
| Reliability | External encrypted `pg_dump`/`pg_restore` file archive drill & sustained peak load testing (Neon Free 6h history window) | `[ ]` | Requires operator offline encrypted archive & staging load harness |
| Security | Independent third-party penetration test & 30-day sustained production monitoring | `[ ]` | Post-`0.1.0` operational milestone; requires external review & telemetry |
| Privacy / Compliance | Legal review of privacy notice/terms, DPIA, healthcare/banking regulatory sign-off (Class E) | `[ ]` | Legal & compliance sign-off out of scope for engineering `0.1.0` |
| Release | Git tag `v0.1.0` created from final `main` release-docs commit & Issue `#85` closed | `[ ]` | Tagged immediately after this docs update merges to `main` (see Issue `#85`) |
