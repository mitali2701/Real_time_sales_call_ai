"""Safe UTF-8 CSV knowledge parser with formula neutralization and table chunks."""

from __future__ import annotations

import csv
import io
import re

from app.knowledge.chunker import DocumentSectionBlock
from app.knowledge.parsers import DocumentParseError, ParsedDocument
from app.knowledge.sanitizer import sanitize_extracted_text

_MAX_CSV_ROWS = 5000
_MAX_CSV_COLS = 100
_MAX_CELL_CHARS = 4000
_ROWS_PER_BLOCK = 15
_NUMERIC_SIGNED_RE = re.compile(r"^-[0-9]+(?:\.[0-9]+)?$")


def _neutralize_cell(raw_cell: str) -> tuple[str, bool]:
    cleaned = raw_cell.replace("|", "/").replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > _MAX_CELL_CHARS:
        cleaned = cleaned[:_MAX_CELL_CHARS]
    if not cleaned:
        return "", False
    if cleaned[0] in {"=", "+", "@", "\t"} or (
        cleaned[0] == "-" and not _NUMERIC_SIGNED_RE.match(cleaned)
    ):
        return f"'{cleaned}", True
    return cleaned, False


class CsvDocumentParser:
    """Safe UTF-8 `.csv` parser repeating headers cleanly and neutralizing formulas."""

    extension = "csv"

    def parse(self, *, raw_bytes: bytes, max_pages: int) -> ParsedDocument:
        del max_pages
        try:
            decoded = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentParseError("CSV file must be valid UTF-8 encoded text.") from exc

        reader = csv.reader(io.StringIO(decoded))
        try:
            raw_rows = list(reader)
        except csv.Error as exc:
            raise DocumentParseError("Malformed CSV structure.") from exc

        if not raw_rows:
            raise DocumentParseError("CSV file contains zero rows.")
        if len(raw_rows) > _MAX_CSV_ROWS:
            raise DocumentParseError(f"CSV exceeds maximum allowed row limit ({_MAX_CSV_ROWS}).")

        flags: list[str] = []
        formula_found = False

        headers_raw = raw_rows[0]
        if not headers_raw or len(headers_raw) > _MAX_CSV_COLS:
            raise DocumentParseError("CSV column count is empty or exceeds limit.")
        headers: list[str] = []
        for cell in headers_raw:
            safe_val, was_formula = _neutralize_cell(cell)
            formula_found = formula_found or was_formula
            headers.append(safe_val or "column")

        data_rows: list[list[str]] = []
        for raw_row in raw_rows[1:]:
            if len(raw_row) > _MAX_CSV_COLS:
                raise DocumentParseError("CSV row exceeds maximum allowed columns.")
            if not any(c.strip() for c in raw_row):
                continue
            normalized_row: list[str] = []
            for idx in range(len(headers)):
                val = raw_row[idx] if idx < len(raw_row) else ""
                safe_val, was_formula = _neutralize_cell(val)
                formula_found = formula_found or was_formula
                normalized_row.append(safe_val or "-")
            data_rows.append(normalized_row)

        if not data_rows:
            raise DocumentParseError("CSV contains headers only and zero data rows.")

        if formula_found:
            flags.append("csv_formulas_neutralized")

        blocks: list[DocumentSectionBlock] = []
        header_line = "| " + " | ".join(headers) + " |"
        sep_line = "| " + " | ".join("---" for _ in headers) + " |"

        for start in range(0, len(data_rows), _ROWS_PER_BLOCK):
            batch = data_rows[start : start + _ROWS_PER_BLOCK]
            table_md = "\n".join(
                [header_line, sep_line, *("| " + " | ".join(r) + " |" for r in batch)]
            )
            san = sanitize_extracted_text(table_md)
            for wf in san.warning_flags:
                if wf not in flags:
                    flags.append(wf)
            if san.cleaned_text.strip():
                blocks.append(
                    DocumentSectionBlock(
                        text=san.cleaned_text,
                        section=f"Rows {start + 1}-{start + len(batch)}",
                    )
                )

        if not blocks:
            raise DocumentParseError("CSV produced no searchable text after sanitization.")

        return ParsedDocument(blocks=blocks, page_count=None, warning_flags=tuple(flags))
