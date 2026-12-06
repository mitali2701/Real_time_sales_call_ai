# ADR-001: Strangler Migration Inside the Existing Repository (Blueprint D1)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D1`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 5.3–5.4](../blueprint/CONVORA_AI_Blueprint.md#53-target-repository-layout-same-repository), [Diagram `d01_system.mmd`](../blueprint/diagrams/d01_system.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

The starting baseline (`mitali2701/Real_time_sales_call_ai`) is a single-user ~180-line Streamlit prototype (`codebase/`) with 19 commits on `main`, Agile documentation spreadsheets, and no database, auth, or automated test suite. Creating a separate repository or performing a clean-slate rewrite risks losing git history and breaking existing sales-call functionality before the new stack reaches feature parity.

## Decision

Execute a **strangler migration inside the existing repository**:

1. Keep the legacy prototype runnable without silent behaviour modification (`CNV-003`) and freeze its behaviour under mocked characterisation + `strict=True` xfail defect tests (`CNV-004`).
2. Relocate `codebase/` to `legacy/streamlit_prototype/` with `git mv` in a dedicated move-only commit so `git log --follow` retains commit history (`CNV-005`).
3. Build `apps/api/`, `apps/web/`, `infra/`, and `docs/` alongside `legacy/streamlit_prototype/` across Milestones `M0`–`M4`, retiring Streamlit only after regression suite `R-01`–`R-15` passes against the new stack (`CNV-041`).

## Alternatives Considered

- **New greenfield repository:** Rejected because it fragments git history, splits backlog context, and leaves the original prototype unmaintained.
- **In-place refactoring inside `codebase/`:** Rejected because mixing Streamlit session-state code with FastAPI/SQLAlchemy/React concerns prevents clean testing and deployment boundaries.

## Consequences

- File move history remains inspectable via `git log --follow legacy/streamlit_prototype/app.py`.
- Legacy CI (`.github/workflows/legacy.yml`) guards against accidental prototype regressions until retirement.
- Legacy Streamlit lacks authentication and must remain internal-only, never exposed publicly after M1 authentication lands.

## Security Considerations

- Known baseline vulnerabilities (`F3`–`F8`: upload path traversal, `unsafe_allow_html`, prompt injection, hardcoded path/no timeout, bare `except:`) remain isolated in `legacy/` and documented by `strict=True` `xfail` tests until fixed in `apps/api` and `apps/web`.

## Linked Backlog Issues

- [`CNV-003` (#3)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/3) — Make the prototype runnable without behaviour change
- [`CNV-004` (#5)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/5) — Characterisation tests for the legacy prototype
- [`CNV-005` (#6)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/6) — Repository restructure and skeletons
- [`CNV-041` (#72)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/72) — Complete regression suite R-01 to R-15
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
