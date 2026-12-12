"""API and unit tests for CNV-039 analytics breakdowns, role scoping, CSV exports & audits."""

from __future__ import annotations

import asyncio
import csv
import io
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

from app.ai.schemas.tasks import (
    ConversationAnalysisV1Out,
    EntitiesOut,
    ProvenanceOut,
    SentimentOut,
)
from app.analytics.repository import build_safe_csv, sanitize_csv_cell
from app.business.seeds import CLASS_A_DEMO_PACKS
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import (
    _csrf,
    _grant_recording_and_transcription,
    _register_and_login,
)


def _add_org_member_with_role(
    harness: AuthTestHarness,
    *,
    owner_client,
    owner_csrf: str,
    email: str,
    role: str,
):
    invite = owner_client.post(
        "/api/v1/org/invitations",
        headers=_csrf(owner_csrf),
        json={"email": email, "role": role},
    )
    assert invite.status_code == 201, invite.text
    raw_token = parse_qs(urlparse(harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]

    member_client = harness.new_client()
    accept = member_client.post(
        "/api/v1/invitations/accept",
        json={"token": raw_token, "password": "StrongPassword!99"},
    )
    assert accept.status_code == 200, accept.text
    member_csrf = accept.json()["csrf_token"]
    member_id = uuid.UUID(accept.json()["user_id"])
    return member_client, member_csrf, member_id


def test_sanitize_csv_cell_neutralizes_formula_prefixes() -> None:
    """Risky spreadsheet prefixes and leading whitespace triggers must be apostrophe-prefixed."""
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert sanitize_csv_cell("-2+3") == "'-2+3"
    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_csv_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_csv_cell(" =HYPERLINK()") == "' =HYPERLINK()"
    assert sanitize_csv_cell("Atlas SUV") == "Atlas SUV"
    assert sanitize_csv_cell(None) == ""

    raw_csv = build_safe_csv(
        headers=["title", "notes"],
        rows=[["Safe Title", "=1+1"], ["+Evil", "Normal"]],
    ).decode("utf-8")
    parsed = list(csv.reader(io.StringIO(raw_csv)))
    assert parsed[1] == ["Safe Title", "'=1+1"]
    assert parsed[2] == ["'+Evil", "Normal"]


def test_cnv039_breakdowns_role_scoping_exports_and_audit(auth_harness: AuthTestHarness) -> None:
    """Verify metric breakdowns, own-resource scoping, CSV injection sanitization & audits."""
    owner, owner_csrf, owner_id, org_id = _register_and_login(
        auth_harness, email="owner-ana@convora.example", org_name="Analytics Corp"
    )
    owner_headers = _csrf(owner_csrf)

    # Apply Car Showroom template so products and pipeline stages match
    assert (
        owner.put(
            "/api/v1/org/setup",
            headers=owner_headers,
            json={"step": "organization", "template_slug": "car_showroom"},
        ).status_code
        == 200
    )

    sales1, s1_csrf, sales1_id = _add_org_member_with_role(
        auth_harness,
        owner_client=owner,
        owner_csrf=owner_csrf,
        email="sales1-ana@convora.example",
        role="sales",
    )
    sales2, s2_csrf, sales2_id = _add_org_member_with_role(
        auth_harness,
        owner_client=owner,
        owner_csrf=owner_csrf,
        email="sales2-ana@convora.example",
        role="sales",
    )
    analyst, analyst_csrf, _ = _add_org_member_with_role(
        auth_harness,
        owner_client=owner,
        owner_csrf=owner_csrf,
        email="analyst-ana@convora.example",
        role="analyst",
    )

    # Create a catalog product referenced in leads & analysis
    car_spec = CLASS_A_DEMO_PACKS["car_showroom"].products[0]
    prod_resp = owner.post(
        "/api/v1/products",
        headers=owner_headers,
        json={
            "kind": car_spec.kind,
            "sku": car_spec.sku,
            "name": car_spec.name,
            "price": car_spec.price,
            "currency": car_spec.currency,
            "attributes": car_spec.attributes,
        },
    )
    assert prod_resp.status_code == 201, prod_resp.text
    prod_id = prod_resp.json()["id"]

    # Create customer & two conversations (one owned by sales1, one by sales2)
    cust_resp = owner.post(
        "/api/v1/customers",
        headers=owner_headers,
        json={"full_name": "Aarav Test", "email": "aarav@cust.example"},
    )
    assert cust_resp.status_code == 201
    cust_id = cust_resp.json()["id"]

    c1 = sales1.post(
        "/api/v1/conversations",
        headers=_csrf(s1_csrf),
        json={"channel": "live", "title": "Sales1 Call", "customer_id": cust_id},
    ).json()
    _grant_recording_and_transcription(sales1, s1_csrf, c1["id"])

    c2 = sales2.post(
        "/api/v1/conversations",
        headers=_csrf(s2_csrf),
        json={"channel": "upload", "title": "Sales2 Call", "customer_id": cust_id},
    ).json()
    _grant_recording_and_transcription(sales2, s2_csrf, c2["id"])

    # Seed structured analyses on c1 & c2 directly into analysis_repo
    now = datetime.now(UTC)

    async def _seed_analyses() -> None:
        await auth_harness.analysis_repo.upsert_analysis(
            org_id=org_id,
            conversation_id=uuid.UUID(c1["id"]),
            analysis=ConversationAnalysisV1Out(
                intent="test_drive",
                sentiment=SentimentOut(label="positive", score=0.9),
                entities=EntitiesOut(product=[car_spec.name]),
                requirements=["automatic SUV"],
                objections=["waiting period too long"],
                summary="Interested in test drive.",
                provenance=ProvenanceOut(model="stub", tier="primary"),
            ),
            now=now,
        )
        await auth_harness.analysis_repo.upsert_analysis(
            org_id=org_id,
            conversation_id=uuid.UUID(c2["id"]),
            analysis=ConversationAnalysisV1Out(
                intent="price_negotiation",
                sentiment=SentimentOut(label="neutral", score=0.6),
                entities=EntitiesOut(),
                requirements=[],
                objections=["EMI interest rate high"],
                summary="Price check.",
                provenance=ProvenanceOut(model="stub", tier="primary"),
            ),
            now=now,
        )

    asyncio.run(_seed_analyses())

    # Create two leads: lead1 assigned to sales1 (with risky CSV payload), lead2 assigned to sales2
    l1 = owner.post(
        "/api/v1/leads",
        headers=owner_headers,
        json={
            "customer_id": cust_id,
            "title": "=CMD|' /C calc'!A0 Lead1",
            "stage": "enquiry",
            "assigned_to": str(sales1_id),
            "interested_product_ids": [prod_id],
            "notes": "@SUM(1+1) discount ask",
        },
    )
    assert l1.status_code == 201, l1.text

    l2 = owner.post(
        "/api/v1/leads",
        headers=owner_headers,
        json={
            "customer_id": cust_id,
            "title": "Sales2 Private Lead",
            "stage": "test_drive",
            "assigned_to": str(sales2_id),
            "notes": "Private to sales2",
        },
    )
    assert l2.status_code == 201, l2.text

    # 1. Sales1 sees ONLY their own leads/conversations/intents/objections
    s1_leads = sales1.get("/api/v1/analytics/leads")
    assert s1_leads.status_code == 200
    assert s1_leads.json()["total"] == 1
    assert [b["key"] for b in s1_leads.json()["breakdown"]] == ["enquiry"]

    s1_intents = sales1.get("/api/v1/analytics/intents")
    assert s1_intents.status_code == 200
    assert s1_intents.json()["total"] == 1
    assert [b["key"] for b in s1_intents.json()["breakdown"]] == ["test_drive"]

    s1_obj = sales1.get("/api/v1/analytics/objections")
    assert s1_obj.status_code == 200
    assert s1_obj.json()["total"] == 1
    assert s1_obj.json()["breakdown"][0]["label"] == "waiting period too long"

    # 2. Analyst sees org-wide data across all sales reps + popular_products aggregation
    an_leads = analyst.get("/api/v1/analytics/leads")
    assert an_leads.status_code == 200
    assert an_leads.json()["total"] == 2

    an_products = analyst.get("/api/v1/analytics/popular_products")
    assert an_products.status_code == 200
    assert an_products.json()["total"] == 2  # 1 lead reference + 1 conversation mention
    assert an_products.json()["breakdown"][0]["label"] == car_spec.name

    an_convs = analyst.get("/api/v1/analytics/conversations")
    assert an_convs.status_code == 200 and an_convs.json()["total"] == 2

    an_tickets = analyst.get("/api/v1/analytics/tickets")
    assert an_tickets.status_code == 200 and an_tickets.json()["total"] == 0

    # Invalid metric & inverted dates return 422
    assert owner.get("/api/v1/analytics/unknown_metric").status_code == 422
    assert (
        owner.get(
            "/api/v1/analytics/leads",
            params={"from_date": "2026-12-10T00:00:00Z", "to_date": "2026-12-01T00:00:00Z"},
        ).status_code
        == 422
    )

    # 3. Export RBAC & CSRF enforcement: sales cannot export; analyst must provide CSRF
    assert (
        sales1.post(
            "/api/v1/exports",
            headers=_csrf(s1_csrf),
            json={"metric": "leads", "format": "csv"},
        ).status_code
        == 403
    )
    assert (
        analyst.post(
            "/api/v1/exports",
            json={"metric": "leads", "format": "csv"},
        ).status_code
        == 403
    )

    # 4. Analyst creates leads CSV export -> 202 and downloads formula-safe CSV
    exp = analyst.post(
        "/api/v1/exports",
        headers=_csrf(analyst_csrf),
        json={"metric": "leads", "format": "csv"},
    )
    assert exp.status_code == 202, exp.text
    exp_body = exp.json()
    assert exp_body["state"] == "succeeded"
    assert exp_body["row_count"] == 2
    assert exp_body["download_url"] == f"/api/v1/exports/{exp_body['id']}/download"

    assert analyst.get(f"/api/v1/exports/{exp_body['id']}").status_code == 200
    assert analyst.get(f"/api/v1/jobs/{exp_body['id']}").status_code == 200

    dl = analyst.get(exp_body["download_url"])
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("text/csv")
    assert dl.headers.get("x-content-type-options") == "nosniff"
    csv_rows = list(csv.reader(io.StringIO(dl.text)))
    assert csv_rows[0] == ["id", "title", "stage", "score", "source", "notes", "created_at"]
    titles_by_notes = {row[5]: row[1] for row in csv_rows[1:]}
    assert titles_by_notes["'@SUM(1+1) discount ask"] == "'=CMD|' /C calc'!A0 Lead1"

    # 5. Cross-tenant isolation: another org owner cannot view or download this export
    outsider, _, _, _ = _register_and_login(
        auth_harness, email="outsider-ana@convora.example", org_name="Other Org"
    )
    assert outsider.get(f"/api/v1/exports/{exp_body['id']}").status_code == 404
    assert outsider.get(exp_body["download_url"]).status_code == 404

    # 6. Audit trail records metadata-only analytics.exported event
    audit_resp = owner.get("/api/v1/audit-logs", params={"action": "analytics.exported"})
    assert audit_resp.status_code == 200, audit_resp.text
    items = audit_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["target_id"] == exp_body["id"]
    assert items[0]["diff_summary"]["metric"] == "leads"
    assert items[0]["diff_summary"]["row_count"] == 2
    assert "Sales2 Private Lead" not in str(items[0])
