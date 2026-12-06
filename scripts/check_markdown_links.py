#!/usr/bin/env python3
"""Validate relative Markdown file links, images, and heading anchors."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "__pycache__",
}
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^\s*(```+|~~~+)")


def iter_markdown_files(root: Path) -> list[Path]:
    """Return all Markdown files under root outside build/cache/venv directories."""
    files: list[Path] = []
    for path in root.rglob("*.md"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        files.append(path)
    return sorted(files)


def extract_heading_slugs(md_text: str) -> set[str]:
    """Compute GitHub-compatible heading anchor slugs for a Markdown file."""
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    fence_char: str | None = None
    for line in md_text.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if fence_char is None:
                fence_char = marker
            elif fence_char == marker:
                fence_char = None
            continue
        if fence_char is not None:
            continue
        heading_match = HEADING_RE.match(line)
        if not heading_match:
            continue
        heading = re.sub(r"[`*_~]", "", heading_match.group(1)).strip().lower()
        slug = re.sub(r"[^\w\s-]", "", heading)
        slug = re.sub(r"\s+", "-", slug)
        if slug in counts:
            counts[slug] += 1
            slugs.add(f"{slug}-{counts[slug]}")
        else:
            counts[slug] = 0
            slugs.add(slug)
    return slugs


def _parse_link_destination(raw_dest: str) -> str:
    dest = raw_dest.strip()
    if dest.startswith("<"):
        end_idx = dest.find(">")
        if end_idx != -1:
            return dest[1:end_idx].strip()
    return dest.split()[0] if dest else ""


def check_markdown_links(root: Path) -> tuple[int, list[str]]:
    """Return (checked_count, broken_errors) across Markdown files under root."""
    broken: list[str] = []
    checked_links = 0
    md_files = iter_markdown_files(root)
    slug_cache: dict[Path, set[str]] = {}
    resolved_root = root.resolve()

    def _get_slugs(path: Path) -> set[str]:
        if path not in slug_cache:
            slug_cache[path] = extract_heading_slugs(
                path.read_text(encoding="utf-8", errors="ignore")
            )
        return slug_cache[path]

    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8", errors="ignore")
        fence_char: str | None = None
        for line_no, line in enumerate(text.splitlines(), start=1):
            fence_match = FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)[0]
                if fence_char is None:
                    fence_char = marker
                elif fence_char == marker:
                    fence_char = None
                continue
            if fence_char is not None:
                continue

            cleaned_line = INLINE_CODE_RE.sub("", line)
            for match in LINK_RE.finditer(cleaned_line):
                target = _parse_link_destination(match.group(1))
                if not target or target.startswith(
                    ("http://", "https://", "mailto:", "file://", "tel:")
                ):
                    continue

                checked_links += 1
                if target.startswith("#"):
                    fragment = unquote(target[1:])
                    if fragment and fragment not in _get_slugs(md_path.resolve()):
                        broken.append(
                            f"{md_path.relative_to(root)}:{line_no} -> broken anchor '{target}'"
                        )
                    continue

                if "#" in target:
                    raw_rel, raw_frag = target.split("#", 1)
                    fragment = unquote(raw_frag)
                else:
                    raw_rel, fragment = target, ""

                rel_path = unquote(raw_rel)
                if not rel_path:
                    continue

                resolved = (md_path.parent / rel_path).resolve()
                if resolved_root not in resolved.parents and resolved != resolved_root:
                    broken.append(
                        f"{md_path.relative_to(root)}:{line_no} -> link escapes repo root '{target}'"
                    )
                    continue
                if not resolved.exists():
                    broken.append(
                        f"{md_path.relative_to(root)}:{line_no} -> broken link '{target}'"
                    )
                    continue
                if fragment and resolved.is_file() and resolved.suffix.lower() == ".md":
                    if fragment not in _get_slugs(resolved):
                        broken.append(
                            f"{md_path.relative_to(root)}:{line_no} -> broken anchor '{target}'"
                        )

    return checked_links, broken


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for relative Markdown link and anchor checking."""
    parser = argparse.ArgumentParser(description="Validate relative Markdown links and anchors.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)

    root = args.root.resolve()
    md_count = len(iter_markdown_files(root))
    checked_links, broken = check_markdown_links(root)
    print(f"Checked {checked_links} relative links/images across {md_count} Markdown files.")
    if broken:
        for item in broken:
            print(f"ERROR: {item}", file=sys.stderr)
        return 1
    print("OK: zero broken relative Markdown links or anchors found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
