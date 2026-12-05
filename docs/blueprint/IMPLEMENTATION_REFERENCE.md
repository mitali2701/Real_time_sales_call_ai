# CONVORA AI — Implementation Reference Guide

> **Authoritative Reference:** [`CONVORA_AI_Blueprint.md`](CONVORA_AI_Blueprint.md) and [`CONVORA_AI_Blueprint.pdf`](CONVORA_AI_Blueprint.pdf)  
> **Task Specification Source:** [`issues.json`](issues.json) (paired with live GitHub Issues `#1`–`#88`)  
> **Architecture Diagrams:** [`diagrams/`](diagrams/) (`d01`–`d17`, Mermaid `.mmd` + rendered `.png`)

---

## 1. Purpose & Authority

The **CONVORA AI Blueprint** (`CONVORA_AI_Blueprint.md` / `CONVORA_AI_Blueprint.pdf`) is the **primary project planning and architecture reference** for `mitali2701/Real_time_sales_call_ai`.

All engineering, architecture, database, API, security, frontend, speech, AI, workflow, testing, and deployment work in this repository must align with this blueprint and the approved GitHub Issues (`CNV-001` through `CNV-048`).

---

## 2. Mandatory Pre-Implementation Rules

1. **Blueprint Is the Primary Reference:** Every implementation issue (`CNV-XXX`) must be checked against `CONVORA_AI_Blueprint.md` before designing or editing code.
2. **Read Relevant Architecture Sections First:** Before starting any task, read the applicable sections of `CONVORA_AI_Blueprint.md` (see the Section Map below).
3. **Inspect Related Diagrams:** Inspect the corresponding Mermaid source (`.mmd`) and rendered image (`.png`) files under [`diagrams/`](diagrams/) before implementing cross-layer flows.
4. **Follow Target Domain Designs:** Database schemas & RLS policies (Section 11), API contracts & permissions (Section 6), security & consent controls (Section 12), frontend layout & pages (Section 7), AI model routing & prompt guards (Sections 8–9), and end-to-end integration workflows (Section 13) must be followed whenever applicable.
5. **Audit Existing Code Before Changing Anything:** Inspect the actual files currently committed in the repository (`codebase/`, `apps/`, `docs/`, `scripts/`, tests) before applying blueprint changes. Never assume a blueprint-planned module already exists.
6. **Do Not Claim Planned Features as Implemented:** Blueprint sections describe target architecture across Milestones `M0`–`M6`. Never mark or describe planned capabilities as implemented until the code exists, tests run, and acceptance criteria are verified.
7. **Handle Conflicts Transparently:** If the blueprint conflicts with existing committed code or an approved GitHub Issue, **stop and explicitly identify and explain the conflict** (with exact file paths, line references, and options) rather than guessing silently.
8. **No Blind Rewrites:** Follow the strangler migration strategy (Section 5.4). Preserve existing sales-call AI behavior during early milestones (`CNV-003`, `CNV-004`, `CNV-005`) and avoid rewriting unrelated modules.
9. **No Unscoped Feature Invention:** Do **not** invent features, endpoints, schemas, or UI controls outside the blueprint and the approved GitHub Issue scope. Any unfinished UI control must be explicitly labelled `"Not yet available"` per the Definition of Done.
10. **Preserve Original Blueprint Files:** Do not modify `CONVORA_AI_Blueprint.md`, `CONVORA_AI_Blueprint.pdf`, `issues.json`, or `diagrams/*` without explicit owner approval.

---

## 3. Quick Reference Map (Blueprint Sections & Diagrams)

| Work Area | Blueprint Sections | Related Diagrams (`diagrams/`) |
|---|---|---|
| **Baseline Audit & Legacy Prototype** | Sections 1, 2, 2.5, 2.6, 5.4 | `d01_system` |
| **Product Scope & Requirements (FR/NFR)** | Sections 3, 4, 16 | `d01_system` |
| **System & Repo Architecture** | Section 5, Appendix A.2, A.4 | `d01_system`, `d02_fe_be` |
| **Backend API & Permission Matrix** | Section 6 (6.1–6.4) | `d02_fe_be`, `d15_security` |
| **Frontend Architecture & Pages** | Section 7 (7.1–7.2) | `d02_fe_be`, `d03_onboard`, `d11_sales`, `d12_crm` |
| **Speech & Hybrid RAG Pipelines** | Section 8 (8.1–8.2) | `d08_speech`, `d09_rag` |
| **AI Routing, Agents & Prompt Safety** | Section 9 (9.1–9.7), Appendix A.1 | `d06_models`, `d07_agents`, `d10_assistant`, `d11_sales` |
| **Multi-Industry Templates & Config** | Section 10 (10.1–10.2) | `d03_onboard` |
| **Database, pgvector & RLS** | Section 11 (11.1–11.6) | `d14a_er_core`, `d14b_er_ops` |
| **Auth, Tenancy, Consent & Security** | Section 12 (12.1–12.9) | `d04_auth`, `d05_tenant`, `d15_security` |
| **End-to-End Integration Workflows** | Section 13 (13.1–13.6) | `d03_onboard`, `d10_assistant`, `d11_sales`, `d12_crm`, `d13_automation` |
| **CI/CD, Deployment & Environments** | Section 14, Section 17, Appendix A.3 | `d16_cicd`, `d17_deploy` |
| **Testing, Regression (R-01..R-15) & QA** | Sections 15, 16, 18, 20 | `d15_security`, `d16_cicd` |

---

## 4. Standard Implementation Checklist

Before writing code for any `CNV-XXX` task:

1. Read this document ([`IMPLEMENTATION_REFERENCE.md`](IMPLEMENTATION_REFERENCE.md)).
2. Read the relevant sections of [`CONVORA_AI_Blueprint.md`](CONVORA_AI_Blueprint.md) and inspect matching [`diagrams/`](diagrams/) files.
3. Read the exact live GitHub Issue (and cross-check [`issues.json`](issues.json)) for dependencies, expected files, acceptance criteria, required test IDs, and security considerations.
4. Audit the existing codebase state on the target branch (`dev` / `main`).
5. Implement strictly within the approved issue scope—no secret exposure, no hardcoded local machine paths, no unverified claims.
6. Run syntax, lint, type, security, and test checks as applicable and report observed results accurately.
