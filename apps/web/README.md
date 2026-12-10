# CONVORA AI Web Application (`apps/web`)

React 19 + TypeScript + Vite + Tailwind CSS v4 frontend for CONVORA AI.

## Current Milestone State (`CNV-021` in M2)
- **Implemented:**
  - Tailwind CSS v4 design tokens (`src/styles/index.css`) and accessible UI primitives (`Button`, `Input`, `Alert`, `Badge`, `LoadingState`, `EmptyState`, `PasswordStrengthMeter`).
  - OpenAPI-aligned fetch client (`src/api/client.ts`, `src/api/types.ts`, `src/api/endpoints.ts`) handling HTTPOnly cookie auth (`credentials: "include"`), `FormData` multipart uploads with CSRF, RFC 9457 `application/problem+json` error parsing (`request_id`), and strictly in-memory CSRF tokens (`src/lib/csrf.ts` — zero tokens stored in `localStorage` or `sessionStorage`).
  - Authentication & MFA flows: `/register`, `/verify-email`, `/login` (with TOTP / recovery code second-factor challenge), `/forgot-password`, `/reset-password`, `/accept-invite` (including MFA challenge when an invited existing user has MFA enabled), and `/settings/security` (`src/features/security/MfaSettingsPanel.tsx` with local SVG QR rendering).
  - M2 Workspace & Configuration flows: `/settings/org` (industry templates & snapshot upgrades), `/onboarding` (7-step resumable wizard), `/products` (products, services & time-bound offers), and `/knowledge` (`.pdf`/`.txt`/`.docx`/`.csv` upload, job polling, immutable versions, XSS-safe hybrid RAG tester, confirmed deletion).
  - Authenticated `AppShell` with `RequireAuth` & `RequirePermission` guards, active organization switcher (`removeQueries` on tenant switch/logout), RBAC-gated views, and honest `"Not yet available"` placeholders for upcoming M3–M5 modules (`Live Calls`, `Analytics`).
  - Strict Content-Security-Policy & security headers configured in [`vite.config.ts`](vite.config.ts), [`index.html`](index.html), [`public/_headers`](public/_headers), and [`infra/nginx.web.conf`](../../infra/nginx.web.conf) (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`).
- **AI Copilot, Knowledge Base, Analytics (`M2`–`M5`):** Scheduled in subsequent milestones.

## Local Development

```bash
cd apps/web
npm ci
npm run dev
```

Default dev server runs on `http://127.0.0.1:5173` and proxies `/api` and `/health` to `http://127.0.0.1:8000`.

## Environment Configuration

- `VITE_API_BASE_URL` (optional): Override API origin when hosting the SPA separately from the FastAPI backend (for example, `https://api.example.com`). Leave unset when using same-origin hosting or the Vite dev proxy.

## Security Headers & Production Deployment

- `vite.config.ts` serves development-only `connect-src` (`'self' http://127.0.0.1:8000 http://localhost:8000`) on `npm run dev` and strict production headers (`connect-src 'self'`, `frame-ancestors 'none'`, no `'unsafe-inline'`) on `npm run preview`.
- Static CDN hosts use `public/_headers`.
- Reverse-proxy Nginx deployments use [`infra/nginx.web.conf`](../../infra/nginx.web.conf).

## Verification

```bash
npm run lint
npm run typecheck
npm test
npm run build
npx playwright install --with-deps chromium
npm run test:e2e
npm audit --audit-level=high
```
