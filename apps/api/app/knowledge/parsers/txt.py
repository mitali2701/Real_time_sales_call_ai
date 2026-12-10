"""UTF-8 plain-text parser with sanitization and injection detection."""

from __future__ import annotations

from app.knowledge.chunker import DocumentSectionBlock
from app.knowledge.parsers import DocumentParseError, ParsedDocument
from app.knowledge.sanitizer import sanitize_extracted_text


class TxtDocumentParser:
    """Safe TXT parser supporting Markdown headings and tables."""

    extension = "txt"

    def parse(self, *, raw_bytes: bytes, max_pages: int) -> ParsedDocument:
        del max_pages
        try:
            decoded = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentParseError("TXT file is not valid UTF-8 text.") from exc

        sanitized = sanitize_extracted_text(decoded)
        if not sanitized.cleaned_text.strip():
            raise DocumentParseError("Document contains no extractable text after sanitization.")

        return ParsedDocument(
            blocks=[DocumentSectionBlock(text=sanitized.cleaned_text, page_number=1)],
            page_count=1,
            warning_flags=sanitized.warning_flags,
        )
