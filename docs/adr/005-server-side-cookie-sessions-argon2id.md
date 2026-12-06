# ADR-005: Server-Side Sessions in `HttpOnly` Cookies with Argon2id (Blueprint D5)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D5`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 12.2](../blueprint/CONVORA_AI_Blueprint.md#122-authentication), [Diagrams `d04_auth.mmd`](../blueprint/diagrams/d04_auth.mmd), [`d15_security.mmd`](../blueprint/diagrams/d15_security.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

SaaS authentication must prevent credential theft via XSS, support immediate session revocation ("log out everywhere", password reset, tenant suspension), enforce active organization context without client tampering, and protect password hashes against offline brute-force attacks.

## Decision

1. **Password Hashing:** Hash passwords with **Argon2id** (`argon2-cffi`, minimum OWASP parameters tuned on deployment hardware, minimum 12-character password policy).
2. **Server-Side Sessions:** Issue 256-bit random session identifiers stored **hashed** in PostgreSQL `sessions` (`revoked_at`, 60-minute idle and 12-hour absolute defaults), delivered via `__Host-convora_sid` cookie (`HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`).
3. **Session Lifecycle & CSRF:** Regenerate session IDs on login, MFA completion, and role changes; revoke all user sessions on password reset or "logout all"; require per-session `X-CSRF-Token` header plus `Origin` / `Fetch-Metadata` verification on unsafe HTTP methods.

## Alternatives Considered

- **Stateless JWTs in `localStorage`:** Vulnerable to XSS token exfiltration and cannot support instant server-side revocation or organization switching without short-TTL refresh-token complexity.
- **External Hosted Auth (Auth0 / Clerk / Keycloak):** Class D cost/service dependency conflict with the free-first baseline and duplicates server-side tenant membership lookups.

## Consequences

- Browser JavaScript never reads session credentials, eliminating `localStorage` token leakage.
- Instant server-side revocation takes effect on the next request (`B-05`).
- Production web and API deployments must appear same-site (subdomains under one registrable domain or `/api` CDN proxy).

## Security Considerations

- Tokens and passwords are never logged; account enumeration is prevented via identical generic `202` / refusal responses on registration and password reset; progressive delays and `429` rate limits protect auth endpoints.

## Linked Backlog Issues

- [`CNV-009` (#13)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/13) — Registration, email verification, login, logout, sessions
- [`CNV-010` (#14)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/14) — Password reset, logout-all, rate limiting
- [`CNV-015` (#29)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/29) — TOTP multi-factor authentication
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
