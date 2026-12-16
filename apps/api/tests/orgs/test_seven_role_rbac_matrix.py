"""Parameterized 7-role RBAC & cross-tenant matrix tests over real HTTP routes."""

from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.core.permissions import ALL_ROLES


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness, *, email: str, org_name: str
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword!1234",
                "organization_name": org_name,
                "industry": "car_showroom",
            },
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!1234"},
    )
    assert login.status_code == 200
    body = login.json()
    return (
        client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(body["active_org_id"]),
    )


def _invite_and_login_role(
    harness: AuthTestHarness,
    *,
    owner_client: TestClient,
    owner_csrf: str,
    role: str,
) -> tuple[TestClient, str, uuid.UUID]:
    email = f"role-{role}@convora.example"
    inv = owner_client.post(
        "/api/v1/org/invitations",
        headers=_csrf(owner_csrf),
        json={"email": email, "role": role},
    )
    assert inv.status_code == 201, inv.text
    inv_tok = parse_qs(urlparse(harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/invitations/accept",
            json={"token": inv_tok, "password": "StrongPassword!1234"},
        ).status_code
        == 200
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!1234"},
    )
    assert login.status_code == 200
    body = login.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"])


@pytest.mark.parametrize(
    (
        "role",
        "expect_org_read",
        "expect_audit",
        "expect_prod_write",
        "expect_crm_write",
        "expect_support_write",
        "expect_wf_read",
        "expect_privacy",
    ),
    [
        ("owner", True, True, True, True, True, True, True),
        ("admin", True, True, True, True, True, True, False),
        ("manager", True, False, True, True, True, True, False),
        ("sales", False, False, False, True, False, False, False),
        ("support", False, False, False, False, True, False, False),
        ("analyst", False, False, False, False, False, True, False),
        ("read_only", False, False, False, False, False, False, False),
    ],
)
def test_seven_role_http_rbac_matrix_and_ownership_scope(
    auth_harness: AuthTestHarness,
    role: str,
    expect_org_read: bool,
    expect_audit: bool,
    expect_prod_write: bool,
    expect_crm_write: bool,
    expect_support_write: bool,
    expect_wf_read: bool,
    expect_privacy: bool,
) -> None:
    """Verify all 7 roles against core API permission boundaries and ownership scope."""
    owner_client, owner_csrf, _owner_uid, _org_a = _register_and_login(
        auth_harness, email=f"matrix-owner-{role}@convora.example", org_name=f"Matrix Org {role}"
    )
    other_owner, _other_csrf, _other_uid, _org_b = _register_and_login(
        auth_harness, email=f"matrix-foreign-{role}@convora.example", org_name=f"Foreign Org {role}"
    )

    # Seed baseline tenant resources owned by Owner A
    cust_res = owner_client.post(
        "/api/v1/customers",
        headers=_csrf(owner_csrf),
        json={"full_name": "Matrix Customer", "email": f"cust-{role}@synthetic.example"},
    )
    assert cust_res.status_code == 201
    customer_id = cust_res.json()["id"]

    conv_res = owner_client.post(
        "/api/v1/conversations",
        headers=_csrf(owner_csrf),
        json={"customer_id": customer_id, "channel": "live", "title": "Owner Seed Call"},
    )
    assert conv_res.status_code == 201
    owner_conv_id = conv_res.json()["id"]

    if role == "owner":
        actor_client, actor_csrf = owner_client, owner_csrf
    else:
        actor_client, actor_csrf, _uid = _invite_and_login_role(
            auth_harness,
            owner_client=owner_client,
            owner_csrf=owner_csrf,
            role=role,
        )

    # All 7 roles can read products & analytics summary
    assert actor_client.get("/api/v1/products").status_code == 200
    assert actor_client.get("/api/v1/analytics/summary").status_code == 200

    # Role-specific feature gates
    assert actor_client.get("/api/v1/org/setup").status_code == (200 if expect_org_read else 403)
    assert actor_client.get("/api/v1/audit-logs").status_code == (200 if expect_audit else 403)
    assert actor_client.get("/api/v1/workflows").status_code == (200 if expect_wf_read else 403)
    assert (
        actor_client.get(
            "/api/v1/privacy/export", params={"customer_id": customer_id}
        ).status_code
        == (200 if expect_privacy else 403)
    )
    assert (
        actor_client.post("/api/v1/org/retention/purge", headers=_csrf(actor_csrf)).status_code
        == (200 if expect_privacy else 403)
    )
    assert (
        actor_client.post(
            "/api/v1/products",
            headers=_csrf(actor_csrf),
            json={
                "kind": "product",
                "sku": f"SKU-{role.upper()}",
                "name": f"Plan {role}",
                "description": "RBAC matrix test plan",
                "price": 49.0,
                "currency": "USD",
                "status": "active",
                "attributes": {
                    "make": "Hyundai",
                    "model": "Creta",
                    "variant": "SX",
                    "fuel": "hybrid",
                    "transmission": "automatic",
                    "body_type": "suv",
                    "seats": 5,
                    "ex_showroom_price": 21950.0,
                },
            },
        ).status_code
        == (201 if expect_prod_write else 403)
    )
    assert (
        actor_client.post(
            "/api/v1/customers",
            headers=_csrf(actor_csrf),
            json={"full_name": f"Prospect {role}"},
        ).status_code
        == (201 if expect_crm_write else 403)
    )
    assert (
        actor_client.post(
            "/api/v1/tickets",
            headers=_csrf(actor_csrf),
            json={"subject": f"Ticket {role}", "description": "Help needed", "priority": "high"},
        ).status_code
        == (201 if expect_support_write else 403)
    )

    # Ownership scope on conversations: sales/support use conv:read:own (denied -> 403)
    expected_conv_status = 403 if role in {"sales", "support"} else 200
    assert (
        actor_client.get(f"/api/v1/conversations/{owner_conv_id}").status_code
        == expected_conv_status
    )

    # Cross-tenant isolation from Org B owner fails closed cleanly with 404
    assert other_owner.get(f"/api/v1/customers/{customer_id}").status_code == 404
    assert other_owner.get(f"/api/v1/conversations/{owner_conv_id}").status_code == 404


def test_all_seven_canonical_roles_covered() -> None:
    """Confirm the parameterized RBAC matrix covers every canonical role in ALL_ROLES."""
    assert set(ALL_ROLES) == {
        "owner",
        "admin",
        "manager",
        "sales",
        "support",
        "analyst",
        "read_only",
    }
