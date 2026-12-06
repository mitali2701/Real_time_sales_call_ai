# CONVORA AI — Web Frontend (`apps/web/`)

React + TypeScript + Vite + Tailwind CSS v4 frontend application for CONVORA AI (*Every Conversation. Smarter Decisions.*).

## Current Milestone State (`CNV-015`)
- **Implemented:**
  - Tailwind CSS v4 design tokens (`src/styles/index.css`) and accessible UI primitives (`Button`, `Input`, `Alert`, `Badge`, `LoadingState`, `EmptyState`).
  - OpenAPI-aligned fetch client (`src/api/client.ts`, `src/api/types.ts`, `src/api/endpoints.ts`) handling HTTPOnly cookie auth (`credentials: "include"`), RFC 9457 `application/problem+json` error parsing (`request_id`), and strictly in-memory CSRF tokens (`src/lib/csrf.ts` — zero tokens stored in `localStorage` or `sessionStorage`).
  - Authentication & MFA flows: `/register`, `/verify-email`, `/login` (with TOTP / recovery code second-factor challenge), `/forgot-password`, `/reset-password`, `/accept-invite`, and `/settings/security` (`src/features/security/MfaSettingsPanel.tsx`).
  - Authenticated `AppShell` with `RequireAuth` guard, active organization switcher (`removeQueries` on tenant switch/logout), RBAC-gated Team/Org/Audit views, and honest `"Not yet available"` placeholders for upcoming M2–M5 modules.
  - Strict Content-Security-Policy & security headers configured in [`vite.config.ts`](vite.config.ts) and [`index.html`](index.html) (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`).
- **AI Copilot, Knowledge Base, Analytics (`M2`–`M5`):** Scheduled in subsequent milestones.

## Production CSP Header Template

Reverse proxies serving static builds (`dist/`) should attach:

```text
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self' https://api.convora.example; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none';
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
X-Frame-Options: DENY
```

## Local Run & Test Commands

```powershell
# From apps/web/
npm install
npm run dev
npm run lint
npm run typecheck
npm test
npm run build
```
