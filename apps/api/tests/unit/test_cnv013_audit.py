"""CNV-013 AC-17 unit & API tests for AuditService, PII/secret redaction, fail-closed, and RBAC."""

from __future__ import annotations

import asyncio
import io
import secrets
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.auth.repository import AuditEventInput
from app.core.audit import (
    AuditRecord,
    AuditResult,
    AuditService,
    AuditWriteError,
    SqlAuditRepository,
    sanitize_audit_diff,
)
from tests.auth.conftest import AuthTestHarness


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    c = harness.new_client()
    assert (
        c.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "organization_name": org_name},
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert c.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    res = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    body = res.json()
    return c, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def test_ac17_sanitize_audit_diff_strips_secrets_tokens_content_and_pii() -> None:
    """Sensitive keys, raw transcripts, emails, Bearer headers, and JWTs are redacted cleanly."""
    fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sigvalue123"
    dirty = {
        "role": "manager",
        "old_role": "sales",
        "password": "my-secret-password",
        "access_token": "tok-12345",
        "transcript": "Customer shared SSN 123-45-6789",
        "prompt": "Summarize call",
        "email": "alice@acme.example",
        "note": f"Caller john.doe@acme.example used Bearer xyz987 and {fake_jwt}",
        "email_verified": True,
        "mfa_enabled": False,
        "token_count": 3,
        "body": "should be redacted",
        "nested": {"api_key": "sk_live_secret", "safe_flag": True},
        "deep": {"a": {"b": {"c": {"d": {"e": "too-deep"}}}}},
    }
    clean = sanitize_audit_diff(dirty)
    assert clean["role"] == "manager"
    assert clean["old_role"] == "sales"
    assert clean["password"] == "[REDACTED]"
    assert clean["access_token"] == "[REDACTED]"
    assert clean["transcript"] == "[REDACTED]"
    assert clean["prompt"] == "[REDACTED]"
    assert clean["email"] == "[REDACTED]"
    assert clean["body"] == "[REDACTED]"
    assert clean["email_verified"] is True
    assert clean["mfa_enabled"] is False
    assert clean["token_count"] == 3
    assert clean["nested"]["api_key"] == "[REDACTED]"
    assert clean["nested"]["safe_flag"] is True
    assert "john.doe@acme.example" not in clean["note"]
    assert "xyz987" not in clean["note"]
    assert fake_jwt not in clean["note"]
    assert clean["deep"]["a"]["b"]["c"] == "[TRUNCATED]"


def test_ac17_audit_service_event_categories_and_fail_closed(
    auth_harness: AuthTestHarness,
) -> None:
    """Cover auth, role, consent, delete, export, AI tool events + fail-closed write error."""
    svc = AuditService(settings=auth_harness.settings)
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()

    async def _record_all() -> None:
        await svc.record_role_change(
            auth_harness.audit_repo,
            org_id=org_id,
            actor_user_id=actor_id,
            member_id=str(uuid.uuid4()),
            old_role="sales",
            new_role="manager",
            request_id="req-role-1",
            client_ip="198.51.100.10",
        )
        await svc.record_consent_event(
            auth_harness.audit_repo,
            org_id=org_id,
            actor_user_id=actor_id,
            consent_id=str(uuid.uuid4()),
            granted=True,
            consent_type="call_recording",
            request_id="req-consent-1",
        )
        await svc.record_deletion_event(
            auth_harness.audit_repo,
            org_id=org_id,
            actor_user_id=actor_id,
            resource_type="conversation",
            resource_id=str(uuid.uuid4()),
            request_id="req-del-1",
            reason="gdpr_erasure",
        )
        await svc.record_export_event(
            auth_harness.audit_repo,
            org_id=org_id,
            actor_user_id=actor_id,
            export_kind="analytics",
            export_format="csv",
            record_count=42,
            request_id="req-exp-1",
        )
        await svc.record_ai_tool_call(
            auth_harness.audit_repo,
            org_id=org_id,
            actor_user_id=actor_id,
            tool_name="crm.upsert_note",
            result="denied",
            policy_rule="read_only_guard",
            latency_ms=14,
            request_id="req-ai-1",
        )

    asyncio.run(_record_all())
    actions = {ev.action: ev for ev in auth_harness.repo.audit_logs}
    assert {
        "role.assigned",
        "consent.recorded",
        "conversation.deleted",
        "analytics.exported",
        "ai.tool_call",
    }.issubset(actions)
    assert actions["role.assigned"].ip_hash is not None
    assert actions["role.assigned"].ip_hash != "198.51.100.10"
    assert actions["ai.tool_call"].diff_summary == {
        "tool_name": "crm.upsert_note",
        "policy_rule": "read_only_guard",
        "latency_ms": 14,
    }

    @dataclass
    class _FailingAuditRepo:
        async def append_event(self, event: AuditEventInput) -> int:
            raise RuntimeError("database read-only")

        async def list_events(
            self,
            *,
            org_id: uuid.UUID,
            action: str | None = None,
            result: AuditResult | None = None,
            actor_user_id: uuid.UUID | None = None,
            before_id: int | None = None,
            limit: int = 50,
        ) -> tuple[list[AuditRecord], int | None]:
            return [], None

        async def commit(self) -> None:
            return None

    bad_repo = _FailingAuditRepo()
    # Security-critical writes fail closed with AuditWriteError (503).
    with pytest.raises(AuditWriteError) as exc_info:
        asyncio.run(
            svc.record_role_change(
                bad_repo,
                org_id=org_id,
                actor_user_id=actor_id,
                member_id="m1",
                old_role="sales",
                new_role="admin",
                request_id="req-fail-1",
            )
        )
    assert exc_info.value.status == 503

    # Explicit non-critical diagnostic event swallows storage error without raising.
    res = asyncio.run(
        svc.record(
            bad_repo,
            AuditEventInput(
                org_id=org_id,
                actor_user_id=actor_id,
                action="diagnostic.ping",
                target_type="system",
                target_id="health",
                result="success",
                request_id="req-diag-1",
                ip_hash=None,
            ),
            critical=False,
        )
    )
    assert res is None

    # Savepoint test: non-critical SqlAuditRepository failure must NOT call outer session.rollback()
    class _FakeSavepoint:
        def __init__(self) -> None:
            self.rolled_back = False

        async def __aenter__(self) -> _FakeSavepoint:
            return self

        async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
            if exc_type is not None:
                self.rolled_back = True
            return False

    sp_ref: list[_FakeSavepoint] = []

    class _SavepointOnlySession:
        def __init__(self) -> None:
            self.outer_rollbacks = 0

        def begin_nested(self) -> _FakeSavepoint:
            sp = _FakeSavepoint()
            sp_ref.append(sp)
            return sp

        async def execute(self, *_args: object, **_kwargs: object) -> object:
            raise SQLAlchemyError("simulated audit failure")

        async def rollback(self) -> None:
            self.outer_rollbacks += 1

        async def commit(self) -> None:
            return None

    fake_sess = _SavepointOnlySession()
    sql_repo = SqlAuditRepository(fake_sess)  # type: ignore[arg-type]
    non_critical_res = asyncio.run(
        svc.record(
            sql_repo,
            AuditEventInput(
                org_id=None,
                actor_user_id=actor_id,
                action="diagnostic.ping",
                target_type="system",
                target_id="savepoint-test",
                result="success",
                request_id="req-sp-1",
                ip_hash=None,
            ),
            critical=False,
        )
    )
    assert non_critical_res is None
    assert fake_sess.outer_rollbacks == 0
    assert sp_ref and sp_ref[0].rolled_back is True


def test_ac17_audit_logs_http_endpoint_rbac_pagination_and_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """GET /api/v1/audit-logs enforces audit:read RBAC, isolation, paging, request IDs."""
    owner_a, csrf_a, uid_a, org_a = _register_and_login(
        auth_harness,
        email="audit-owner-a@acme.example",
        password=f"audit-a-{secrets.token_hex(8)}",
        org_name="Audit Org A",
    )
    owner_b, csrf_b, _, org_b = _register_and_login(
        auth_harness,
        email="audit-owner-b@beta.example",
        password=f"audit-b-{secrets.token_hex(8)}",
        org_name="Audit Org B",
    )

    # Trigger traceable org update + invite in Org A with explicit X-Request-ID
    r_upd = owner_a.put(
        "/api/v1/org",
        json={"industry": "saas"},
        headers={**_csrf(csrf_a), "X-Request-ID": "trace-cnv013-update"},
    )
    assert r_upd.status_code == 200
    inv = owner_a.post(
        "/api/v1/org/invitations",
        json={"email": "sales-audit@acme.example", "role": "sales"},
        headers=_csrf(csrf_a),
    )
    assert inv.status_code == 201
    inv_url = auth_harness.email_sink.invitation_outbox[-1].invitation_url
    inv_tok = parse_qs(urlparse(inv_url).query)["token"][0]
    sales_client = auth_harness.new_client()
    assert (
        sales_client.post(
            "/api/v1/invitations/accept",
            json={"token": inv_tok, "password": f"sales-{secrets.token_hex(8)}"},
        ).status_code
        == 200
    )

    # Sales lacks audit:read -> 403, and denial is durably audited.
    assert sales_client.get("/api/v1/audit-logs").status_code == 403
    assert auth_harness.new_client().get("/api/v1/audit-logs").status_code == 401
    denied_logs = owner_a.get("/api/v1/audit-logs", params={"result": "denied"}).json()["items"]
    assert any(item["action"] == "authz.denied" for item in denied_logs)

    # Owner A reads paginated audit logs with zero secrets/emails/passwords in details
    p1 = owner_a.get("/api/v1/audit-logs", params={"limit": 2})
    assert p1.status_code == 200
    body1 = p1.json()
    assert len(body1["items"]) == 2
    assert body1["next_cursor"] is not None
    p2 = owner_a.get("/api/v1/audit-logs", params={"limit": 2, "before_id": body1["next_cursor"]})
    assert p2.status_code == 200
    all_items = body1["items"] + p2.json()["items"]
    assert all(item["org_id"] == str(org_a) for item in all_items)
    assert all(item["request_id"] for item in all_items)

    # Filtering by exact action locates traced request ID
    upd_page = owner_a.get("/api/v1/audit-logs", params={"action": "org.updated"})
    assert upd_page.status_code == 200
    assert upd_page.json()["items"][0]["request_id"] == "trace-cnv013-update"
    assert upd_page.json()["items"][0]["actor_user_id"] == str(uid_a)

    # Cross-tenant isolation: Org B cannot see Org A logs and forged X-Org-Id rejected 403
    assert owner_b.get("/api/v1/audit-logs", headers={"X-Org-Id": str(org_a)}).status_code == 403
    b_logs = owner_b.get("/api/v1/audit-logs", headers=_csrf(csrf_b))
    assert b_logs.status_code == 200
    assert all(item["org_id"] == str(org_b) for item in b_logs.json()["items"])


def test_ac17_migration_0006_audit_append_only_offline_ddl() -> None:
    """Verify migration 0006 revokes UPDATE/DELETE and installs append-only trigger cleanly."""
    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()
    assert "REVOKE UPDATE, DELETE ON TABLE audit_logs FROM convora_app" in ddl_up
    assert "trg_audit_logs_append_only" in ddl_up
    assert "convora_prevent_audit_mutation" in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(cfg_down, "0006_audit_append_only:0005_tenant_rls_policies", sql=True)
    ddl_down = buf_down.getvalue()
    assert "DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs" in ddl_down
    assert "DROP FUNCTION IF EXISTS convora_prevent_audit_mutation()" in ddl_down
