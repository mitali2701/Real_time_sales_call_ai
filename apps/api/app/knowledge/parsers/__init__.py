"""Extensible document parser interface and format registry (PDF/TXT in CNV-019)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.knowledge.chunker import DocumentSectionBlock


class DocumentParseError(Exception):
    """Raised cleanly with a user-safe reason when parsing fails or exceeds limits."""


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """Extracted clean text blocks plus page count and security warning flags."""

    blocks: list[DocumentSectionBlock]
    page_count: int | None
    warning_flags: tuple[str, ...]


class DocumentParser(Protocol):
    """Parser protocol implemented per format (TXT, PDF; extended in CNV-022)."""

    extension: str

    def parse(
        self,
        *,
        raw_bytes: bytes,
        max_pages: int,
    ) -> ParsedDocument:
        """Extract normalized text blocks with safe error handling."""
