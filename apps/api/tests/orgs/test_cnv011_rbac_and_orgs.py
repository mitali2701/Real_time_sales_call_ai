"""CNV-011 tests for organizations, memberships, invitations, RBAC matrix (B-07, B-08)."""

from __future__ import annotations

import asyncio
import io
import secrets
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.auth.security import hash_token
from app.config import Settings
from app.core.db import Base
from app.core.models import Invitation
from app.core.permissions import (
    ALL_PERMISSIONS,
    ALL_ROLES,
    ROLE_PERMISSIONS,
    ActorContext,
    can,
    find_unprotected_routes,
    require_permission,
)
from app.main import create_app


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf_token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "organization_name": org_name},
    )
    assert reg.status_code == 202
    v_tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    assert client.get("/api/v1/auth/verify", params={"token": v_tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    return (
        client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(body["active_org_id"]),
    )


def _invite_and_accept_as_new_user(
    harness: AuthTestHarness,
    *,
    owner_client: TestClient,
    owner_csrf: str,
    invitee_email: str,
    role: str,
    password: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    inv_res = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": invitee_email, "role": role},
        headers=_csrf_headers(owner_csrf),
    )
    assert inv_res.status_code == 201
    raw_tok = _extract_token(harness.email_sink.invitation_outbox[-1].invitation_url)
    member_client = harness.new_client()
    acc_res = member_client.post(
        "/api/v1/invitations/accept",
        json={"token": raw_tok, "password": password},
    )
    assert acc_res.status_code == 200
    body = acc_res.json()
    return (
        member_client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(inv_res.json()["id"]),
    )


def test_ci_route_protection_guard_and_b07_unauthenticated_rejections(
    auth_harness: AuthTestHarness,
) -> None:
    """Every non-public route requires explicit session or RBAC guard; unauthenticated gets 401."""
    settings = Settings(app_env="test", secret_key=secrets.token_hex(32))
    app = create_app(settings)
    assert find_unprotected_routes(app) == []

    # Verify the CI route guard detects an unprotected route.
    leaky = FastAPI()

    @leaky.get("/api/v1/unprotected-leak")
    async def _leak() -> dict[str, str]:
        return {"ok": "bad"}

    assert find_unprotected_routes(leaky) == [
        "GET /api/v1/unprotected-leak (missing require_permission)"
    ]

    with pytest.raises(ValueError, match="Unknown permission"):
        require_permission("not:a_permission")

    # B-07: Protected org/user routes without session always return 401.
    dummy_id = uuid.uuid4()
    protected_calls = [
        ("GET", "/api/v1/me"),
        ("POST", "/api/v1/auth/logout-all"),
        ("POST", "/api/v1/auth/switch-org"),
        ("GET", "/api/v1/orgs"),
        ("POST", "/api/v1/orgs"),
        ("GET", "/api/v1/org"),
        ("PUT", "/api/v1/org"),
        ("GET", "/api/v1/org/members"),
        ("PATCH", f"/api/v1/org/members/{dummy_id}"),
        ("DELETE", f"/api/v1/org/members/{dummy_id}"),
        ("GET", "/api/v1/org/invitations"),
        ("POST", "/api/v1/org/invitations"),
        ("DELETE", f"/api/v1/org/invitations/{dummy_id}"),
    ]
    for method, path in protected_calls:
        res = auth_harness.client.request(method, path)
        assert res.status_code == 401, f"Expected 401 on {method} {path}, got {res.status_code}"


def test_b08_canonical_permission_matrix_and_resource_ownership(
    auth_harness: AuthTestHarness,
) -> None:
    """B-08: evaluate every role x permission pair and HTTP endpoint matrix."""
    uid = uuid.uuid4()
    other_uid = uuid.uuid4()
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()

    # Unknown role, unknown permission, None subject, inactive membership fail closed.
    assert can(None, "org:read") is False
    assert can("unknown_role", "org:read") is False
    assert can("owner", "made:up") is False
    assert (
        can(ActorContext(user_id=uid, role="owner", membership_status="suspended"), "org:read")
        is False
    )

    for role in ALL_ROLES:
        expected = ROLE_PERMISSIONS[role]
        for perm in ALL_PERMISSIONS:
            assert can(role, perm) is (perm in expected)

    # Own/assigned resource ownership checks for sales & support + cross-org refusal.
    sales_actor = ActorContext(user_id=uid, role="sales", active_org_id=org_a)
    assert can(sales_actor, "conv:write", {"org_id": org_a, "owner_user_id": uid}) is True
    assert can(sales_actor, "conv:write", {"org_id": org_a, "owner_user_id": other_uid}) is False
    assert can(sales_actor, "conv:write", {"org_id": org_b, "owner_user_id": uid}) is False
    assert can(sales_actor, "crm:write", {"org_id": org_a, "assigned_to": uid}) is True
    assert can(sales_actor, "crm:write", {"org_id": org_a, "assigned_to": other_uid}) is False

    # Exercise live HTTP permission matrix across all 7 system roles.
    owner_pw = f"owner-pw-{secrets.token_hex(8)}"
    owner_c, owner_csrf, _, org_id = _register_and_login(
        auth_harness, email="matrix-owner@acme.example", password=owner_pw, org_name="Matrix Org"
    )

    role_clients: dict[str, tuple[TestClient, str]] = {"owner": (owner_c, owner_csrf)}
    for role in ("admin", "manager", "sales", "support", "analyst", "read_only"):
        c, csrf, _, _ = _invite_and_accept_as_new_user(
            auth_harness,
            owner_client=owner_c,
            owner_csrf=owner_csrf,
            invitee_email=f"{role}@acme.example",
            role=role,
            password=f"{role}-pw-{secrets.token_hex(8)}",
        )
        role_clients[role] = (c, csrf)

    dummy_member = str(uuid.uuid4())
    for role, (client, csrf) in role_clients.items():
        headers = _csrf_headers(csrf)
        r_org_get = client.get("/api/v1/org")
        assert r_org_get.status_code == (200 if role in {"owner", "admin", "manager"} else 403)
        if r_org_get.status_code == 403:
            assert "org:read" in r_org_get.json()["detail"]

        r_org_put = client.put("/api/v1/org", json={"name": f"Org {role}"}, headers=headers)
        assert r_org_put.status_code == (200 if role in {"owner", "admin"} else 403)

        r_members = client.get("/api/v1/org/members")
        assert r_members.status_code == (200 if role in {"owner", "admin", "manager"} else 403)

        r_invs = client.get("/api/v1/org/invitations")
        assert r_invs.status_code == (200 if role in {"owner", "admin"} else 403)
        if r_invs.status_code == 403:
            assert "users:write" in r_invs.json()["detail"]

        r_invite = client.post(
            "/api/v1/org/invitations",
            json={"email": f"probe-{role}@acme.example", "role": "sales"},
            headers=headers,
        )
        assert r_invite.status_code == (201 if role in {"owner", "admin"} else 403)

        r_patch_missing = client.patch(
            f"/api/v1/org/members/{dummy_member}",
            json={"role": "analyst"},
            headers=headers,
        )
        assert r_patch_missing.status_code == (404 if role in {"owner", "admin"} else 403)

        r_del_missing = client.delete(f"/api/v1/org/members/{dummy_member}", headers=headers)
        assert r_del_missing.status_code == (404 if role in {"owner", "admin"} else 403)

    # Sales role cannot access /org or /org/invitations, and 403 denials are audited.
    denied_before = [e for e in auth_harness.repo.audit_logs if e.result == "denied"]
    assert role_clients["manager"][0].get("/api/v1/org/members").status_code == 200
    assert role_clients["manager"][0].get("/api/v1/org/invitations").status_code == 403
    denied_after = [e for e in auth_harness.repo.audit_logs if e.result == "denied"]
    assert len(denied_after) > len(denied_before)
    assert denied_after[-1].action == "authz.denied"
    assert denied_after[-1].diff_summary.get("required_permission") == "users:write"

    # Confirm org name ends valid and active.
    assert owner_c.get("/api/v1/org").json()["id"] == str(org_id)


def test_org_lifecycle_switching_privilege_escalation_and_last_owner_guards(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify org creation/switching, last-owner protection, escalation guards, and IDOR 404."""
    pw1 = f"org1-pw-{secrets.token_hex(8)}"
    pw2 = f"org2-pw-{secrets.token_hex(8)}"
    alice, csrf_a, _, org1_id = _register_and_login(
        auth_harness, email="alice-orgs@acme.example", password=pw1, org_name="Alpha Corp"
    )
    bob, csrf_b, _, org_other_id = _register_and_login(
        auth_harness, email="bob-orgs@other.example", password=pw2, org_name="Beta Corp"
    )

    # Cannot demote, suspend, or remove the sole active owner (409 Conflict).
    alice_members = alice.get("/api/v1/org/members").json()
    alice_member_id = alice_members[0]["id"]
    assert (
        alice.patch(
            f"/api/v1/org/members/{alice_member_id}",
            json={"role": "admin"},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 409
    )
    assert (
        alice.patch(
            f"/api/v1/org/members/{alice_member_id}",
            json={"status": "suspended"},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 409
    )
    assert (
        alice.delete(
            f"/api/v1/org/members/{alice_member_id}", headers=_csrf_headers(csrf_a)
        ).status_code
        == 409
    )

    # Alice creates a second organization and switches between Alpha Corp and Gamma Corp.
    org2_res = alice.post(
        "/api/v1/orgs",
        json={"name": "Gamma Corp", "industry": "automotive"},
        headers=_csrf_headers(csrf_a),
    )
    assert org2_res.status_code == 201
    org2_id = uuid.UUID(org2_res.json()["id"])
    assert len(alice.get("/api/v1/orgs").json()) == 2

    # Alice cannot switch into Bob's organization (404 zero existence leak).
    assert (
        alice.post(
            "/api/v1/auth/switch-org",
            json={"org_id": str(org_other_id)},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 404
    )

    # Valid org switch rotates session ID & CSRF token (S-06).
    old_sid = alice.cookies.get("__Host-convora_sid")
    sw = alice.post(
        "/api/v1/auth/switch-org",
        json={"org_id": str(org2_id)},
        headers=_csrf_headers(csrf_a),
    )
    assert sw.status_code == 200
    assert sw.json()["active_org_id"] == str(org2_id)
    assert alice.cookies.get("__Host-convora_sid") != old_sid
    csrf_a2 = sw.json()["csrf_token"]
    assert alice.get("/api/v1/org").json()["name"] == "Gamma Corp"

    # Switch back to Alpha Corp and invite an Admin + Sales rep.
    sw_back = alice.post(
        "/api/v1/auth/switch-org",
        json={"org_id": str(org1_id)},
        headers=_csrf_headers(csrf_a2),
    )
    assert sw_back.status_code == 200
    csrf_a = sw_back.json()["csrf_token"]

    admin_c, admin_csrf, _, _ = _invite_and_accept_as_new_user(
        auth_harness,
        owner_client=alice,
        owner_csrf=csrf_a,
        invitee_email="admin@acme.example",
        role="admin",
        password=f"adm-pw-{secrets.token_hex(8)}",
    )
    sales_c, _, _, _ = _invite_and_accept_as_new_user(
        auth_harness,
        owner_client=alice,
        owner_csrf=csrf_a,
        invitee_email="rep@acme.example",
        role="sales",
        password=f"rep-pw-{secrets.token_hex(8)}",
    )

    # Privilege escalation checks: admin cannot invite/promote/demote/remove owner or suspend org.
    assert (
        admin_c.post(
            "/api/v1/org/invitations",
            json={"email": "new-owner@acme.example", "role": "owner"},
            headers=_csrf_headers(admin_csrf),
        ).status_code
        == 403
    )
    members = alice.get("/api/v1/org/members").json()
    sales_member_id = next(m["id"] for m in members if m["email"] == "rep@acme.example")
    assert (
        admin_c.patch(
            f"/api/v1/org/members/{sales_member_id}",
            json={"role": "owner"},
            headers=_csrf_headers(admin_csrf),
        ).status_code
        == 403
    )
    assert (
        admin_c.patch(
            f"/api/v1/org/members/{alice_member_id}",
            json={"role": "manager"},
            headers=_csrf_headers(admin_csrf),
        ).status_code
        == 403
    )
    assert (
        admin_c.delete(
            f"/api/v1/org/members/{alice_member_id}",
            headers=_csrf_headers(admin_csrf),
        ).status_code
        == 403
    )
    assert (
        admin_c.put(
            "/api/v1/org",
            json={"status": "suspended"},
            headers=_csrf_headers(admin_csrf),
        ).status_code
        == 403
    )

    # Cross-org IDOR: Bob cannot read or mutate Alice's member or org (404 / 403).
    assert (
        bob.patch(
            f"/api/v1/org/members/{sales_member_id}",
            json={"role": "admin"},
            headers=_csrf_headers(csrf_b),
        ).status_code
        == 404
    )

    # Suspending a member immediately invalidates their active org session.
    assert sales_c.get("/api/v1/me").status_code == 200
    assert (
        alice.patch(
            f"/api/v1/org/members/{sales_member_id}",
            json={"status": "suspended"},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 200
    )
    assert sales_c.get("/api/v1/me").status_code == 401

    # Remove suspended member cleanly.
    assert (
        alice.delete(
            f"/api/v1/org/members/{sales_member_id}",
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 204
    )

    # Owner can suspend organization; org sessions detach cleanly.
    assert (
        alice.put(
            "/api/v1/org",
            json={"status": "suspended"},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 200
    )
    assert admin_c.get("/api/v1/me").status_code == 401


def test_invitations_single_use_expiry_reject_revoke_and_concurrency(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify hashed invite storage, duplicates, expiry, reject, revoke, hijacking, and race."""
    owner_pw = f"inv-owner-{secrets.token_hex(8)}"
    owner_c, owner_csrf, _, org_id = _register_and_login(
        auth_harness, email="inviter@acme.example", password=owner_pw, org_name="Invite Org"
    )
    other_pw = f"other-usr-{secrets.token_hex(8)}"
    other_c, other_csrf, _, _ = _register_and_login(
        auth_harness, email="stranger@other.example", password=other_pw, org_name="Stranger Org"
    )

    # Duplicate invite for existing org member rejected (409).
    assert (
        owner_c.post(
            "/api/v1/org/invitations",
            json={"email": "inviter@acme.example", "role": "admin"},
            headers=_csrf_headers(owner_csrf),
        ).status_code
        == 409
    )

    # Issue pending invite; raw token never stored in memory/DB.
    create_res = owner_c.post(
        "/api/v1/org/invitations",
        json={"email": "Target@Acme.Example", "role": "manager"},
        headers=_csrf_headers(owner_csrf),
    )
    assert create_res.status_code == 201
    inv_id = uuid.UUID(create_res.json()["id"])
    raw_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)
    stored = auth_harness.repo.invitations[inv_id]
    assert stored.token_hash == hash_token(raw_tok)
    assert stored.email == "target@acme.example"

    # Duplicate pending invite rejected (409).
    assert (
        owner_c.post(
            "/api/v1/org/invitations",
            json={"email": "target@acme.example", "role": "sales"},
            headers=_csrf_headers(owner_csrf),
        ).status_code
        == 409
    )

    # Active signed-in session without CSRF header fails Origin/CSRF guard (P3-3).
    no_csrf_acc = other_c.post(
        "/api/v1/invitations/accept",
        json={"token": raw_tok, "password": f"newpw-{secrets.token_hex(8)}"},
    )
    assert no_csrf_acc.status_code == 403
    assert "csrf-failed" in no_csrf_acc.json()["type"]
    no_csrf_rej = other_c.post("/api/v1/invitations/reject", json={"token": raw_tok})
    assert no_csrf_rej.status_code == 403
    assert "csrf-failed" in no_csrf_rej.json()["type"]

    # Signed-in unrelated user WITH CSRF still cannot hijack/reject someone else's invite (403).
    assert (
        other_c.post(
            "/api/v1/invitations/accept",
            json={"token": raw_tok, "password": f"newpw-{secrets.token_hex(8)}"},
            headers=_csrf_headers(other_csrf),
        ).status_code
        == 403
    )
    assert (
        other_c.post(
            "/api/v1/invitations/reject",
            json={"token": raw_tok},
            headers=_csrf_headers(other_csrf),
        ).status_code
        == 403
    )

    # Target user declines invitation; replay fails 400.
    assert auth_harness.new_client().post(
        "/api/v1/invitations/reject", json={"token": raw_tok}
    ).status_code == 204
    assert (
        auth_harness.new_client()
        .post("/api/v1/invitations/accept", json={"token": raw_tok, "password": "StrongPassword!1"})
        .status_code
        == 400
    )

    # Revoke test.
    rev_res = owner_c.post(
        "/api/v1/org/invitations",
        json={"email": "revoked@acme.example", "role": "analyst"},
        headers=_csrf_headers(owner_csrf),
    )
    assert rev_res.status_code == 201
    rev_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)
    assert (
        owner_c.delete(
            f"/api/v1/org/invitations/{rev_res.json()['id']}",
            headers=_csrf_headers(owner_csrf),
        ).status_code
        == 204
    )
    assert (
        auth_harness.new_client()
        .post("/api/v1/invitations/accept", json={"token": rev_tok, "password": "StrongPassword!2"})
        .status_code
        == 400
    )

    # Expiry check: expired token rejected, re-inviting succeeds cleanly.
    exp_res = owner_c.post(
        "/api/v1/org/invitations",
        json={"email": "exp@acme.example", "role": "support"},
        headers=_csrf_headers(owner_csrf),
    )
    assert exp_res.status_code == 201
    exp_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)
    auth_harness.org_repo.expire_all_invitations()
    assert (
        auth_harness.new_client()
        .post("/api/v1/invitations/accept", json={"token": exp_tok, "password": "StrongPassword!3"})
        .status_code
        == 400
    )

    # Existing verified account invited to another org requires password or matching session.
    ext_pw = f"ext-user-{secrets.token_hex(8)}"
    ext_c, ext_csrf, _, _ = _register_and_login(
        auth_harness, email="existing@partner.example", password=ext_pw, org_name="Partner Org"
    )
    inv_ext = owner_c.post(
        "/api/v1/org/invitations",
        json={"email": "existing@partner.example", "role": "analyst"},
        headers=_csrf_headers(owner_csrf),
    )
    assert inv_ext.status_code == 201
    ext_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)

    # Wrong password rejected (401) without consuming invite; signed-in matching account succeeds.
    assert (
        auth_harness.new_client()
        .post("/api/v1/invitations/accept", json={"token": ext_tok, "password": "WrongPassword!99"})
        .status_code
        == 401
    )
    acc_ext = ext_c.post(
        "/api/v1/invitations/accept",
        json={"token": ext_tok},
        headers=_csrf_headers(ext_csrf),
    )
    assert acc_ext.status_code == 200
    assert acc_ext.json()["active_org_id"] == str(org_id)
    assert acc_ext.json()["role"] == "analyst"

    # Concurrent acceptance race allows strictly one winner.
    race_res = owner_c.post(
        "/api/v1/org/invitations",
        json={"email": "race-invite@acme.example", "role": "read_only"},
        headers=_csrf_headers(owner_csrf),
    )
    assert race_res.status_code == 201
    race_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)

    async def _run_race() -> list[bool]:
        async def _claim() -> bool:
            inv_row = await auth_harness.org_repo.lookup_invitation_by_token_hash(
                hash_token(race_tok)
            )
            assert inv_row is not None
            return await auth_harness.org_repo.claim_invitation_acceptance(
                org_id=inv_row.org_id,
                token_hash=inv_row.token_hash,
                user_id=uuid.uuid4(),
                role_id=inv_row.role_id,
                invited_by=inv_row.invited_by,
                now=inv_row.expires_at.replace(year=2020),
            )

        return list(await asyncio.gather(_claim(), _claim()))

    # Direct claim with future timestamp from creation guarantees 1 winner, 1 loser.
    async def _run_valid_race() -> list[bool]:
        async def _claim() -> bool:
            inv_row = await auth_harness.org_repo.lookup_invitation_by_token_hash(
                hash_token(race_tok)
            )
            assert inv_row is not None
            return await auth_harness.org_repo.claim_invitation_acceptance(
                org_id=inv_row.org_id,
                token_hash=inv_row.token_hash,
                user_id=uuid.uuid4(),
                role_id=inv_row.role_id,
                invited_by=inv_row.invited_by,
                now=inv_row.created_at,
            )

        return list(await asyncio.gather(_claim(), _claim()))

    assert sorted(asyncio.run(_run_valid_race())) == [False, True]
    _ = asyncio.run(_run_race())


def test_invitation_model_and_migration_0004_offline_ddl() -> None:
    """Verify Invitation ORM metadata and Alembic offline upgrade/downgrade SQL for 0004."""
    assert "invitations" in Base.metadata.tables
    assert Invitation.__tablename__ == "invitations"

    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()

    for fragment in (
        "CREATE TABLE invitations",
        "uq_invitations_org_email_pending",
        "convora_lookup_invitation_org",
        "convora_list_user_organizations",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE invitations TO convora_app",
    ):
        assert fragment in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(cfg_down, "0004_org_invitations:0003_auth_rate_limits", sql=True)
    ddl_down = buf_down.getvalue()
    assert "DROP TABLE invitations" in ddl_down


def test_invitation_sandbox_restriction_returns_503_without_sending(
    auth_harness: AuthTestHarness,
) -> None:
    """When Resend sandbox rejects an external invitee, API returns honest 503 with no invite."""
    from app.auth.email import EmailSandboxRestrictedError

    owner_c, owner_csrf, _, _ = _register_and_login(
        auth_harness,
        email="sandbox-inviter@acme.example",
        password=f"inv-sandbox-{secrets.token_hex(8)}",
        org_name="Sandbox Invite Org",
    )

    async def _sandbox_fail_invite(**_kwargs: object) -> None:
        raise EmailSandboxRestrictedError("HTTPS email API returned status 403 (validation_error).")

    orig_invite = auth_harness.email_sink.send_invitation_email
    auth_harness.email_sink.send_invitation_email = _sandbox_fail_invite  # type: ignore[method-assign]
    try:
        res = owner_c.post(
            "/api/v1/org/invitations",
            json={"email": "external-rep@other.example", "role": "sales"},
            headers=_csrf_headers(owner_csrf),
        )
        assert res.status_code == 503
        body = res.json()
        assert "email-sandbox-restricted" in body["type"]
        assert "no invitation was created or sent" in body["detail"].lower()
        assert "403" not in body["detail"]
        assert len(auth_harness.email_sink.invitation_outbox) == 0
    finally:
        auth_harness.email_sink.send_invitation_email = orig_invite  # type: ignore[method-assign]
