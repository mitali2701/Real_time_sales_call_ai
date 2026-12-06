"""Live PostgreSQL 16 integration tests for CNV-013 append-only audit logs & RLS."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth.email import ConsoleEmailSink
from app.auth.repository import AuditEventInput
from app.auth.security import PasswordService
from app.config import Settings
from app.core.audit import AuditService, SqlAuditRepository
from app.core.db import (
    create_async_db_engine,
    create_session_factory,
    session_scope,
    set_tenant_context,
)
from app.core.models import Organization
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-013 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv013_postgres_append_only_sanitized_audit_and_api() -> None:
    """Verify PostgreSQL append-only audit_logs privileges, RLS filtering, and GET /audit-logs."""
    dsn = _get_migration_dsn()
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)

    hooked: set[int] = set()

    async def _convora_db(request: Request) -> AsyncIterator[AsyncSession]:
        engine = cast(AsyncEngine, request.app.state.db_engine)
        if id(engine.sync_engine) not in hooked:
            hooked.add(id(engine.sync_engine))
            _hook_convora_role(engine)
        factory = cast(async_sessionmaker[AsyncSession], request.app.state.db_session_factory)
        async with session_scope(factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_db
    pid = os.getpid()
    email = f"pg-audit-{pid}@convora.example"
    password = f"pg-audit-{secrets.token_hex(10)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": password, "organization_name": "PG Audit Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            headers={"X-Request-ID": "pg-login-req-1"},
        )
        assert login.status_code == 200
        org_id = uuid.UUID(login.json()["active_org_id"])
        user_id = uuid.UUID(login.json()["user_id"])

        res = client.get("/api/v1/audit-logs", params={"limit": 10})
        assert res.status_code == 200
        items = res.json()["items"]
        assert any(
            i["action"] == "auth.login" and i["request_id"] == "pg-login-req-1" for i in items
        )
        sample_id = items[0]["id"]

        # Trigger 403 tenant tamper and confirm durable audit row survives in Postgres
        tamper_req_id = f"pg-audit-tamper-{pid}"
        assert (
            client.get(
                "/api/v1/audit-logs",
                headers={"X-Org-Id": str(uuid.uuid4()), "X-Request-ID": tamper_req_id},
            ).status_code
            == 403
        )
        denied_page = client.get("/api/v1/audit-logs", params={"result": "denied"}).json()["items"]
        assert any(
            i["action"] == "tenant.tamper" and i["request_id"] == tamper_req_id for i in denied_page
        )

    # Record sanitized events, verify SAVEPOINT preserves outer tx on error, and append-only.
    async def _verify_append_only() -> None:
        engine = create_async_db_engine(dsn, app_env="test")
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        svc = AuditService(settings=settings)
        try:
            async with session_scope(factory) as s:
                repo = SqlAuditRepository(s)
                # Prior uncommitted write in outer tx must survive non-critical audit error.
                probe_org = Organization(name=f"Savepoint Probe {pid}", industry="general")
                s.add(probe_org)
                await s.flush()
                swallowed = await svc.record(
                    repo,
                    AuditEventInput(
                        org_id=uuid.uuid4(),
                        actor_user_id=user_id,
                        action="diagnostic.non_critical",
                        target_type="system",
                        target_id="sp",
                        result="success",
                        request_id="pg-sp-req-1",
                        ip_hash=None,
                    ),
                    critical=False,
                )
                assert swallowed is None
                # Outer transaction still holds probe_org cleanly!
                assert probe_org in s
                await s.rollback()

            async with session_scope(factory) as s:
                repo = SqlAuditRepository(s)
                new_id = await svc.record_consent_event(
                    repo,
                    org_id=org_id,
                    actor_user_id=user_id,
                    consent_id="c-pg-1",
                    granted=True,
                    consent_type="recording",
                    request_id="pg-consent-req-1",
                )
                assert new_id is not None

            with pytest.raises(DBAPIError):
                async with session_scope(factory) as s:
                    await set_tenant_context(s, org_id)
                    await s.execute(
                        text("UPDATE audit_logs SET action = 'tampered' WHERE id = :id"),
                        {"id": sample_id},
                    )

            with pytest.raises(DBAPIError):
                async with session_scope(factory) as s:
                    await set_tenant_context(s, org_id)
                    await s.execute(
                        text("DELETE FROM audit_logs WHERE id = :id"),
                        {"id": sample_id},
                    )
        finally:
            await engine.dispose()

    asyncio.run(_verify_append_only())
