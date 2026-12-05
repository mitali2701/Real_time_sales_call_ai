# Contributing to CONVORA AI

Thank you for contributing to **CONVORA AI** (*Every Conversation. Smarter Decisions.*), hosted in the existing repository `mitali2701/Real_time_sales_call_ai`.

All changes follow an **issue-first, PR-driven workflow**. Direct pushes to `main` are prohibited.

---

## 1. Issue-First Development

1. Find or create an issue in GitHub before writing code or documentation.
2. Confirm the issue's **Milestone**, **Priority**, **Dependencies**, and **Acceptance Criteria**.
3. If an issue is blocked by an unresolved dependency, resolve or coordinate the dependency first.
4. Keep one logical issue per branch and pull request.

---

## 2. Branching Strategy

| Branch | Purpose | Rules |
|---|---|---|
| `main` | Released, tagged code (`v0.1.0+`) | Protected; merge only via release PR from `dev` (or approved setup PR); no direct pushes; no force pushes |
| `dev` | Active integration branch | Protected; PR required; required CI checks green; linear history |
| `feature/CNV-XXX-description` | New features | Branch from `dev`; short-lived; one issue per branch |
| `fix/CNV-XXX-description` | Bug fixes | Branch from `dev`; include regression test |
| `docs/CNV-XXX-description` | Documentation & tracking updates | Branch from `dev` (or `main` during initial M0 setup) |
| `chore/CNV-XXX-description` | Refactoring, CI, tooling | Branch from `dev` |
| `security/CNV-XXX-description` | Security hardening | Require careful review; never disclose unpatched vulnerabilities in public issues |

Examples:
- `feature/CNV-012-tenant-rls`
- `fix/CNV-003-broken-imports`
- `docs/CNV-008-architecture-adrs`

---

## 3. Commit Conventions

Follow [Conventional Commits](https://www.conventionalcommits.org/) and reference the task ID:

- `feat: add tenant RLS middleware (Refs CNV-012)`
- `fix: create audio directory on startup (Refs CNV-003)`
- `docs: add milestone roadmap and backlog (Refs CNV-001)`
- `test: add legacy characterization tests (Refs CNV-004)`
- `chore: configure CI workflows (Refs CNV-006)`
- `ci: add ruff and mypy checks (Refs CNV-006)`
- `security: add prompt injection guard (Refs CNV-025)`

---

## 4. Pull Request Requirements

Every Pull Request must use [.github/PULL_REQUEST_TEMPLATE.md](PULL_REQUEST_TEMPLATE.md) and include:

1. **Summary** of what changed and why.
2. **Linked Issue** (`Refs #N` or `Closes #N` — use `Closes #N` *only* when all acceptance criteria and Definition of Done items are genuinely satisfied).
3. **Tests Performed** with exact commands and observed outputs (never fabricate or extrapolate results).
4. **Security Impact** (authN/authZ, tenant isolation, input validation, data handling, AI safety, dependencies).
5. **Known Limitations** clearly documented.

### Merge Rules

- **No direct pushes to `main`**.
- **No automatic or self-merged PRs** without review where required.
- **Squash merge** feature branches into `dev` to keep commit history clean and traceable.
- **Never merge with failing required checks**.
- **Never commit secrets, `.env` files, API keys, personal credentials, or real customer voice/text data**.

---

## 5. Testing & Code Quality Expectations

- Preserve existing sales-call AI functionality during migration.
- Write deterministic unit tests with local models (Whisper, Ollama) mocked in CI.
- Cross-tenant isolation tests and security checks are mandatory gates once database/auth modules are introduced.
- Do not claim planned features are implemented in UI or docs; mark incomplete UI controls as *"Not yet available"*.
