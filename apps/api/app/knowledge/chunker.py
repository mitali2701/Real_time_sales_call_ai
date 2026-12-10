"""Heading-aware knowledge chunker keeping tables whole within 300-500 tokens & overlap."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

_HEADING_MD_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
_HEADING_CAPS_RE = re.compile(r"^[A-Z0-9][A-Z0-9\s,&:/\-]{3,80}$")
_TABLE_LINE_RE = re.compile(r"^\s*\|.+\|\s*$")


@dataclass(frozen=True, slots=True)
class DocumentSectionBlock:
    """Logical parsed section or page unit prior to chunking."""

    text: str
    section: str | None = None
    page_number: int | None = None


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """Normalized knowledge chunk ready for database persistence."""

    org_id: uuid.UUID
    document_id: uuid.UUID
    version: int
    chunk_index: int
    kind: str
    section: str | None
    page_number: int | None
    language: str
    branch_id: uuid.UUID | None
    valid_from: datetime | None
    valid_until: datetime | None
    content: str
    token_count: int
    chunk_metadata: dict[str, Any]


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token estimate calibrated to ~1.3 tokens/word or len/4."""
    words = text.split()
    if not words:
        return 0
    return max(len(words), len(text) // 4)


def _split_segments_preserving_tables(raw_text: str) -> list[tuple[str, bool, str | None]]:
    """Return list of `(segment_text, is_table, detected_heading)`."""
    lines = raw_text.splitlines()
    segments: list[tuple[str, bool, str | None]] = []
    cur_heading: str | None = None
    para_buf: list[str] = []
    table_buf: list[str] = []

    def _flush_para() -> None:
        if para_buf:
            joined = "\n".join(para_buf).strip()
            if joined:
                segments.append((joined, False, cur_heading))
            para_buf.clear()

    def _flush_table() -> None:
        if table_buf:
            joined = "\n".join(table_buf).strip()
            if joined:
                segments.append((joined, True, cur_heading))
            table_buf.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped:
            _flush_table()
            _flush_para()
            continue

        md_match = _HEADING_MD_RE.match(line)
        if md_match:
            _flush_table()
            _flush_para()
            cur_heading = md_match.group(2).strip()[:190]
            continue

        if _TABLE_LINE_RE.match(line):
            _flush_para()
            table_buf.append(line)
            continue

        if _HEADING_CAPS_RE.match(stripped) and len(stripped.split()) <= 8:
            _flush_table()
            _flush_para()
            cur_heading = stripped[:190]
            continue

        _flush_table()
        para_buf.append(line)

    _flush_table()
    _flush_para()
    return segments


def chunk_document_blocks(
    *,
    blocks: list[DocumentSectionBlock],
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    version: int,
    kind: str,
    language: str = "en",
    branch_id: uuid.UUID | None = None,
    valid_from: datetime | None = None,
    valid_until: datetime | None = None,
    target_min_tokens: int = 300,
    target_max_tokens: int = 480,
    overlap_ratio: float = 0.12,
) -> list[ChunkDraft]:
    """Produce heading-aware chunks (~300-500 tokens, ~12% overlap) preserving tables whole."""
    del target_min_tokens
    chunks: list[ChunkDraft] = []
    cur_words: list[str] = []
    cur_section: str | None = None
    cur_page: int | None = None
    overlap_words_cap = max(12, min(80, int(target_max_tokens * overlap_ratio)))

    def _emit(chunk_text: str, section: str | None, page: int | None) -> None:
        cleaned = chunk_text.strip()
        if not cleaned:
            return
        idx = len(chunks)
        chunks.append(
            ChunkDraft(
                org_id=org_id,
                document_id=document_id,
                version=version,
                chunk_index=idx,
                kind=kind,
                section=section,
                page_number=page,
                language=language,
                branch_id=branch_id,
                valid_from=valid_from,
                valid_until=valid_until,
                content=cleaned,
                token_count=estimate_tokens(cleaned),
                chunk_metadata={
                    "org_id": str(org_id),
                    "document_id": str(document_id),
                    "version": version,
                    "kind": kind,
                    "section": section,
                    "page_number": page,
                    "language": language,
                    "branch_id": str(branch_id) if branch_id else None,
                    "untrusted_data": True,
                },
            )
        )

    def _flush_words(keep_overlap: bool) -> None:
        nonlocal cur_words
        if not cur_words:
            return
        text_body = " ".join(cur_words)
        header_prefix = f"[{cur_section}]\n" if cur_section else ""
        _emit(f"{header_prefix}{text_body}", cur_section, cur_page)
        if keep_overlap:
            tail_len = min(len(cur_words), overlap_words_cap)
            cur_words = cur_words[-tail_len:] if tail_len > 0 else []
        else:
            cur_words = []

    for block in blocks:
        segments = _split_segments_preserving_tables(block.text)
        for seg_text, is_table, seg_heading in segments:
            effective_heading = seg_heading or block.section
            if cur_words:
                if effective_heading != cur_section:
                    _flush_words(keep_overlap=False)
                    cur_section = effective_heading
                    cur_page = block.page_number
            else:
                cur_section = effective_heading
                cur_page = block.page_number

            seg_tokens = estimate_tokens(seg_text)
            if is_table and seg_tokens <= target_max_tokens + 60:
                if cur_words:
                    _flush_words(keep_overlap=False)
                table_prefix = f"[{effective_heading}]\n" if effective_heading else ""
                _emit(f"{table_prefix}{seg_text}", effective_heading, block.page_number)
                cur_section = None
                cur_page = None
                continue

            words = seg_text.split()
            for word in words:
                cur_words.append(word)
                if cur_page is None:
                    cur_page = block.page_number
                approx_tokens = max(
                    len(cur_words),
                    (sum(len(w) for w in cur_words) + max(0, len(cur_words) - 1)) // 4,
                )
                if approx_tokens >= target_max_tokens:
                    _flush_words(keep_overlap=True)
                    cur_page = block.page_number

    _flush_words(keep_overlap=False)
    return chunks
