"""Verification tests for CNV-044 staging workflow, rollback runbook, and smoke retries."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SHA_PIN_RE = re.compile(r"^[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+@[0-9a-f]{40}$")
USES_LINE_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)")


def test_deploy_staging_workflow_meets_security_and_ac21_requirements() -> None:
    """Validate deploy-staging.yml triggers, SHA pinning, migrations, and smoke checks."""
    wf_path = REPO_ROOT / ".github" / "workflows" / "deploy-staging.yml"
    raw = wf_path.read_text(encoding="utf-8")

    assert "name: deploy-staging" in raw
    assert "push:" in raw
    assert "- dev" in raw
    assert "workflow_dispatch:" in raw
    assert "permissions: {}" in raw
    assert "environment: staging" in raw
    assert "contents: read" in raw

    uses_refs: list[str] = []
    for line in raw.splitlines():
        m = USES_LINE_RE.match(line)
        if m:
            uses_refs.append(m.group(1))
            assert SHA_PIN_RE.match(m.group(1)), (
                f"Action not pinned to 40-char commit SHA: {m.group(1)}"
            )
    assert len(uses_refs) >= 2

    assert "alembic upgrade head" in raw
    assert "infra/scripts/smoke_check.py" in raw
    assert "docs/runbooks/rollback.md" in raw
    assert 'node-version: "22"' in raw
    assert "steps.preflight.outputs.has_cloudflare == 'true'" in raw
    assert "npx --yes wrangler@" in raw
    assert "'convora-ai-web'" in raw

    ai_eval_raw = (REPO_ROOT / ".github" / "workflows" / "ai-eval.yml").read_text(encoding="utf-8")
    assert "--require-hashes" not in ai_eval_raw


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


def test_zap_baseline_workflow_binds_staging_environment_and_sha_pins() -> None:
    """Ensure zap-baseline.yml reads staging env STAGING_URL via step preflight and SHA pins."""
    wf_path = REPO_ROOT / ".github" / "workflows" / "zap-baseline.yml"
    raw = wf_path.read_text(encoding="utf-8")

    assert "environment: staging" in raw
    assert "permissions: {}" in raw
    assert "id: preflight" in raw
    assert "steps.preflight.outputs.enabled == 'true'" in raw
    assert "if: github.event_name == 'workflow_dispatch' || vars.STAGING_URL != ''" not in raw
    assert '--user "$(id -u):$(id -g)"' not in raw
    assert "chmod 777 zap-reports" in raw

    uses_refs: list[str] = []
    for line in raw.splitlines():
        m = USES_LINE_RE.match(line)
        if m:
            uses_refs.append(m.group(1))
            assert SHA_PIN_RE.match(m.group(1)), (
                f"Action not pinned to 40-char commit SHA: {m.group(1)}"
            )
    assert len(uses_refs) >= 2


def test_deploy_runbook_documents_staging_resend_ai_and_stt_prerequisites() -> None:
    """Ensure deploy.md documents staging env, Resend domain setup, and AI/STT limits honestly."""
    deploy_md = (REPO_ROOT / "docs" / "runbooks" / "deploy.md").read_text(encoding="utf-8")
    for expected in (
        "STAGING_URL",
        "zap-baseline.yml",
        "onboarding@resend.dev",
        "EMAIL_FROM",
        "ALLOW_CLOUD_INFERENCE=false",
        "gemini_primary",
        "ollama_fallback",
        "STT_BACKEND=stub",
        "faster_whisper",
    ):
        assert expected in deploy_md, f"Missing '{expected}' in docs/runbooks/deploy.md"


def test_security_headers_and_codeql_lockstep_pins() -> None:
    """Ensure Pages _headers sets COOP/CORP and all CodeQL sub-actions share one 40-char SHA."""
    headers = (REPO_ROOT / "apps" / "web" / "public" / "_headers").read_text(encoding="utf-8")
    assert "Cross-Origin-Opener-Policy: same-origin" in headers
    assert "Cross-Origin-Resource-Policy: same-origin" in headers

    sec_yml = (REPO_ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    codeql_shas = set(
        re.findall(r"github/codeql-action/(?:init|autobuild|analyze)@([0-9a-f]{40})", sec_yml)
    )
    assert len(codeql_shas) == 1, f"CodeQL sub-actions must share one SHA, got: {codeql_shas}"


def test_deploy_production_workflow_security_invariants() -> None:
    """Validate deploy-production.yml is manual-only, SHA-pinned, and expand-before-deploy."""
    prod_wf = (REPO_ROOT / ".github" / "workflows" / "deploy-production.yml").read_text(
        encoding="utf-8"
    )
    assert "workflow_dispatch:" in prod_wf
    assert "push:" not in prod_wf
    assert "permissions: {}" in prod_wf
    assert "environment: production" in prod_wf
    assert "alembic upgrade head" in prod_wf
    assert "infra/scripts/smoke_check.py" in prod_wf
    assert "--branch=main" in prod_wf
    prod_uses: list[str] = []
    for line in prod_wf.splitlines():
        m = re.search(r"^\s*-?\s*uses:\s*([^\s#]+)", line)
        if m:
            assert SHA_PIN_RE.match(m.group(1)), (
                f"Production workflow action not SHA-pinned: {m.group(1)}"
            )
            prod_uses.append(m.group(1))
    stg_wf = (REPO_ROOT / ".github" / "workflows" / "deploy-staging.yml").read_text(
        encoding="utf-8"
    )
    stg_uses = {
        m.group(1)
        for line in stg_wf.splitlines()
        if (m := re.search(r"^\s*-?\s*uses:\s*([^\s#]+)", line))
    }
    assert set(prod_uses).issubset(stg_uses), (
        f"Production uses refs must match verified staging pins: {set(prod_uses) - stg_uses}"
    )
