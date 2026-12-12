"""Documentation walkthrough & accuracy tests for CNV-046 (AC-23)."""

from __future__ import annotations

import re
from pathlib import Path

from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[4]
API_PATH_RE = re.compile(r"`(/api/v1/[a-zA-Z0-9_{}/-]+)`")


def test_documented_api_paths_match_live_openapi_schema() -> None:
    """Ensure every endpoint listed in docs/api/README.md exists in app.openapi()['paths']."""
    api_doc = (REPO_ROOT / "docs" / "api" / "README.md").read_text(encoding="utf-8")
    documented_paths = set(API_PATH_RE.findall(api_doc))
    openapi_paths = set(app.openapi()["paths"].keys())

    missing_from_openapi = sorted(documented_paths - openapi_paths)
    assert not missing_from_openapi, (
        f"docs/api/README.md documents routes absent from FastAPI OpenAPI: {missing_from_openapi}"
    )

    missing_from_docs = sorted(
        p for p in openapi_paths if p.startswith("/api/v1/") and p not in documented_paths
    )
    assert not missing_from_docs, (
        f"Implemented FastAPI routes missing from docs/api/README.md: {missing_from_docs}"
    )


def test_readme_quickstart_references_and_class_table_exist() -> None:
    """Ensure README runbook commands reference real files and disclose Class A-E honestly."""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for rel_path in (
        "infra/docker-compose.yml",
        "apps/api/requirements.lock",
        "apps/web/package.json",
        "docs/DEVELOPMENT_SETUP.md",
        "docs/api/README.md",
        "docs/security/asvs.md",
        "docs/runbooks/rollback.md",
    ):
        assert (REPO_ROOT / rel_path).exists(), f"Missing referenced path: {rel_path}"
        assert rel_path in readme or Path(rel_path).name in readme

    for label in ("Class A", "Class B", "Class C / D", "Class E"):
        assert label in readme
    assert "Not yet available" in readme
    assert "Not implemented / not claimed" in readme
