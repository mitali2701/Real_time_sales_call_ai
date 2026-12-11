"""API tests for CNV-033 CRM (customers, leads, tasks, timeline, tags, RBAC, B-08/B-10/B-16)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def test_cnv033_customers_duplicates_leads_idempotency_tasks_and_timeline(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify customer duplicate detection, AI lead confirmation, idempotency, and timeline."""
    client, csrf, _org_id, owner_id = _register_and_login(
        auth_harness, email="owner-crm@example.com", org_name="Acme CRM"
    )
    headers = _csrf(csrf)

    # Create customer
    c_resp = client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "full_name": "Priya Nair",
            "email": "Priya.Nair@Example.com",
            "phone": "+91 98765 43210",
            "source": "call",
        },
    )
    assert c_resp.status_code == 201, c_resp.text
    customer = c_resp.json()
    assert customer["email"] == "priya.nair@example.com"

    # Duplicate email or phone -> 409
    dup_email = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"full_name": "Priya Duplicate", "email": "PRIYA.NAIR@example.com"},
    )
    assert dup_email.status_code == 409

    dup_phone = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"full_name": "Priya Phone Dup", "phone": "919876543210"},
    )
    assert dup_phone.status_code == 409

    # Invalid template stage -> 422
    bad_stage = client.post(
        "/api/v1/leads",
        headers=headers,
        json={
            "customer_id": customer["id"],
            "title": "Enterprise Plan",
            "stage": "nonexistent_stage",
        },
    )
    assert bad_stage.status_code == 422

    # AI-sourced lead without confirmed=true -> 422
    unconfirmed_ai = client.post(
        "/api/v1/leads",
        headers=headers,
        json={
            "customer_id": customer["id"],
            "title": "AI Suggested Deal",
            "source": "ai_copilot",
            "confirmed": False,
        },
    )
    assert unconfirmed_ai.status_code == 422

    # Confirmed AI lead with Idempotency-Key -> 201 and replay returns same lead (B-16)
    idem_headers = {**headers, "Idempotency-Key": "lead-idem-001"}
    lead_payload = {
        "customer_id": customer["id"],
        "title": "AI Suggested Deal",
        "source": "ai_copilot",
        "confirmed": True,
        "score": 82,
        "assigned_to": str(owner_id),
    }
    l1 = client.post("/api/v1/leads", headers=idem_headers, json=lead_payload)
    assert l1.status_code == 201, l1.text
    l2 = client.post("/api/v1/leads", headers=idem_headers, json=lead_payload)
    assert l2.status_code == 201
    assert l1.json()["id"] == l2.json()["id"]

    lead_id = l1.json()["id"]

    # Move stage
    moved = client.patch(
        f"/api/v1/leads/{lead_id}",
        headers=headers,
        json={"stage": "qualified", "score": 90},
    )
    assert moved.status_code == 200
    assert moved.json()["stage"] == "qualified"

    # Follow-up task + completion
    due_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    task_resp = client.post(
        "/api/v1/tasks",
        headers=headers,
        json={
            "title": "Send pricing deck",
            "lead_id": lead_id,
            "due_at": due_at,
        },
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    done_resp = client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=headers,
        json={"status": "completed"},
    )
    assert done_resp.status_code == 200
    assert done_resp.json()["status"] == "completed"
    assert done_resp.json()["completed_at"] is not None

    # Tags
    tag_resp = client.post(
        "/api/v1/tags",
        headers=headers,
        json={"name": "VIP", "color": "amber"},
    )
    assert tag_resp.status_code == 201
    attach = client.post(
        "/api/v1/tags/attach",
        headers=headers,
        json={
            "tag_id": tag_resp.json()["id"],
            "entity_type": "customer",
            "entity_id": customer["id"],
        },
    )
    assert attach.status_code == 204

    # Customer detail timeline reflects all events
    detail = client.get(f"/api/v1/customers/{customer['id']}")
    assert detail.status_code == 200
    detail_json = detail.json()
    assert len(detail_json["customer"]["tags"]) == 1
    types = {item["interaction_type"] for item in detail_json["timeline"]}
    expected_types = {
        "customer_created",
        "lead_created",
        "lead_stage_changed",
        "task_created",
        "task_completed",
    }
    assert expected_types <= types


def test_cnv033_sales_assigned_only_and_cross_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify B-08 (Sales sees assigned leads only) and B-10 (cross-tenant isolation)."""
    owner_client, owner_csrf, org_a_id, owner_id = _register_and_login(
        auth_harness, email="owner-a@example.com", org_name="Org Alpha"
    )
    owner_headers = _csrf(owner_csrf)

    cust_a = owner_client.post(
        "/api/v1/customers",
        headers=owner_headers,
        json={"full_name": "Alpha Lead Customer", "email": "alpha@example.com"},
    ).json()
    lead_owner = owner_client.post(
        "/api/v1/leads",
        headers=owner_headers,
        json={
            "customer_id": cust_a["id"],
            "title": "Owner Exclusive Deal",
            "assigned_to": str(owner_id),
        },
    ).json()

    # Invite a sales rep user into Org A via invitation flow
    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": "sales-a@example.com", "role": "sales"},
        headers=owner_headers,
    )
    assert inv.status_code == 201
    inv_url = auth_harness.email_sink.invitation_outbox[-1].invitation_url
    tok = parse_qs(urlparse(inv_url).query)["token"][0]
    sales_client = auth_harness.new_client()
    acc = sales_client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200
    sales_user_id = acc.json()["user_id"]
    sales_headers = _csrf(acc.json()["csrf_token"])

    # Sales creates their own lead (auto-assigned to sales_user_id)
    sales_lead = sales_client.post(
        "/api/v1/leads",
        headers=sales_headers,
        json={"customer_id": cust_a["id"], "title": "Sales Own Deal"},
    )
    assert sales_lead.status_code == 201
    assert sales_lead.json()["assigned_to"] == sales_user_id

    # Sales listing sees only their own lead, NOT owner's lead
    sales_list = sales_client.get("/api/v1/leads")
    assert sales_list.status_code == 200
    ids = {item["id"] for item in sales_list.json()}
    assert sales_lead.json()["id"] in ids
    assert lead_owner["id"] not in ids

    # Sales cannot patch owner's lead -> 403
    forbidden_patch = sales_client.patch(
        f"/api/v1/leads/{lead_owner['id']}",
        headers=sales_headers,
        json={"stage": "won"},
    )
    assert forbidden_patch.status_code == 403

    # Cross-tenant Org B cannot access Org A customer or lead
    org_b_client, _, _, _ = _register_and_login(
        auth_harness, email="owner-b@example.com", org_name="Org Beta"
    )
    assert org_b_client.get(f"/api/v1/customers/{cust_a['id']}").status_code == 404
    assert org_b_client.get("/api/v1/leads").json() == []
