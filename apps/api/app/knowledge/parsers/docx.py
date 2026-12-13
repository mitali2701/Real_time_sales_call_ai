"""Hardened DOCX parser with zip-bomb, XXE/DTD, macro/OLE rejection & external link warnings."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile

from app.knowledge.chunker import DocumentSectionBlock
from app.knowledge.parsers import DocumentParseError, ParsedDocument
from app.knowledge.sanitizer import sanitize_extracted_text

_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MAX_ARCHIVE_ENTRIES = 500
_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 100
_DOCTYPE_ENTITY_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _read_zip_member_bounded(zf: zipfile.ZipFile, name: str, remaining_budget: int) -> bytes:
    """Read compressed member strictly bounded against spoofed central-directory sizes."""
    with zf.open(name, "r") as stream:
        data = stream.read(remaining_budget + 1)
    if len(data) > remaining_budget:
        raise DocumentParseError("DOCX uncompressed content exceeds size limit.")
    return data


def _assert_safe_xml_bytes(xml_bytes: bytes) -> None:
    if _DOCTYPE_ENTITY_RE.search(xml_bytes):
        raise DocumentParseError("XML DTD or entity declarations are not permitted inside DOCX.")
    if xml_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00<\x00!" in xml_bytes:
        try:
            decoded = xml_bytes.decode("utf-16", errors="ignore").encode("utf-8", errors="ignore")
        except Exception:
            decoded = b""
        if _DOCTYPE_ENTITY_RE.search(decoded):
            raise DocumentParseError(
                "XML DTD or entity declarations are not permitted inside DOCX."
            )


def _extract_paragraph_text(elem: ET.Element) -> str:
    parts: list[str] = []
    for node in elem.iter():
        tag = node.tag.split("}")[-1]
        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag == "tab":
            parts.append("\t")
        elif tag in {"br", "cr"}:
            parts.append("\n")
    return "".join(parts).strip()


def _detect_heading_level(p_elem: ET.Element) -> bool:
    ppr = p_elem.find(f"{{{_WORD_NS}}}pPr")
    if ppr is None:
        return False
    pstyle = ppr.find(f"{{{_WORD_NS}}}pStyle")
    if pstyle is None:
        return False
    val = (pstyle.attrib.get(f"{{{_WORD_NS}}}val") or "").lower()
    return val.startswith("heading") or val in {"title", "subtitle"}


def _table_to_markdown(tbl_elem: ET.Element) -> str:
    rows: list[list[str]] = []
    for tr in tbl_elem.findall(f"{{{_WORD_NS}}}tr"):
        row_cells: list[str] = []
        for tc in tr.findall(f"{{{_WORD_NS}}}tc"):
            cell_texts = [
                _extract_paragraph_text(p) for p in tc.findall(f".//{{{_WORD_NS}}}p")
            ]
            joined = " ".join(t for t in cell_texts if t).replace("|", "/")
            row_cells.append(joined or "-")
        if row_cells:
            rows.append(row_cells)
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    normalized = [r + [""] * (col_count - len(r)) for r in rows]
    lines = [
        "| " + " | ".join(normalized[0]) + " |",
        "| " + " | ".join("---" for _ in range(col_count)) + " |",
    ]
    for r in normalized[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


class DocxDocumentParser:
    """Safe OOXML `.docx` parser stripping external links & rejecting macros/XXE/bombs."""

    extension = "docx"

    def parse(self, *, raw_bytes: bytes, max_pages: int) -> ParsedDocument:
        del max_pages
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise DocumentParseError("File is not a valid OOXML DOCX archive.")
        try:
            zf_ctx = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
        except (zipfile.BadZipFile, Exception) as exc:
            raise DocumentParseError("Malformed DOCX archive.") from exc

        flags: list[str] = []
        with zf_ctx as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ARCHIVE_ENTRIES:
                raise DocumentParseError("DOCX contains too many archive entries.")

            total_uncompressed = 0
            has_document_xml = False
            seen_entries: set[str] = set()
            for info in infos:
                name = info.filename
                name_lower = name.lower()
                if name_lower in seen_entries:
                    raise DocumentParseError("Duplicate archive entries are not permitted in DOCX.")
                seen_entries.add(name_lower)
                if ".." in name or "\\" in name or name.startswith("/"):
                    raise DocumentParseError("Unsafe archive path inside DOCX.")
                if (
                    "vbaproject" in name_lower
                    or "vbadata" in name_lower
                    or name_lower.startswith(("embeddings/", "activex/"))
                    or "/embeddings/" in name_lower
                    or "/activex/" in name_lower
                    or name_lower.endswith((".bin", ".docm", ".ole"))
                ):
                    raise DocumentParseError(
                        "Macro-enabled or embedded OLE objects are not permitted in DOCX."
                    )
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > _MAX_UNCOMPRESSED_BYTES:
                    raise DocumentParseError("DOCX uncompressed content exceeds size limit.")
                if name == "word/document.xml":
                    has_document_xml = True

            ratio = total_uncompressed / max(1, len(raw_bytes))
            if ratio > _MAX_COMPRESSION_RATIO:
                raise DocumentParseError("DOCX compression ratio exceeds safety threshold.")
            if not has_document_xml:
                raise DocumentParseError("DOCX archive is missing word/document.xml.")

            budget = _MAX_UNCOMPRESSED_BYTES
            # Inspect relationships purely to detect/flag external links or reject OLE objects.
            for info in infos:
                if info.filename.startswith("word/_rels/") and info.filename.endswith(".rels"):
                    rels_bytes = _read_zip_member_bounded(zf, info.filename, budget)
                    budget -= len(rels_bytes)
                    _assert_safe_xml_bytes(rels_bytes)
                    try:
                        rels_root = ET.fromstring(rels_bytes)  # noqa: S314
                    except ET.ParseError as exc:
                        raise DocumentParseError("Malformed DOCX relationship XML.") from exc
                    for rel in rels_root:
                        rel_type = (rel.attrib.get("Type") or "").lower()
                        if "oleobject" in rel_type or "vbaproject" in rel_type:
                            raise DocumentParseError(
                                "Embedded OLE objects or VBA relationships are not permitted."
                            )
                        if (rel.attrib.get("TargetMode") or "").lower() == "external":
                            if "external_links_ignored" not in flags:
                                flags.append("external_links_ignored")

            doc_bytes = _read_zip_member_bounded(zf, "word/document.xml", budget)

        _assert_safe_xml_bytes(doc_bytes)
        try:
            root = ET.fromstring(doc_bytes)  # noqa: S314
        except ET.ParseError as exc:
            raise DocumentParseError("Malformed DOCX document XML.") from exc

        body = root.find(f"{{{_WORD_NS}}}body")
        if body is None:
            raise DocumentParseError("DOCX document contains no body.")

        cur_section: str | None = None
        section_lines: list[str] = []
        blocks: list[DocumentSectionBlock] = []

        def _flush_block() -> None:
            if not section_lines:
                return
            raw_text = "\n\n".join(section_lines).strip()
            section_lines.clear()
            if not raw_text:
                return
            san = sanitize_extracted_text(raw_text)
            for wf in san.warning_flags:
                if wf not in flags:
                    flags.append(wf)
            if san.cleaned_text.strip():
                blocks.append(DocumentSectionBlock(text=san.cleaned_text, section=cur_section))

        for child in body:
            tag = child.tag.split("}")[-1]
            if tag == "p":
                txt = _extract_paragraph_text(child)
                if not txt:
                    continue
                if _detect_heading_level(child):
                    _flush_block()
                    cur_section = txt[:200]
                else:
                    section_lines.append(txt)
            elif tag == "tbl":
                md_tbl = _table_to_markdown(child)
                if md_tbl:
                    section_lines.append(md_tbl)

        _flush_block()
        if not blocks:
            raise DocumentParseError("DOCX contains no extractable text after sanitization.")

        return ParsedDocument(blocks=blocks, page_count=None, warning_flags=tuple(flags))
