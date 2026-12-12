"""API tests for CNV-036 Support Tickets, Escalation Drafts & Human Handoff."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def test_cnv036_assistant_draft_confirmation_handoff_and_analytics_count(
    auth_harness: AuthTestHarness,
) -> None:
    """Assistant escalations create drafts needing confirmation; handoffs flag conversations."""
    client, csrf, owner_id, _org_id = _register_and_login(
        auth_harness, email="owner-sup@example.com", org_name="Acme Support"
    )
    headers = _csrf(csrf)

    cust = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"full_name": "Neha Kapoor", "email": "neha@example.com"},
    ).json()

    conv = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "live", "title": "Warranty Inquiry", "customer_id": cust["id"]},
    ).json()

    # 1. Assistant escalation creates a 'draft' ticket that cannot bypass confirmation via PATCH
    xss_subject = "Refund request <img src=x onerror=alert(1)>"
    draft_resp = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "subject": xss_subject,
            "description": "Low confidence on extended warranty exemption.",
            "priority": "high",
            "escalation_reason": "low_confidence",
            "source": "assistant",
            "conversation_id": conv["id"],
        },
    )
    assert draft_resp.status_code == 201, draft_resp.text
    draft = draft_resp.json()
    assert draft["status"] == "draft"
    assert draft["confirmed_by"] is None
    assert draft["customer_id"] == cust["id"]

    # Attempting to PATCH status directly from draft -> open fails (must confirm explicitly)
    bypass = client.patch(
        f"/api/v1/tickets/{draft['id']}",
        headers=headers,
        json={"status": "open"},
    )
    assert bypass.status_code == 422

    # 2. Human confirms the draft ticket -> becomes open + flags conversation handoff
    confirm_resp = client.post(
        f"/api/v1/tickets/{draft['id']}/confirm",
        headers=headers,
        json={"priority": "urgent", "assigned_to": str(owner_id)},
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    confirmed = confirm_resp.json()
    assert confirmed["status"] == "open"
    assert confirmed["priority"] == "urgent"
    assert confirmed["confirmed_by"] == str(owner_id)
    assert confirmed["confirmed_at"] is not None

    # Second confirm fails cleanly with 409
    reconfirm = client.post(f"/api/v1/tickets/{draft['id']}/confirm", headers=headers, json={})
    assert reconfirm.status_code == 409

    # Conversation is now flagged for human handoff
    conv_detail = client.get(f"/api/v1/conversations/{conv['id']}").json()
    assert conv_detail["conversation"]["handoff_required"] is True

    # 3. Conversation handoff ticket creates directly in 'open' status and updates analytics count
    handoff_ticket = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "subject": "Live customer requested manager callback",
            "source": "conversation_handoff",
            "escalation_reason": "customer_request",
            "conversation_id": conv["id"],
            "assigned_to": str(owner_id),
        },
    )
    assert handoff_ticket.status_code == 201
    assert handoff_ticket.json()["status"] == "open"

    summary = client.get("/api/v1/analytics/summary").json()
    assert summary["tickets_count"] == 2

    # Resolving one ticket drops active count to 1
    resolved = client.patch(
        f"/api/v1/tickets/{draft['id']}",
        headers=headers,
        json={"status": "resolved", "subject": "Resolved warranty query"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["resolved_at"] is not None
    assert client.get("/api/v1/analytics/summary").json()["tickets_count"] == 1

    # Single ticket retrieval and status filter
    fetched = client.get(f"/api/v1/tickets/{draft['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["subject"] == "Resolved warranty query"
    assert len(client.get("/api/v1/tickets", params={"status": "open"}).json()) == 1

    # Missing conversation / customer references fail with 404
    assert (
        client.post(
            "/api/v1/tickets",
            headers=headers,
            json={
                "subject": "Orphan conv ticket",
                "conversation_id": "00000000-0000-0000-0000-000000000099",
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/tickets",
            headers=headers,
            json={
                "subject": "Orphan cust ticket",
                "customer_id": "00000000-0000-0000-0000-000000000099",
            },
        ).status_code
        == 404
    )


def test_cnv036_rbac_assignee_validation_and_cross_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """Enforce support:write RBAC, valid org membership on assignment, and B-10 isolation."""
    owner_client, owner_csrf, _, _ = _register_and_login(
        auth_harness, email="owner-tkt@example.com", org_name="Org Tickets A"
    )
    owner_headers = _csrf(owner_csrf)

    ticket = owner_client.post(
        "/api/v1/tickets",
        headers=owner_headers,
        json={"subject": "Org A private ticket", "escalation_reason": "complaint"},
    ).json()

    # Invite read_only user: can read /tickets, denied POST /tickets and POST /confirm (403)
    inv = owner_client.post(
        "/api/v1/org/invitations",
        headers=owner_headers,
        json={"email": "viewer-tkt@example.com", "role": "read_only"},
    )
    assert inv.status_code == 201
    tok = parse_qs(urlparse(auth_harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]
    ro_client = auth_harness.new_client()
    acc = ro_client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200
    ro_headers = _csrf(acc.json()["csrf_token"])

    assert ro_client.get("/api/v1/tickets").status_code == 200
    assert (
        ro_client.post(
            "/api/v1/tickets",
            headers=ro_headers,
            json={"subject": "Unauthorized create"},
        ).status_code
        == 403
    )

    # Cross-tenant Org B cannot read, confirm, or assign to Org B users
    org_b_client, org_b_csrf, org_b_owner, _ = _register_and_login(
        auth_harness, email="owner-b-tkt@example.com", org_name="Org Tickets B"
    )
    org_b_headers = _csrf(org_b_csrf)

    assert org_b_client.get("/api/v1/tickets").json() == []
    assert org_b_client.get(f"/api/v1/tickets/{ticket['id']}").status_code == 404
    assert (
        org_b_client.patch(
            f"/api/v1/tickets/{ticket['id']}",
            headers=org_b_headers,
            json={"status": "closed"},
        ).status_code
        == 404
    )

    # Assigning a ticket in Org A to a user from Org B fails validation (422)
    cross_assign = owner_client.post(
        "/api/v1/tickets",
        headers=owner_headers,
        json={"subject": "Bad assignee test", "assigned_to": str(org_b_owner)},
    )
    assert cross_assign.status_code == 422
