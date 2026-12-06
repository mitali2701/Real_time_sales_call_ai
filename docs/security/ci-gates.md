# CI Gates & Security Workflows (`CNV-006`)

Documents the automated CI and security workflows introduced under `.github/workflows/` per Blueprint Sections 14.5, 12.9, and 17.2.

## Workflows & Least-Privilege Permissions

| Workflow | Trigger | Jobs / Checks | Top/Job Permissions |
|---|---|---|---|
| [`.github/workflows/legacy.yml`](../../.github/workflows/legacy.yml) | `pull_request` (`legacy/**`) | `py_compile`, `pytest legacy/streamlit_prototype/tests -v -rxX` | `contents: read` |
| [`.github/workflows/ci-api.yml`](../../.github/workflows/ci-api.yml) | `pull_request` (`apps/api/**`) | Postgres 16 + `pgvector`, `ruff check .`, `mypy app`, `alembic upgrade head && alembic check`, `pytest --cov=app --cov-fail-under=80`, `pip-audit -r requirements.lock` | `contents: read` |
| [`.github/workflows/ci-web.yml`](../../.github/workflows/ci-web.yml) | `pull_request` (`apps/web/**`) | `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, `npm audit --audit-level=high` | `contents: read` |
| [`.github/workflows/security.yml`](../../.github/workflows/security.yml) | `pull_request`, `push` (`dev`, `main`), weekly cron | `gitleaks` history/dir scan + runtime planted-secret test, `dependency-review` (`high`), `codeql` (`python`, `javascript-typescript`), `sbom` (CycloneDX) | Top `{}`; per-job `contents: read` (`codeql` adds `security-events: write`, `actions: read` for same-repo PRs) |

## Action Pinning Policy
All third-party GitHub Actions are pinned to verified full 40-character commit SHAs rather than mutable version tags, and `.github/dependabot.yml` schedules weekly update checks targeting `dev`.

## Required Branch Protection Status Checks (Post-Merge Operator Step)
Per project governance rules (`CNV-002`, Blueprint Section 17.2) and repository authorization boundaries, branch protection rules on `dev` and `main` are **not** modified before these workflows merge to `dev` and record green runs on `dev`.

Once `CNV-005` (`PR #110`) and `CNV-006` (`PR #111`) are merged to `dev`:
1. Attach `security` job contexts (`Secret scan (gitleaks + planted-secret test)`, `Dependency review`, `CodeQL`) as required status checks on `dev` and `main` (runs unconditionally on every PR).
2. Note on path-filtered workflows: `legacy.yml` (`legacy/**`), `ci-api.yml` (`apps/api/**`), and `ci-web.yml` (`apps/web/**`) match Blueprint Section 14.5 path filters and only execute when files under those paths change. If configuring them as mandatory GitHub branch-protection required checks on `dev`, convert their triggers to `pull_request` with `dorny/paths-filter` (so every PR still reports a completed check status) before adding their check contexts to branch protection.
