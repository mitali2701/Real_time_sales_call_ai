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
| Documentation | `README.md`, `docs/DEVELOPMENT_SETUP.md`, 86-path `docs/api/README.md`, Class A–E matrix & limitations match code | `[x]` | `apps/api/tests/unit/test_cnv046_docs_consistency.py`, `README.md` |
| Release | `CHANGELOG.md` and Section 20 subset checklist published; `dev` -> `main` release PR opened | `[x]` | [`CHANGELOG.md`](../CHANGELOG.md) |

## Unverified / External-Gated & Full Production Section 20 Items (Explicitly Pending)

| Category | Item | Status | Current Blocker / Gap |
|---|---|---|---|
| Deployment | Neon `convora-staging` PG 16 (`0022`), Render `convora-api-u7vv` `/health`+`/ready` verified; Cloudflare Pages `convora-ai-web` Production (`main`), Render origin alignment, & live `STAGING_URL` automation pending | `[ ]` | `STAGING_URL` / provider secrets unset in GitHub `staging` env; live Production URL & end-to-end auth verification await promotion/deploy |
| Reliability | External Neon encrypted `pg_dump` / `pg_restore` rehearsal & load testing at peak | `[ ]` | Requires live Neon staging/prod credentials and staging environment |
| Security | Independent third-party penetration test, OWASP ZAP live scan report & 30-day sustained monitoring | `[ ]` | Pre-production milestone (`0.1.0`); requires hosted staging URL & external review |
| Privacy / Compliance | Legal review of privacy notice/terms, DPIA, healthcare/banking regulatory sign-off (Class E) | `[ ]` | Legal & compliance sign-off out of scope for engineering `0.1.0` |
| Release | Human owner approval, merge of `dev -> main` PR, and Git tag `v0.1.0` from `main` | `[ ]` | Awaits owner promotion on `main` release PR (do not bypass branch protection) |
