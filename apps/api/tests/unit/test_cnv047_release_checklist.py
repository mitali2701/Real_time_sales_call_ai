"""Release notes & Section 20 checklist integrity tests for CNV-047."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_changelog_and_release_checklist_accurately_disclose_scope_and_gaps() -> None:
    """Verify CHANGELOG.md and docs/RELEASE_CHECKLIST.md disclose Class D/E and unverified gates."""
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    checklist = (REPO_ROOT / "docs" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")

    assert "[0.1.0]" in changelog
    assert "Class C / D" in changelog
    assert "Class E" in changelog
    assert "NOT VERIFIED" in changelog
    assert "docs/evidence/CNV-030-der-evaluation.md" in changelog

    assert "`[x]`" in checklist
    assert "`[ ]`" in checklist
    assert "STAGING_URL" in checklist
    assert "v0.1.0" in checklist
