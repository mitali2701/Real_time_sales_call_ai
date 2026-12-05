# Contributing to CONVORA AI

Thank you for contributing to **CONVORA AI** (*Every Conversation. Smarter Decisions.*), hosted in `mitali2701/Real_time_sales_call_ai`.

All changes follow an **issue-first, blueprint-aligned, PR-driven workflow**. Direct pushes to `main` and `dev` are blocked by GitHub branch protection.

---

## 1. Creating & Labeling a New Issue

1. Open a new issue using one of the templates under [`.github/ISSUE_TEMPLATE/`](ISSUE_TEMPLATE/) (`Task`, `Bug Report`, or `Feature Request`; blank issues are disabled via [`config.yml`](ISSUE_TEMPLATE/config.yml), and security vulnerabilities must go to a private GitHub Security Advisory).
2. Assign the issue to the matching milestone (`M0 Foundation` through `M6 Release 0.1.0`).
3. Apply labels from the canonical taxonomy:
   - **Type:** `type:feature`, `type:fix`, `type:test`, `type:docs`, `type:chore`, `type:ci`, `type:security`, `type:devops`, `type:release`
   - **Area:** `area:<module>` (for example `area:repo`, `area:auth`, `area:ai`, `area:speech`, `area:crm`)
   - **Priority:** `priority:P0` (critical blocker), `priority:P1` (core milestone), `priority:P2` (normal/Class B), `priority:P3` (low/future)
   - **Class:** `class:A` (7-day core slice), `class:B`, `class:C`, `class:D`, `class:E`
   - **Status:** `status:backlog`, `status:in-progress`, `status:in-review`, `status:blocked`, `status:needs-info`, `status:done`
4. Confirm dependencies and Acceptance Criteria against [`docs/blueprint/IMPLEMENTATION_REFERENCE.md`](../docs/blueprint/IMPLEMENTATION_REFERENCE.md) before writing code.

---

## 2. Branching Strategy & Release Flow

| Branch | Purpose | Rules |
|---|---|---|
| `main` | Stable released/milestone code | Protected; updated via release PRs from `dev`; no direct pushes, force pushes, or deletions; linear history |
| `dev` | Active development integration branch | Protected; target for all feature/fix/chore/docs/security PRs; no direct pushes, force pushes, or deletions; linear history |
| `feature/CNV-XXX-description` | New feature or task work | Branch from `dev`; short-lived; one issue per branch |
| `fix/CNV-XXX-description` | Bug fixes | Branch from `dev`; include regression test |
| `docs/CNV-XXX-description` | Documentation & tracking updates | Branch from `dev` |
| `chore/CNV-XXX-description` | Refactoring, CI, tooling | Branch from `dev` |
| `security/CNV-XXX-description` | Security hardening | Branch from `dev`; never disclose unpatched vulnerabilities publicly |

- **Feature workflow:** Branch from `dev` → implement and test → open PR targeting `dev` → squash/rebase merge to maintain linear history.
- **Release flow:** Merge `dev` into `main` via an integration/release Pull Request after milestone checks are verified.

---

## 3. Commit Conventions

Follow [Conventional Commits](https://www.conventionalcommits.org/) and reference the task/issue ID:

- `feat(auth): add tenant RLS middleware (Refs CNV-012)`
- `fix(legacy): create audio directory on startup (Refs CNV-003)`
- `docs(audit): record repository baseline decision (Refs #1)`
- `test(legacy): add characterization tests (Refs CNV-004)`
- `chore(governance): configure branch protection and labels (Refs #2)`
- `ci(workflows): add ruff, mypy, and pytest gates (Refs CNV-006)`
- `security(ai): add prompt injection guard (Refs CNV-025)`

---

## 4. Branch Protection, Review Policy & Current Limitations

### Configured Protections (`main` and `dev`)
- **Pull requests required:** Direct pushes that bypass PRs are blocked (`enforce_admins: true`).
- **Linear history required:** Regular merge commits are disallowed (`required_linear_history: true`); use squash or rebase merge.
- **No force pushes or deletions:** `allow_force_pushes: false`, `allow_deletions: false`.
- **Conversation resolution required:** All PR review threads must be resolved before merging (`required_conversation_resolution: true`).
- **Stale approvals dismissed:** `dismiss_stale_reviews: true`.

### Known Single-Contributor & CI Limitations
1. **Approval count (`required_approving_review_count: 0`, `require_code_owner_reviews: false`):** Because `mitali2701` is currently the sole contributor and GitHub blocks self-approving one's own PR, mandatory approval count is set to `0` so PRs remain mergeable without bypassing protection. Once a second collaborator/reviewer joins, raise `required_approving_review_count` to `1` and enable `require_code_owner_reviews: true` in GitHub branch protection settings.
2. **Required status checks (`required_status_checks: null`):** No GitHub Actions workflows exist yet in `.github/workflows/`. Required check contexts (`legacy`, `ci-api`, `ci-web`, `security`, `e2e`) will be enforced incrementally as `CNV-004`, `CNV-006`, and `CNV-035` land.

### Repository Security Settings (Verified Enabled)
- **Secret scanning:** Enabled
- **Secret scanning push protection:** Enabled
- **Dependabot vulnerability alerts & security updates:** Enabled

---

## 5. Pull Request Requirements

Every Pull Request must use [`.github/PULL_REQUEST_TEMPLATE.md`](PULL_REQUEST_TEMPLATE.md) and include:

1. **Summary** of what changed and why.
2. **Linked Issue** (`Refs #N` or `Closes #N` — use `Closes #N` *only* when all acceptance criteria and Definition of Done items are satisfied).
3. **Tests Performed** with exact commands and observed outputs (never fabricate or extrapolate results).
4. **Security Impact** (authN/authZ, tenant isolation, input validation, data handling, AI safety, dependencies).
5. **Known Limitations** clearly documented.

### Merge Rules
- Never push directly to `main` or `dev`, never force-push, and never merge with failing checks.
- Never commit secrets, `.env` files, API keys, personal credentials, or real customer voice/text data.
- Preserve existing sales-call AI behavior during migration (`CNV-003`–`CNV-005`), mock Whisper/Ollama in CI unit tests, and label unfinished UI controls *"Not yet available"*.
- Refresh `docs/PROJECT_STATUS.md` via `python scripts/update_project_status.py` **after** a PR merges into `dev` (from the updated integration branch), rather than committing transient feature-branch snapshots inside feature PRs.
