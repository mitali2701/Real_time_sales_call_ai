"""Safe PDF parser rejecting encrypted/oversized files and stripping hidden text."""

from __future__ import annotations

import io
import re
from typing import Any

from pypdf import PdfReader
from pypdf.errors import LimitReachedError, PdfReadError, PdfStreamError

from app.knowledge.chunker import DocumentSectionBlock
from app.knowledge.parsers import DocumentParseError, ParsedDocument
from app.knowledge.sanitizer import sanitize_extracted_text

_MAX_PDF_EXTRACTED_BYTES = 20 * 1024 * 1024
_MAX_PDF_CONTENT_STREAM_BYTES = 10 * 1024 * 1024

# Detect invisible/white text runs inside uncompressed content streams if present.
_INVISIBLE_TR_RE = re.compile(rb"\b3\s+Tr\b.*?\b(?:0|1|2)\s+Tr\b", re.DOTALL)
_WHITE_FILL_RE = re.compile(
    rb"(?:1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?\s+rg\b|1(?:\.0+)?\s+g\b)"
)


def _strip_hidden_pdf_operators(page: Any) -> tuple[str, bool]:
    """Extract visible text while detecting/stripping invisible rendering mode 3 / white text."""
    hidden_detected = False
    visible_segments: list[str] = []

    raw_contents = ""
    try:
        content_obj = page.get_contents()
        if content_obj is not None:
            raw_bytes = content_obj.get_data()
            if isinstance(raw_bytes, bytes) and len(raw_bytes) > _MAX_PDF_CONTENT_STREAM_BYTES:
                raise DocumentParseError("PDF page content stream exceeds safe uncompressed limit.")
            if isinstance(raw_bytes, bytes) and (
                _INVISIBLE_TR_RE.search(raw_bytes) or _WHITE_FILL_RE.search(raw_bytes)
            ):
                # Track content-stream white/invisible rendering modes carefully.
                raw_contents = raw_bytes.decode("latin-1", errors="ignore")
    except DocumentParseError:
        raise
    except LimitReachedError as exc:
        raise DocumentParseError(
            "PDF decompression exceeded safe memory limit (potential decompression bomb)."
        ) from exc
    except (PdfReadError, PdfStreamError) as exc:
        raise DocumentParseError("Malformed or unreadable PDF page stream.") from exc
    except Exception:
        raw_contents = ""

    # Use pypdf visitor_text to skip fragments rendered at negligible font size (<= 1.0 pt).
    def _visitor(
        text: str,
        cm: Any,
        tm: Any,
        font_dict: Any,
        font_size: Any,
    ) -> None:
        nonlocal hidden_detected
        del cm, font_dict
        if not text:
            return
        scale_y = 1.0
        if isinstance(tm, list | tuple) and len(tm) >= 4:
            try:
                scale_y = abs(float(tm[3]))
            except (TypeError, ValueError):
                scale_y = 1.0
        if font_size is not None:
            eff_size = float(font_size) * (scale_y if scale_y > 0 else 1.0)
            if 0.0 <= eff_size <= 1.0:
                hidden_detected = True
                return
        visible_segments.append(text)

    try:
        extracted = page.extract_text(visitor_text=_visitor) or ""
    except LimitReachedError as exc:
        raise DocumentParseError(
            "PDF text extraction exceeded safe memory limit (potential decompression bomb)."
        ) from exc
    except (PdfReadError, PdfStreamError) as exc:
        raise DocumentParseError("Malformed or unreadable PDF page content.") from exc
    if hidden_detected or visible_segments:
        candidate = "".join(visible_segments)
    else:
        candidate = extracted

    # If stream had explicit `3 Tr` (invisible render mode), strip inline invisible spans.
    if raw_contents and "3 Tr" in raw_contents:
        hidden_detected = True
        for pattern in (
            r"3\s+Tr[\s\S]{0,400}?\(([^)]{1,300})\)\s*Tj",
            r"3\s+Tr[\s\S]{0,400}?\[\s*\(([^)]{1,300})\)",
        ):
            for lit in re.findall(pattern, raw_contents):
                if lit in candidate:
                    candidate = candidate.replace(lit, "")

    if raw_contents and (
        re.search(r"1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?\s+rg", raw_contents)
        or re.search(r"1(?:\.0+)?\s+g\b", raw_contents)
    ):
        for pattern in (
            r"(?:1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?\s+rg|1(?:\.0+)?\s+g)"
            r"[\s\S]{0,200}?\(([^)]{1,300})\)\s*Tj",
            r"(?:1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?\s+rg|1(?:\.0+)?\s+g)"
            r"[\s\S]{0,200}?\[\s*\(([^)]{1,300})\)",
        ):
            for lit in re.findall(pattern, raw_contents):
                hidden_detected = True
                if lit in candidate:
                    candidate = candidate.replace(lit, "")

    return candidate, hidden_detected


class PdfDocumentParser:
    """Safe PDF parser rejecting encrypted/oversized files & stripping scripts/hidden text."""

    extension = "pdf"

    def parse(self, *, raw_bytes: bytes, max_pages: int) -> ParsedDocument:
        try:
            reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
        except (PdfReadError, Exception) as exc:
            raise DocumentParseError("Malformed or unreadable PDF document.") from exc

        if reader.is_encrypted:
            raise DocumentParseError("Encrypted or password-protected PDFs are not permitted.")

        page_count = len(reader.pages)
        if page_count == 0:
            raise DocumentParseError("PDF contains zero pages.")
        if page_count > max_pages:
            raise DocumentParseError(
                f"PDF page count ({page_count}) exceeds limit ({max_pages})."
            )

        flags: list[str] = []
        # Check root/page dictionaries for embedded JavaScript actions and ignore/flag them.
        root = reader.trailer.get("/Root", {})
        if hasattr(root, "get_object"):
            root_obj = root.get_object()
            if "/OpenAction" in root_obj or "/Names" in root_obj:
                raw_root_str = str(root_obj)
                if "/JavaScript" in raw_root_str or "/JS" in raw_root_str:
                    flags.append("embedded_script_ignored")

        blocks: list[DocumentSectionBlock] = []
        total_extracted_bytes = 0
        for idx, page in enumerate(reader.pages, start=1):
            page_text, hidden_found = _strip_hidden_pdf_operators(page)
            total_extracted_bytes += len(page_text.encode("utf-8", errors="ignore"))
            if total_extracted_bytes > _MAX_PDF_EXTRACTED_BYTES:
                raise DocumentParseError(
                    "PDF extracted text exceeds safe size limit (potential decompression bomb)."
                )
            if hidden_found and "hidden_text_stripped" not in flags:
                flags.append("hidden_text_stripped")
            sanitized = sanitize_extracted_text(page_text)
            for wf in sanitized.warning_flags:
                if wf not in flags:
                    flags.append(wf)
            if sanitized.cleaned_text.strip():
                blocks.append(DocumentSectionBlock(text=sanitized.cleaned_text, page_number=idx))

        if not blocks:
            raise DocumentParseError("PDF contains no extractable text after sanitization.")

        return ParsedDocument(
            blocks=blocks,
            page_count=page_count,
            warning_flags=tuple(flags),
        )
