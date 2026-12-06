"""CNV-012 tests for tenant context, RLS catalogue, text() SQL ban, IDOR, and tampering."""

from __future__ import annotations

import asyncio
import io
import secrets
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import Base
from app.core.models import Invitation, OrganizationMembership, Session
from app.core.tenancy import (
    TENANT_TABLE_NAMES,
    TenantContext,
    TenantContextError,
    TenantScopedRepository,
    find_raw_tenant_text_queries,
    tenant_session_scope,
    tenant_tables_missing_rls,
)
from tests.auth.conftest import AuthTestHarness


def _csrf_headers(csrf_token: str, **extra: str) -> dict[str, str]:
    headers = {"X-CSRF-Token": csrf_token, "Origin": "https://testserver"}
    headers.update(extra)
    return headers


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "organization_name": org_name},
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    return (
        client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(body["active_org_id"]),
    )


def test_b10_catalogue_covers_all_metadata_tenant_tables_and_offline_ddl() -> None:
    """Every ORM table carrying org_id is catalogued and migration 0005 enforces RLS."""
    assert tenant_tables_missing_rls(Base.metadata) == []
    assert {"organization_memberships", "invitations", "audit_logs"}.issubset(TENANT_TABLE_NAMES)

    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()

    for fragment in (
        "ALTER TABLE invitations ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE invitations FORCE ROW LEVEL SECURITY",
        "CREATE POLICY tenant_isolation ON invitations",
        "convora_current_tenant_org_id",
        "GRANT EXECUTE ON FUNCTION convora_current_tenant_org_id() TO convora_app",
    ):
        assert fragment in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(cfg_down, "0005_tenant_rls_policies:0004_org_invitations", sql=True)
    ddl_down = buf_down.getvalue()
    assert "DROP POLICY IF EXISTS tenant_isolation ON invitations" in ddl_down
    assert "ALTER TABLE IF EXISTS invitations DISABLE ROW LEVEL SECURITY" in ddl_down


def test_raw_tenant_text_sql_lint_rule(tmp_path: Path) -> None:
    """Static AST rule passes on app code and flags raw/dynamic text() SQL against tenant tables."""
    app_dir = Path(__file__).resolve().parents[2] / "app"
    assert find_raw_tenant_text_queries(app_dir) == []

    bad_pkg = tmp_path / "app" / "feature"
    bad_pkg.mkdir(parents=True)
    (bad_pkg / "bad_repo.py").write_text(
        "\n".join(
            [
                "from sqlalchemy import text",
                "def bad_static():",
                '    return text("SELECT * FROM invitations WHERE org_id = :org_id")',
                "def bad_kw():",
                '    return text(text="SELECT * FROM audit_logs")',
                "def bad_concat():",
                '    return text("SELECT * FROM " + "organization_memberships")',
                "def bad_driver(conn):",
                '    return conn.exec_driver_sql("DELETE FROM invitations")',
                "def bad_dynamic(tbl: str):",
                '    return text(f"SELECT * FROM {tbl}")',
                "def safe_global():",
                '    return text("SELECT 1")',
                "def safe_definer():",
                '    return text("SELECT convora_lookup_invitation_org(CAST(:h AS varchar))")',
            ]
        ),
        encoding="utf-8",
    )
    evil_pkg = tmp_path / "app" / "evil"
    evil_pkg.mkdir(parents=True)
    (evil_pkg / "db.py").write_text(
        'from sqlalchemy import text\nQ = text("SELECT * FROM invitations")\n',
        encoding="utf-8",
    )

    findings = find_raw_tenant_text_queries(tmp_path / "app")
    assert len(findings) == 6
    assert any("invitations" in item for item in findings)
    assert any("exec_driver_sql()" in item for item in findings)
    assert any("evil/db.py" in item for item in findings)
    assert any("dynamic text()" in item for item in findings)


def test_b10_tenant_scoped_repository_enforcement() -> None:
    """TenantScopedRepository and tenant_session_scope fail closed on missing or cross-org IDs."""

    class _FakeSession:
        def __init__(self) -> None:
            self.executed: list[tuple[object, object]] = []
            self.added: list[object] = []

        async def execute(self, stmt: object, params: object = None) -> None:
            self.executed.append((stmt, params))

        def add(self, obj: object) -> None:
            self.added.append(obj)

        async def flush(self) -> None:
            return None

    org_a = uuid.uuid4()
    org_b = uuid.uuid4()

    with pytest.raises(TenantContextError):
        TenantScopedRepository(_FakeSession(), None)  # type: ignore[arg-type]

    repo = TenantScopedRepository[Invitation](_FakeSession(), org_a)  # type: ignore[arg-type]
    scoped = repo.scope_query(Invitation, select(Invitation))
    compiled = str(scoped)
    assert "invitations.org_id =" in compiled

    with pytest.raises(TenantContextError):
        asyncio.run(repo.add_scoped(SimpleNamespace(org_id=org_b)))  # type: ignore[arg-type]

    fake_sess = repo.session
    ok_item = SimpleNamespace(org_id=org_a)
    asyncio.run(repo.add_scoped(ok_item))  # type: ignore[arg-type]
    assert ok_item in fake_sess.added  # type: ignore[attr-defined]
    assert len(fake_sess.executed) == 1  # type: ignore[attr-defined]

    async def _bad_scope() -> None:
        async with tenant_session_scope(None, None):  # type: ignore[arg-type]
            pass

    with pytest.raises(TenantContextError):
        asyncio.run(_bad_scope())

    # Model without org_id rejected by scope_query
    with pytest.raises(TenantContextError):
        repo.scope_query(Session, select(OrganizationMembership))  # type: ignore[arg-type]

    ctx = TenantContext(org_id=org_a, user_id=uuid.uuid4(), role="owner")
    assert ctx.source == "session"


def test_b11_b12_b13_http_idor_header_tampering_and_revoked_membership(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify HTTP IDOR, header/query org tampering, and revoked membership checks."""
    client_a, csrf_a, uid_a, org_a = _register_and_login(
        auth_harness,
        email="tenant-a@acme.example",
        password=f"ta-pw-{secrets.token_hex(8)}",
        org_name="Tenant A",
    )
    client_b, csrf_b, uid_b, org_b = _register_and_login(
        auth_harness,
        email="tenant-b@beta.example",
        password=f"tb-pw-{secrets.token_hex(8)}",
        org_name="Tenant B",
    )

    # Seed an extra member + invitation in Tenant B
    inv_b = client_b.post(
        "/api/v1/org/invitations",
        json={"email": "invitee-b@beta.example", "role": "analyst"},
        headers=_csrf_headers(csrf_b),
    )
    assert inv_b.status_code == 201
    inv_b_id = inv_b.json()["id"]
    members_b = client_b.get("/api/v1/org/members").json()
    member_b_id = members_b[0]["id"]

    # B-11: Cross-tenant IDOR attempts from Tenant A to Tenant B resources all fail.
    assert (
        client_a.patch(
            f"/api/v1/org/members/{member_b_id}",
            json={"role": "read_only"},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 404
    )
    assert (
        client_a.delete(
            f"/api/v1/org/members/{member_b_id}",
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 404
    )
    assert (
        client_a.delete(
            f"/api/v1/org/invitations/{inv_b_id}",
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 404
    )
    assert (
        client_a.post(
            "/api/v1/auth/switch-org",
            json={"org_id": str(org_b)},
            headers=_csrf_headers(csrf_a),
        ).status_code
        == 404
    )

    # Tenant A listing contains zero Tenant B records.
    assert client_a.get("/api/v1/org").json()["id"] == str(org_a)
    assert [m["user_id"] for m in client_a.get("/api/v1/org/members").json()] == [str(uid_a)]
    assert client_a.get("/api/v1/org/invitations").json() == []
    assert uid_b != uid_a

    # B-12: Client-supplied X-Org-Id / X-Tenant-Id / ?org_id= cannot override active session tenant
    # on either RBAC routes or user-session routes, and tamper attempts emit tenant.tamper audits.
    tamper_before = len([e for e in auth_harness.repo.audit_logs if e.action == "tenant.tamper"])
    for path in ("/api/v1/me", "/api/v1/orgs", "/api/v1/org", "/api/v1/org/members"):
        r_hdr1 = client_a.get(path, headers={"X-Org-Id": str(org_b)})
        assert r_hdr1.status_code == 403
        assert "tenant-context-invalid" in r_hdr1.json()["type"]

        r_hdr2 = client_a.get(path, headers={"X-Tenant-Id": str(org_b)})
        assert r_hdr2.status_code == 403

        r_qry = client_a.get(path, params={"org_id": str(org_b)})
        assert r_qry.status_code == 403
    tamper_events = [e for e in auth_harness.repo.audit_logs if e.action == "tenant.tamper"]
    assert len(tamper_events) == tamper_before + 12
    assert all(e.result == "denied" and e.actor_user_id == uid_a for e in tamper_events[-12:])

    # Matching X-Org-Id header passes cleanly and strictly stays within Org A.
    r_match = client_a.get("/api/v1/org", headers={"X-Org-Id": str(org_a)})
    assert r_match.status_code == 200
    assert r_match.json()["id"] == str(org_a)

    # Unauthenticated request carrying forged X-Org-Id still fails 401.
    anon = auth_harness.new_client()
    assert anon.get("/api/v1/org", headers={"X-Org-Id": str(org_b)}).status_code == 401

    # B-13: Revoking membership or suspending org immediately denies tenant routes.
    for idx, m in enumerate(auth_harness.repo.memberships):
        if m.org_id == org_a and m.user_id == uid_a:
            auth_harness.repo.memberships[idx] = replace(m, status="suspended")
    assert client_a.get("/api/v1/org").status_code in {401, 403}

    # Suspend org B -> Tenant B calls rejected immediately.
    auth_harness.repo.orgs[org_b] = replace(auth_harness.repo.orgs[org_b], status="suspended")
    assert client_b.get("/api/v1/org/members").status_code in {401, 403}
