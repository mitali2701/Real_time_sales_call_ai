"""Tests for CNV completion endpoints, health cache headers, and notification isolation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.auth.conftest import AuthTestHarness


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    org_name: str,
    password: str | None = None,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    secret = password or "StrongPassword!1234"
    client = harness.new_client()
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": secret, "organization_name": org_name},
    )
    assert reg.status_code == 202
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": secret})
    assert login.status_code == 200
    body = login.json()
    return (
        client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(body["active_org_id"]),
    )


def test_me_password_change_revokes_sessions_and_export_excludes_secrets(
    auth_harness: AuthTestHarness,
) -> None:
    """POST /me/password verifies current password and revokes all sessions; /me/export works."""
    client1, csrf1, user_id, org_id = _register_and_login(
        auth_harness, email="pwchange@convora.example", org_name="PW Change Org"
    )
    # Create a second independent session to confirm global revocation on password change
    client2 = auth_harness.new_client()
    login2 = client2.post(
        "/api/v1/auth/login",
        json={"email": "pwchange@convora.example", "password": "StrongPassword!1234"},
    )
    assert login2.status_code == 200

    # Wrong current password -> 400
    bad = client1.post(
        "/api/v1/me/password",
        headers=_csrf(csrf1),
        json={
            "current_password": "WrongPassword!1234",
            "new_password": "NewStrongPassword!999",
        },
    )
    assert bad.status_code == 400

    # Personal export before password change returns memberships and excludes sensitive fields
    exported = client1.get("/api/v1/me/export")
    assert exported.status_code == 200
    exp_body = exported.json()
    assert exp_body["user_id"] == str(user_id)
    assert exp_body["email"] == "pwchange@convora.example"
    assert exp_body["active_org_id"] == str(org_id)
    assert exp_body["memberships"][0]["role"] == "owner"
    assert "password_hash" not in exported.text
    assert "csrf_token" not in exported.text

    # Valid password change -> 200 and revokes ALL sessions
    ok = client1.post(
        "/api/v1/me/password",
        headers=_csrf(csrf1),
        json={
            "current_password": "StrongPassword!1234",
            "new_password": "NewStrongPassword!999",
        },
    )
    assert ok.status_code == 200
    assert client1.get("/api/v1/me").status_code == 401
    assert client2.get("/api/v1/me").status_code == 401

    # Old password rejected, new password succeeds
    assert (
        client1.post(
            "/api/v1/auth/login",
            json={"email": "pwchange@convora.example", "password": "StrongPassword!1234"},
        ).status_code
        == 401
    )
    relogin = client1.post(
        "/api/v1/auth/login",
        json={"email": "pwchange@convora.example", "password": "NewStrongPassword!999"},
    )
    assert relogin.status_code == 200


def test_privacy_export_and_org_retention_purge_enforce_owner_rbac_and_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """GET /privacy/export and POST /org/retention/purge work for owner and isolate tenants."""
    owner_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness, email="privacy-owner@convora.example", org_name="Privacy Export Org"
    )
    owner_b, _csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness, email="privacy-other@convora.example", org_name="Other Tenant Org"
    )

    cust_res = owner_a.post(
        "/api/v1/customers",
        headers=_csrf(csrf_a),
        json={"full_name": "Kiran Rao", "email": "kiran@synthetic.example"},
    )
    assert cust_res.status_code == 201
    customer_id = uuid.UUID(cust_res.json()["id"])

    conv_res = owner_a.post(
        "/api/v1/conversations",
        headers=_csrf(csrf_a),
        json={"customer_id": str(customer_id), "channel": "live", "title": "Exportable Call"},
    )
    assert conv_res.status_code == 201
    conv_id = conv_res.json()["id"]

    # Record consent on conversation
    consent_res = owner_a.post(
        f"/api/v1/conversations/{conv_id}/consent",
        headers=_csrf(csrf_a),
        json={"consent_type": "recording", "granted": True, "lawful_basis": "customer_affirmative"},
    )
    assert consent_res.status_code == 201

    # Owner export succeeds and includes customer + conversation + consent history
    exp_res = owner_a.get("/api/v1/privacy/export", params={"customer_id": str(customer_id)})
    assert exp_res.status_code == 200
    exp = exp_res.json()
    assert exp["customer"]["id"] == str(customer_id)
    assert len(exp["conversations"]) == 1
    assert exp["conversations"][0]["conversation"]["id"] == conv_id
    assert len(exp["conversations"][0]["consent_history"]) == 1

    # Cross-tenant customer lookup fails cleanly with 404
    assert (
        owner_b.get("/api/v1/privacy/export", params={"customer_id": str(customer_id)}).status_code
        == 404
    )

    # Invite sales user and verify privacy:manage endpoints return 403
    inv = owner_a.post(
        "/api/v1/org/invitations",
        headers=_csrf(csrf_a),
        json={"email": "sales-priv@convora.example", "role": "sales"},
    )
    assert inv.status_code == 201
    sales_client = auth_harness.new_client()
    sales_tok = parse_qs(
        urlparse(auth_harness.email_sink.invitation_outbox[-1].invitation_url).query
    )["token"][0]
    assert (
        sales_client.post(
            "/api/v1/invitations/accept",
            json={"token": sales_tok, "password": "StrongPassword!1234"},
        ).status_code
        == 200
    )
    s_login = sales_client.post(
        "/api/v1/auth/login",
        json={"email": "sales-priv@convora.example", "password": "StrongPassword!1234"},
    ).json()
    assert (
        sales_client.get(
            "/api/v1/privacy/export", params={"customer_id": str(customer_id)}
        ).status_code
        == 403
    )
    assert (
        sales_client.post(
            "/api/v1/org/retention/purge", headers=_csrf(s_login["csrf_token"])
        ).status_code
        == 403
    )

    # Backdate conversation expiration so owner retention purge deletes it
    rec = auth_harness.consent_repo.conversations[uuid.UUID(conv_id)]
    from dataclasses import replace

    auth_harness.consent_repo.conversations[uuid.UUID(conv_id)] = replace(
        rec,
        expires_at=datetime.now(UTC) - timedelta(days=2),
    )
    purge_res = owner_a.post("/api/v1/org/retention/purge", headers=_csrf(csrf_a))
    assert purge_res.status_code == 200
    assert purge_res.json()["conversations_deleted"] >= 1


def test_health_ready_no_store_and_speech_health_includes_ffmpeg_flag(
    auth_harness: AuthTestHarness,
) -> None:
    """Health/ready endpoints send Cache-Control: no-store; /speech/health exposes ffmpeg flag."""
    raw_client = TestClient(create_app(Settings(app_env="test")))
    for path in ("/health", "/api/v1/health", "/ready", "/api/v1/ready"):
        resp = raw_client.get(path)
        assert resp.headers.get("Cache-Control") == "no-store"

    owner, _csrf_tok, _uid, _org_id = _register_and_login(
        auth_harness, email="stt-health@convora.example", org_name="STT Health Org"
    )
    stt = owner.get("/api/v1/speech/health")
    assert stt.status_code == 200
    assert isinstance(stt.json()["ffmpeg_available"], bool)


def test_workflow_org_wide_notification_cannot_be_marked_read_globally(
    auth_harness: AuthTestHarness,
) -> None:
    """Org-wide (user_id=None) workflow notifications must not flip read globally for everyone."""
    owner, csrf_tok, owner_id, org_id = _register_and_login(
        auth_harness, email="notif-owner@convora.example", org_name="Notif Isolation Org"
    )
    # Seed one org-wide notification and one user-targeted notification in WorkflowRepository
    org_notif_id = uuid.uuid4()
    own_notif_id = uuid.uuid4()
    now = datetime.now(UTC)
    from app.workflows.repository import NotificationRecord

    auth_harness.workflow_repo.notifications[org_notif_id] = NotificationRecord(
        id=org_notif_id,
        org_id=org_id,
        user_id=None,
        title="Org Broadcast",
        body="Broadcast announcement",
        kind="info",
        resource_type="workflow",
        resource_id=None,
        is_read=False,
        created_at=now,
    )
    auth_harness.workflow_repo.notifications[own_notif_id] = NotificationRecord(
        id=own_notif_id,
        org_id=org_id,
        user_id=owner_id,
        title="Direct Alert",
        body="Assigned to you",
        kind="info",
        resource_type="ticket",
        resource_id=None,
        is_read=False,
        created_at=now,
    )

    read_org_wide = owner.post(
        f"/api/v1/notifications/{org_notif_id}/read",
        headers=_csrf(csrf_tok),
    )
    assert read_org_wide.status_code == 404
    assert auth_harness.workflow_repo.notifications[org_notif_id].is_read is False

    ok = owner.post(f"/api/v1/notifications/{own_notif_id}/read", headers=_csrf(csrf_tok))
    assert ok.status_code == 200
    assert ok.json()["is_read"] is True
