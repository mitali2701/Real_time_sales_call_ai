"""Verification tests for CNV-044 staging workflow, rollback runbook, and smoke retries."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

REPO_ROOT = Path(__file__).resolve().parents[4]
SHA_PIN_RE = re.compile(r"^[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+@[0-9a-f]{40}$")


def test_deploy_staging_workflow_meets_security_and_ac21_requirements() -> None:
    """Validate deploy-staging.yml triggers, SHA pinning, migrations, and smoke checks."""
    wf_path = REPO_ROOT / ".github" / "workflows" / "deploy-staging.yml"
    raw = wf_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)

    assert parsed["name"] == "deploy-staging"
    on_block = parsed.get("on") or parsed.get(True)
    assert "push" in on_block
    assert on_block["push"]["branches"] == ["dev"]
    assert "workflow_dispatch" in on_block
    assert parsed["permissions"] == {}

    job = parsed["jobs"]["deploy-staging"]
    assert job["environment"] == "staging"
    assert job["permissions"] == {"contents": "read"}

    for step in job["steps"]:
        uses = step.get("uses")
        if uses:
            assert SHA_PIN_RE.match(uses), f"Action not pinned to 40-char commit SHA: {uses}"

    assert "alembic upgrade head" in raw
    assert "infra/scripts/smoke_check.py" in raw
    assert "docs/runbooks/rollback.md" in raw


def test_rollback_runbook_documents_safe_recovery_steps() -> None:
    """Ensure rollback notes cover runtime rollback, expand-then-contract DB, and smoke verify."""
    rollback_md = (REPO_ROOT / "docs" / "runbooks" / "rollback.md").read_text(encoding="utf-8")
    assert "alembic upgrade head" in rollback_md
    assert "alembic downgrade" in rollback_md
    assert "smoke_check.py" in rollback_md
    assert "/ready" in rollback_md


def test_smoke_check_retries_cold_start_until_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify --wait-seconds handles initial 503 cold-start responses before /ready becomes 200."""
    script_path = REPO_ROOT / "infra" / "scripts" / "smoke_check.py"
    spec = importlib.util.spec_from_file_location("convora_smoke_check_retry", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["convora_smoke_check_retry"] = module
    spec.loader.exec_module(module)

    attempts = {"ready": 0}

    def _mock_fetch(
        _base: str, path: str, _timeout: float
    ) -> tuple[int, dict[str, str], dict[str, object]]:
        headers = {"x-content-type-options": "nosniff", "x-frame-options": "DENY"}
        if path == "/health":
            return (200, headers, {"status": "ok"})
        attempts["ready"] += 1
        if attempts["ready"] < 2:
            return (503, headers, {"status": "not_ready", "database": "unavailable"})
        return (
            200,
            headers,
            {"status": "ready", "database": "ok", "model_adapter": "ollama_primary"},
        )

    monkeypatch.setattr(module, "_fetch_json", _mock_fetch)
    res = module.verify_base_url(
        "https://staging.convora.invalid",
        wait_seconds=5.0,
        poll_interval_seconds=0.01,
    )
    assert attempts["ready"] == 2
    assert res.ready_status == 200
    assert res.model_adapter == "ollama_primary"
