# CONVORA AI Web Application (`apps/web`)

React 19 + TypeScript + Vite 8 + Tailwind CSS v4 frontend for CONVORA AI.

## Implemented Capabilities (`0.1.0` — `M1`–`M6`)

- **Core UI & API Client (`src/api/`, `src/components/`, `src/features/auth/`):**
  - OpenAPI-aligned fetch client (`src/api/client.ts`, `src/api/types.ts`, `src/api/endpoints.ts`) with HTTPOnly cookie auth (`credentials: "include"`), in-memory CSRF tokens (`src/lib/csrf.ts`), global 401 unauthorized session/cache eviction, RFC 9457 `application/problem+json` error parsing (`request_id`, `Retry-After`), and `AbortError` passthrough.
  - `AppShell` with `RequireAuth` & `RequirePermission` guards, active organization switcher (`cancelQueries` + `<Outlet key>` + non-me cache eviction), responsive mobile sidebar, `DemoStatusBanner`, and non-interactive `"Not yet available"` labels for future Class C/D roadmap modules (`Cloud Dialer & SIP`, `Email & Calendar Sync`).
- **Workspace Pages (`src/pages/`):**
  - Auth & Security: `/register`, `/verify-email`, `/login` (with TOTP/recovery MFA), `/forgot-password`, `/reset-password`, `/accept-invite`, `/settings/security` (local QR TOTP MFA with per-user query cache), `/settings/team`, `/settings/audit`.
  - Setup & Knowledge: `/settings/org` (10 industry templates), `/onboarding` (7-step resumable wizard), `/products` (catalogue & local-TZ time-bound offers), `/knowledge` (doc upload, job polling, versions, hybrid RAG tester).
  - Conversations & Copilot: `/conversations`, `/conversations/:id` (mandatory consent gate, self-contained 4s segmented MediaRecorder live capture with MIME-matched extensions & retry, audio upload, XSS-safe transcript, speaker role correction, analysis, Sales Copilot with `verified_price` & confirm-to-create lead, human handoff).
  - CRM, Support, Analytics & Automation: `/dashboard` (real SQL counts), `/crm` (leads board, customers, timeline, tasks, tags), `/tickets`, `/assistant`, `/analytics` (CSP-safe SVG bars & audited CSV export), `/workflows` (preset rules, execution history, approvals inbox).
- **Cloudflare Pages Same-Site Proxy (`functions/_proxy.ts`):**
  - Proxies `/api/*`, `/health`, and `/ready` to `API_ORIGIN`, strips upstream `Domain=` from `Set-Cookie`, strips spoofable headers (`cdn-loop`, `cf-*`, `x-forwarded-*`, `x-org-id`), forwards `cf-connecting-ip`, applies 25s timeout with RFC 9457 502/504 responses, and enforces HSTS.
- **Security Headers:** Strict CSP (`script-src 'self'`, `style-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`) configured across [`vite.config.ts`](vite.config.ts), [`index.html`](index.html), [`public/_headers`](public/_headers), and [`infra/nginx.web.conf`](../../infra/nginx.web.conf).

## Local Development & Verification (Node.js 22+)

```bash
cd apps/web
npm ci
npm run dev      # http://127.0.0.1:5173 (proxies /api, /health, /ready -> http://127.0.0.1:8000)

npm run lint
npm run typecheck
npm test -- --run
npm run build
npx playwright install --with-deps chromium
npm run test:e2e:vertical
```
