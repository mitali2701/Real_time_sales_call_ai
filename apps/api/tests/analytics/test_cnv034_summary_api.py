"""API tests for CNV-034 Dashboard Overview SQL counts, filters, and role scoping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def test_cnv034_summary_real_counts_filters_and_role_scope(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify /analytics/summary returns real counts, respects date/branch filters & role scope."""
    owner_client, owner_csrf, _org_id, owner_id = _register_and_login(
        auth_harness, email="owner-ana@example.com", org_name="Analytics Org"
    )
    owner_headers = _csrf(owner_csrf)

    # Empty org -> honest zero counts, has_any_data=False
    empty_resp = owner_client.get("/api/v1/analytics/summary")
    assert empty_resp.status_code == 200
    empty_data = empty_resp.json()
    assert empty_data["conversations_count"] == 0
    assert empty_data["leads_count"] == 0
    assert empty_data["open_tasks_count"] == 0
    assert empty_data["overdue_tasks_count"] == 0
    assert empty_data["tickets_count"] == 0
    assert empty_data["has_any_data"] is False

    # Inverted date range -> 422
    bad_range = owner_client.get(
        "/api/v1/analytics/summary",
        params={
            "from_date": "2026-12-12T00:00:00Z",
            "to_date": "2026-12-10T00:00:00Z",
        },
    )
    assert bad_range.status_code == 422

    # Create branch, conversation, customer, lead, and overdue task
    branch = owner_client.post(
        "/api/v1/org/branches",
        headers=owner_headers,
        json={"name": "Main Showroom", "city": "Bengaluru"},
    )
    assert branch.status_code == 201
    branch_id = branch.json()["id"]

    conv = owner_client.post(
        "/api/v1/conversations",
        headers=owner_headers,
        json={"channel": "live", "title": "Discovery Call", "branch_id": branch_id},
    )
    assert conv.status_code == 201
    conv_id = conv.json()["id"]

    cust = owner_client.post(
        "/api/v1/customers",
        headers=owner_headers,
        json={"full_name": "Kiran Mehta", "email": "kiran@example.com"},
    ).json()

    lead = owner_client.post(
        "/api/v1/leads",
        headers=owner_headers,
        json={
            "customer_id": cust["id"],
            "title": "Owner Lead",
            "assigned_to": str(owner_id),
            "created_from_conversation": conv_id,
        },
    )
    assert lead.status_code == 201

    overdue_due = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    task = owner_client.post(
        "/api/v1/tasks",
        headers=owner_headers,
        json={"title": "Follow up overdue", "customer_id": cust["id"], "due_at": overdue_due},
    )
    assert task.status_code == 201

    # Owner sees 1 conv, 1 lead, 1 open task, 1 overdue task
    full_resp = owner_client.get("/api/v1/analytics/summary")
    assert full_resp.status_code == 200
    full = full_resp.json()
    assert full["conversations_count"] == 1
    assert full["leads_count"] == 1
    assert full["open_tasks_count"] == 1
    assert full["overdue_tasks_count"] == 1
    assert full["leads_by_stage"] == {"new": 1}
    assert full["has_any_data"] is True

    # Branch filter matches branch_id
    branch_match = owner_client.get(
        "/api/v1/analytics/summary", params={"branch_id": branch_id}
    )
    assert branch_match.status_code == 200
    assert branch_match.json()["conversations_count"] == 1
    assert branch_match.json()["leads_count"] == 1

    # Future date filter returns 0
    future_from = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    future_resp = owner_client.get(
        "/api/v1/analytics/summary", params={"from_date": future_from}
    )
    assert future_resp.status_code == 200
    assert future_resp.json()["conversations_count"] == 0
    assert future_resp.json()["leads_count"] == 0
    assert future_resp.json()["has_any_data"] is False

    # Invite sales rep -> sales sees 0 of owner's resources
    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": "sales-ana@example.com", "role": "sales"},
        headers=owner_headers,
    )
    assert inv.status_code == 201
    tok = parse_qs(urlparse(auth_harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]
    sales_client = auth_harness.new_client()
    acc = sales_client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200

    sales_summary = sales_client.get("/api/v1/analytics/summary")
    assert sales_summary.status_code == 200
    assert sales_summary.json()["conversations_count"] == 0
    assert sales_summary.json()["leads_count"] == 0
    assert sales_summary.json()["open_tasks_count"] == 0
