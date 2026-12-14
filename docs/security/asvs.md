# CONVORA AI — OWASP ASVS Level 2 Security Verification Tracker (`CNV-040`)

> **Target Standard:** OWASP Application Security Verification Standard (ASVS) v4.0.3 — **Level 2 Target Checklist**  
> *(No third-party certification claimed; tracked per Blueprint Section 4.2 & Section 12.9.)*

## Summary

All core Level 1 and Level 2 application security controls implemented across Milestones M0–M5 are mapped below with verification test references (`S-01`–`S-12`, `A-01`–`A-14`, `B-01`–`B-18`) and CI workflow enforcement.

## ASVS Chapter Mapping

| Chapter | Requirement Area | CONVORA AI Control & Module | Status | Verification Evidence |
|---|---|---|---|---|
| **V1 Architecture** | Layered design, typed contracts, fail-closed defaults | Router → Service → `TenantScopedRepository`; Pydantic `extra="forbid"`; no raw tenant SQL | **Verified** | `app/core/tenancy.py`, `test_cnv012_postgres.py` |
| **V2 Authentication** | Argon2id password hashing, 12+ char policy, session rotation, progressive lockout, TOTP MFA + recovery codes | `PasswordService`, `AuthService`, `MfaService`, `SqlRateLimitService` | **Verified** | `S-05`, `S-06`, `test_cnv010_rate_limits.py`, `test_cnv015_mfa.py` |
| **V3 Session Mgmt** | `HttpOnly`, `SameSite=Lax`, `Secure` (prod) cookies; SHA-256 token hashing; revoke-all-sessions | `app/auth/security.py`, `app/auth/router.py` | **Verified** | `S-06`, `test_cnv009_auth.py` |
| **V4 Access Control** | Deny-by-default server RBAC (`7` roles × `27` permissions), own-resource scoping, PostgreSQL `FORCE ROW LEVEL SECURITY` (`convora_app`), Platform Admin blocked from tenant content | `app/core/permissions.py`, `TenantContextMiddleware`, Alembic RLS policies | **Verified** | `S-12`, `test_cnv011_rbac.py`, `test_cnv012_postgres.py`, `test_cnv039_postgres.py` |
| **V5 Validation & Encoding** | Strict Pydantic schemas, SQLAlchemy parameterization, LIKE wildcard escaping, CSV formula neutralization (`'=`), plain-text React rendering, HTML escaping | `sanitize_csv_cell`, `_escape_like`, React JSX escaping, no `dangerouslySetInnerHTML` | **Verified** | `S-01`, `S-02`, `test_cnv039_analytics_exports.py`, `F-04` |
| **V6 Cryptography** | Keyed HMAC-SHA256 rate-limit/webhook signatures, AES-GCM/Fernet TOTP encryption via `DATA_ENCRYPTION_KEY`, startup key strength validation | `app/config.py`, `app/auth/mfa.py`, `app/core/webhooks.py` | **Verified** | `S-11`, `test_cnv015_mfa.py` |
| **V7 Logging & Auditing** | Append-only PostgreSQL `audit_logs` (`REVOKE UPDATE/DELETE`), SAVEPOINT audit writes, secret/PII scrubber (`sanitize_audit_diff`), `X-Request-ID`, sanitized email failure logs | `app/core/audit.py`, `app/auth/email.py` | **Verified** | `S-07`, `test_cnv013_audit.py`, `test_security_and_email.py` |
| **V8 Data Protection** | Consent gates before capture/transcription, retention TTL expiry jobs, customer erasure cleanup, metadata-only AI logs | `app/consent/*`, `PII scrubber` | **Verified** | `test_cnv027_consent.py`, `test_cnv031_postgres.py` |
| **V9 Communications** | SSRF protection on Ollama (`validate_private_ollama_url`), cloud LLM (`validate_public_https_endpoint`), HTTP Whisper (`validate_stt_https_url`), and HTTPS email endpoints (DNS check, redirect block, IPv4-mapped IPv6 block) | `app/ai/adapters/base.py`, `app/speech/transcriber.py`, `app/auth/email.py` | **Verified** | `test_cnv023_adapters.py`, `test_openai_compat_adapter.py`, `test_stt_http_whisper.py` |
| **V10 Malicious Code** | Magic-byte MIME verification, polyglot/traversal rejection, oversize rejection, private tenant storage keys | `app/speech/validator.py`, `app/knowledge/sanitizer.py`, `app/knowledge/storage.py` | **Verified** | `S-04`, `test_cnv019_knowledge.py`, `test_cnv026_speech_pipeline.py` |
| **V12 Files & Uploads** | Private filesystem storage rooted outside web root (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`) | `LocalFileStorageBackend`, `/exports/{id}/download` | **Verified** | `S-04`, `test_cnv039_analytics_exports.py` |
| **V13 API & Webhooks** | CSRF double-submit + `Origin` check on all cookie mutations, `Idempotency-Key`, 5-minute webhook replay + nonce validation | `verify_csrf_and_origin`, `verify_signed_webhook_request` | **Verified** | `S-03`, `S-11`, `test_cnv040_security_suite.py` |
| **V14 Configuration & CI** | Pin third-party Actions to 40-char SHAs, CodeQL (Python + JS/TS), `gitleaks` history scan + planted-secret test, `pip-audit`, `npm audit`, CycloneDX SBOM, live ZAP staging baseline | `.github/workflows/security.yml`, `zap-baseline.yml`, `ci-api.yml`, `ci-web.yml` | **Verified in CI & Staging** | `S-08`, `S-09`, `S-10`, ZAP runs `49144051466` / `49216758301` |

## Dynamic DAST / ZAP Baseline Gate (`CNV-040`)

- **Workflow:** `.github/workflows/zap-baseline.yml`
- **Policy:** Runs OWASP ZAP baseline (`ghcr.io/zaproxy/zaproxy:stable`) against the isolated staging target (`https://staging.convora-ai-web-staging.pages.dev`) on `dev` pushes and `workflow_dispatch`. High-severity findings fail the release gate (`CNV-047`).
- **Triage Log:** No open High/Critical SAST (`CodeQL`), dependency (`pip-audit`/`npm audit`), secret (`gitleaks`), or staging ZAP findings exist (`0` High; `1` Medium confirmed Cloudflare static-asset `ACAO: *` false positive documented in [`../reports/STAGING_DEPLOYMENT_SECURITY_REPORT.md`](../reports/STAGING_DEPLOYMENT_SECURITY_REPORT.md)).
