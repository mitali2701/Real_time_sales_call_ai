"""CNV-022 tests for DOCX & CSV safe parsing, S-04 attack blocking, & hybrid retrieval."""

from __future__ import annotations

import io
import zipfile
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.knowledge.parsers import DocumentParseError
from app.knowledge.parsers.csv import CsvDocumentParser
from app.knowledge.parsers.docx import DocxDocumentParser


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _build_minimal_docx(
    *,
    document_xml: str | None = None,
    extra_entries: dict[str, bytes] | None = None,
    external_rels: bool = False,
) -> bytes:
    """Construct a valid minimal OOXML .docx archive cleanly using stdlib zipfile."""
    body_xml = document_xml or (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        "<w:p><w:pPr><w:pStyle w:val=\"Heading1\"/></w:pPr>"
        "<w:r><w:t>Showroom Extended Warranty</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Comprehensive powertrain coverage runs 5 years or 100000 km."
        "</w:t></w:r></w:p>"
        "<w:tbl>"
        "<w:tr><w:tc><w:p><w:r><w:t>Plan</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Coverage</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>Gold Care</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Clutch and suspension components included</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
        "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", body_xml.encode("utf-8"))
        if external_rels:
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships '
                'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/hyperlink" '
                'Target="https://evil.example/track" TargetMode="External"/>'
                "</Relationships>"
            )
            zf.writestr("word/_rels/document.xml.rels", rels_xml.encode("utf-8"))
        for k, v in (extra_entries or {}).items():
            zf.writestr(k, v)
    return buf.getvalue()


def _register_and_login(
    harness: AuthTestHarness, *, email: str, org_name: str
) -> tuple[TestClient, str]:
    pw = "CorrectHorseBattery!2026"
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": pw,
                "organization_name": org_name,
                "industry": "car_showroom",
            },
        ).status_code
        == 202
    )
    tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return client, login.json()["csrf_token"]


def test_cnv022_docx_and_csv_parser_safety_guards() -> None:
    """S-04: Verify OOXML macro/XXE/link protections and CSV formula neutralization."""
    # Valid DOCX extracts headings, prose, and Markdown tables while flagging external links.
    parsed_docx = DocxDocumentParser().parse(
        raw_bytes=_build_minimal_docx(external_rels=True), max_pages=100
    )
    assert "external_links_ignored" in parsed_docx.warning_flags
    assert parsed_docx.blocks[0].section == "Showroom Extended Warranty"
    assert "| Plan | Coverage |" in parsed_docx.blocks[0].text
    assert "| Gold Care | Clutch and suspension components included |" in parsed_docx.blocks[0].text

    # Macro-enabled vbaProject.bin or OLE objects rejected cleanly.
    with pytest.raises(DocumentParseError) as macro_exc:
        DocxDocumentParser().parse(
            raw_bytes=_build_minimal_docx(extra_entries={"word/vbaProject.bin": b"VBA!"}),
            max_pages=100,
        )
    assert "macro" in str(macro_exc.value).lower()

    # XXE DOCTYPE/ENTITY inside XML rejected deterministically.
    xxe_xml = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(DocumentParseError) as xxe_exc:
        DocxDocumentParser().parse(
            raw_bytes=_build_minimal_docx(document_xml=xxe_xml), max_pages=100
        )
    assert "dtd" in str(xxe_exc.value).lower()

    # Zip path traversal rejected cleanly.
    with pytest.raises(DocumentParseError):
        DocxDocumentParser().parse(
            raw_bytes=_build_minimal_docx(extra_entries={"../../evil.txt": b"boom"}),
            max_pages=100,
        )

    # Corrupt zip bytes rejected cleanly.
    with pytest.raises(DocumentParseError):
        DocxDocumentParser().parse(raw_bytes=b"PK\x03\x04corrupted", max_pages=100)

    # CSV parses headers + neutralizes spreadsheet formula cells cleanly.
    csv_bytes = (
        b"Model,Offer,Discount\r\n"
        b"Creta SX,=CMD|' /C calc'!A0,500\r\n"
        b'Tucson,+HYPERLINK("http://evil.example"),-250\r\n'
    )
    parsed_csv = CsvDocumentParser().parse(raw_bytes=csv_bytes, max_pages=100)
    assert "csv_formulas_neutralized" in parsed_csv.warning_flags
    table_text = parsed_csv.blocks[0].text
    assert "| Model | Offer | Discount |" in table_text
    assert "'=CMD" in table_text
    assert "'+HYPERLINK" in table_text
    assert "| -250 |" in table_text

    # Adversarial CSV: control-char + leading whitespace formula bypass & header deduplication.
    tricky_csv = (
        b"Item,Item,,Rate\n"
        b"Sedan,\x01=EVIL(),\t  +SUM(1;2),-19.99\n"
        b'SUV,"   -CMD(\'calc\')",,"  \t=1+1"\n'
    )
    parsed_tricky = CsvDocumentParser().parse(raw_bytes=tricky_csv, max_pages=100)
    assert "csv_formulas_neutralized" in parsed_tricky.warning_flags
    tricky_md = parsed_tricky.blocks[0].text
    assert "| Item | Item (2) | column_3 | Rate |" in tricky_md
    assert "'=EVIL()" in tricky_md
    assert "'+SUM(1;2)" in tricky_md
    assert "'-CMD" in tricky_md
    assert "'=1+1" in tricky_md
    assert "| -19.99 |" in tricky_md

    # Oversized cell, row cap, embedded OLE/ActiveX, OLE rel, and duplicate entry fail cleanly.
    with pytest.raises(DocumentParseError):
        CsvDocumentParser().parse(raw_bytes=b"A,B\nx," + b"z" * 4500, max_pages=100)
    with pytest.raises(DocumentParseError):
        CsvDocumentParser().parse(raw_bytes=b"A\n" + b"v\n" * 5005, max_pages=100)
    for bad_entry in (
        {"word/embeddings/item1.xml": b"<ole/>"},
        {"word/activex/control1.xml": b"<ocx/>"},
        {
            "word/_rels/document.xml.rels": (
                b'<?xml version="1.0"?>'
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rId9" '
                b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"'
                b' Target="embeddings/obj.dat"/></Relationships>'
            )
        },
    ):
        with pytest.raises(DocumentParseError):
            DocxDocumentParser().parse(
                raw_bytes=_build_minimal_docx(extra_entries=bad_entry), max_pages=100
            )

    dup_buf = io.BytesIO()
    with zipfile.ZipFile(dup_buf, "w", zipfile.ZIP_DEFLATED) as dz:
        doc_xml = (
            b'<?xml version="1.0"?><w:document xmlns:w='
            b'"http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b"<w:body><w:p><w:r><w:t>Hi</w:t></w:r></w:p></w:body></w:document>"
        )
        dz.writestr("word/document.xml", doc_xml)
        dz.writestr("Word/Document.xml", doc_xml)
    with pytest.raises(DocumentParseError):
        DocxDocumentParser().parse(raw_bytes=dup_buf.getvalue(), max_pages=100)


def test_cnv022_docx_and_csv_end_to_end_upload_indexing_and_retrieval(
    auth_harness: AuthTestHarness,
) -> None:
    """Both DOCX and CSV upload, sanitize, embed, and retrieve cleanly within active org."""
    owner, csrf = _register_and_login(
        auth_harness, email="owner-cnv022@convora.example", org_name="Showroom Formats Ltd"
    )

    up_docx = owner.post(
        "/api/v1/knowledge/documents",
        files={
            "file": (
                "extended_warranty.docx",
                _build_minimal_docx(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"title": "DOCX Warranty Terms", "kind": "policy", "language": "en"},
        headers=_csrf(csrf),
    )
    assert up_docx.status_code == 201
    assert up_docx.json()["document"]["status"] == "indexed"

    up_csv = owner.post(
        "/api/v1/knowledge/documents",
        files={
            "file": (
                "branch_rates.csv",
                b"Branch,ServicePack,FeeINR\nWhitefield,Platinum Roadside Towing,14900\n",
                "text/csv",
            )
        },
        data={"title": "Branch Service Fees", "kind": "catalog", "language": "en"},
        headers=_csrf(csrf),
    )
    assert up_csv.status_code == 201
    assert up_csv.json()["document"]["status"] == "indexed"

    # Search hits DOCX content cleanly.
    search_docx = owner.post(
        "/api/v1/knowledge/search",
        json={"query": "Gold Care clutch and suspension coverage"},
        headers=_csrf(csrf),
    )
    assert search_docx.status_code == 200
    assert search_docx.json()["abstained"] is False
    assert search_docx.json()["hits"][0]["document_title"] == "DOCX Warranty Terms"

    # Search hits CSV table row cleanly.
    search_csv = owner.post(
        "/api/v1/knowledge/search",
        json={"query": "Whitefield Platinum Roadside Towing FeeINR"},
        headers=_csrf(csrf),
    )
    assert search_csv.status_code == 200
    assert search_csv.json()["abstained"] is False
    assert search_csv.json()["hits"][0]["document_title"] == "Branch Service Fees"
