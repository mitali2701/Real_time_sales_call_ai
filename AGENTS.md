# AGENTS.md — CONVORA AI Repository Instructions

This repository (`mitali2701/Real_time_sales_call_ai`) hosts **CONVORA AI** (*Every Conversation. Smarter Decisions.*).

All coding agents and contributors working in this repository must follow an **issue-first, blueprint-aligned, verification-driven** workflow.

---

## Authoritative Blueprint Reference

Before implementing any CONVORA AI GitHub Issue:
1. Read `docs/blueprint/IMPLEMENTATION_REFERENCE.md`.
2. Read the relevant section from `docs/blueprint/CONVORA_AI_Blueprint.md`.
3. Inspect related diagrams under `docs/blueprint/diagrams/`.
4. Read the exact GitHub Issue acceptance criteria.
5. Audit the current code.
6. Implement only the approved scope.
7. Verify tests and update tracking.

---

## Non-Negotiable Engineering & Governance Rules

- **Issue-First & Strict Scope:** Work only on the active `CNV-XXX` issue on a dedicated branch (`feature/CNV-XXX-short-description`, `fix/...`, `docs/...`, `chore/...`). Do not jump ahead to unapproved features or blindly rewrite existing modules.
- **No Direct Pushes to Protected Branches:** Never push directly to `main`, never force-push, and never auto-merge pull requests.
- **Honesty & Verification:** Never claim planned blueprint features are implemented unless verified in committed code and passing checks. Never report tests as passing unless actually executed after the final edit.
- **Preserve Existing Behavior:** Preserve the legacy sales-call prototype workflow (`codebase/` -> `legacy/streamlit_prototype/`) during migration milestones per `CNV-003`–`CNV-005`.
- **Conflict Resolution:** If existing code or a GitHub Issue conflicts with `docs/blueprint/CONVORA_AI_Blueprint.md`, document and explain the conflict explicitly before making architectural changes.
- **Security & Privacy:** Never commit secrets, `.env` files, personal credentials, hardcoded local user paths, or real customer audio/transcripts.
- **Blueprint Integrity:** Do not modify `docs/blueprint/CONVORA_AI_Blueprint.md`, `docs/blueprint/CONVORA_AI_Blueprint.pdf`, `docs/blueprint/issues.json`, or `docs/blueprint/diagrams/*` without explicit owner approval.
