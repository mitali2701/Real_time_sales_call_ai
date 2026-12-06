# ADR-003: React + TypeScript + Vite SPA Frontend (Blueprint D3)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D3`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 5.2–5.3](../blueprint/CONVORA_AI_Blueprint.md#52-technology-decisions), [Section 7](../blueprint/CONVORA_AI_Blueprint.md#7-frontend-architecture-and-pages), [Diagram `d02_fe_be.mmd`](../blueprint/diagrams/d02_fe_be.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

The legacy Streamlit UI relies on script-rerun execution, mixes client/server concerns (causing `F9` duplicate transcription on reruns and `F4` unescaped `unsafe_allow_html` sinks), records server hardware audio instead of browser `MediaRecorder` audio, and cannot provide multi-tenant auth pages, RBAC navigation guards, accessible WCAG 2.2 AA components, or static CDN hosting.

## Decision

Build the production web application under `apps/web/` as a **React + TypeScript + Vite** single-page application using Tailwind CSS, React Router, TanStack Query (with org-scoped query keys), React Hook Form, Zod, and Vitest/Playwright testing, while retaining `legacy/streamlit_prototype/` internally until parity.

## Alternatives Considered

- **Continuing with Streamlit:** Cannot enforce multi-page RBAC routing cleanly, suffers rerun state bugs, cannot capture browser `MediaRecorder` chunks reliably, and cannot deploy as a zero-cost static CDN bundle.
- **Next.js (SSR):** Unnecessary server-side rendering complexity for an authenticated behind-login SaaS console and adds Node runtime hosting requirements instead of Cloudflare Pages static assets.

## Consequences

- `apps/web/` compiles to static assets (`dist/`) deployable on Cloudflare Pages commercial free tier.
- Unimplemented controls must explicitly carry `"Not yet available"` labelling per the Definition of Done.
- Production cookies require same-site origin alignment (custom domain subdomains or `/api/*` proxy) documented in Section 12.2 / 14.2.

## Security Considerations

- React renders transcripts, AI suggestions, and documents as plain text (never `dangerouslySetInnerHTML`), resolving `F4` stored/reflected XSS risks.
- No credentials, tokens, or PII are persisted in `localStorage` or `sessionStorage`.

## Linked Backlog Issues

- [`CNV-014` (#20)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/20) — Frontend shell and authentication pages
- [`CNV-017` (#31)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/31) — Onboarding wizard (API and UI)
- [`CNV-031` (#53)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/53) — Conversations API and UI: live assistant, upload, transcript
- [`CNV-035` (#60)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/60) — Playwright E2E for the vertical slice
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
