#!/usr/bin/env python3
"""Validate relative Markdown file links across CONVORA AI documentation."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "node_modules", ".pytest_cache", "__pycache__"}
LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")


def iter_markdown_files() -> list[Path]:
    """Return all tracked/documentation Markdown files outside build/venv folders."""
    files: list[Path] = []
    for path in ROOT.rglob("*.md"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        files.append(path)
    return sorted(files)


def main() -> int:
    """Verify every relative file link inside Markdown documents exists."""
    broken: list[str] = []
    checked_links = 0
    md_files = iter_markdown_files()

    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8", errors="ignore")
        in_code_fence = False
        for line_no, line in enumerate(text.splitlines(), start=1):
            if line.strip().startswith("```"):
                in_code_fence = not in_code_fence
                continue
            if in_code_fence:
                continue
            for match in LINK_RE.finditer(line):
                target = match.group(1).strip().split()[0]
                if not target or target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                    continue
                rel_path = unquote(target.split("#", 1)[0])
                if not rel_path:
                    continue
                checked_links += 1
                resolved = (md_path.parent / rel_path).resolve()
                if not resolved.exists():
                    broken.append(
                        f"{md_path.relative_to(ROOT)}:{line_no} -> broken link '{target}'"
                    )

    print(f"Checked {checked_links} relative links across {len(md_files)} Markdown files.")
    if broken:
        for item in broken:
            print(f"ERROR: {item}", file=sys.stderr)
        return 1
    print("OK: zero broken relative Markdown links found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
