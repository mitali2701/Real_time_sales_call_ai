"""Unit tests for scripts/check_markdown_links.py."""

from __future__ import annotations

from pathlib import Path

from check_markdown_links import check_markdown_links, main


def test_valid_links_images_unicode_and_code_blocks_pass(tmp_path: Path) -> None:
    """Valid links, images, Unicode names, anchors, and ignored code snippets pass."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "diagram.png").write_bytes(b"PNG")
    (tmp_path / "café.md").write_text("# Café Heading\n\nBody.\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "# Home\n\n"
        "[Self](#home)\n"
        "[Unicode](caf%C3%A9.md#café-heading)\n"
        "![Img](assets/diagram.png)\n"
        "`[inline-ignored](missing.md)`\n"
        "```markdown\n[fence-ignored](missing.md)\n```\n"
        "~~~\n![tilde-fence-ignored](missing.png)\n~~~\n",
        encoding="utf-8",
    )

    checked, broken = check_markdown_links(tmp_path)
    assert checked == 3
    assert broken == []
    assert main(["--root", str(tmp_path)]) == 0


def test_broken_links_images_anchors_and_root_escape_fail(tmp_path: Path) -> None:
    """Missing targets, missing images, missing heading anchors, and root escapes fail."""
    (tmp_path / "target.md").write_text("# Real Section\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "[Missing](does_not_exist.md)\n"
        "![MissingImg](missing.png)\n"
        "[BadAnchor](target.md#wrong-section)\n"
        "[BadSameFile](#nope)\n"
        "[Escape](../outside.md)\n",
        encoding="utf-8",
    )

    checked, broken = check_markdown_links(tmp_path)
    assert checked == 5
    assert len(broken) == 5
    assert main(["--root", str(tmp_path)]) == 1
