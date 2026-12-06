"""Live PostgreSQL 16 integration tests for CNV-011 orgs, invitations, switch-org, and RBAC."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService, hash_token
from app.config import Settings
from app.core.db import (
    create_async_db_engine,
    create_session_factory,
    session_scope,
    set_tenant_context,
)
from app.deps import get_db_session
from app.main import create_app
from app.orgs.repository import SqlOrgRepository


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-011 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv011_postgres_orgs_invitations_switch_and_rbac() -> None:
    """Exercise CNV-011 end-to-end against PostgreSQL 16 + convora_app NOBYPASSRLS."""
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
    owner_email = f"pg-org-owner-{pid}@convora.example"
    member_email = f"pg-org-member-{pid}@convora.example"
    owner_pw = f"pg-owner-{secrets.token_hex(10)}"
    member_pw = f"pg-member-{secrets.token_hex(10)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": owner_email, "password": owner_pw, "organization_name": "PG Org 1"},
            ).status_code
            == 202
        )
        v_tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": v_tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": owner_email, "password": owner_pw})
        assert login.status_code == 200
        owner_csrf = login.json()["csrf_token"]
        headers = {"X-CSRF-Token": owner_csrf, "Origin": "https://testserver"}

        # Create second org & verify list + switch-org under convora_app RLS
        org2 = client.post(
            "/api/v1/orgs",
            json={"name": "PG Org 2", "industry": "retail"},
            headers=headers,
        )
        assert org2.status_code == 201
        org2_id = org2.json()["id"]
        assert len(client.get("/api/v1/orgs").json()) == 2

        sw = client.post("/api/v1/auth/switch-org", json={"org_id": org2_id}, headers=headers)
        assert sw.status_code == 200
        owner_csrf = sw.json()["csrf_token"]
        headers = {"X-CSRF-Token": owner_csrf, "Origin": "https://testserver"}

        # Invite member into PG Org 2 and accept invite
        inv = client.post(
            "/api/v1/org/invitations",
            json={"email": member_email, "role": "sales"},
            headers=headers,
        )
        assert inv.status_code == 201
        raw_inv = parse_qs(urlparse(sink.invitation_outbox[-1].invitation_url).query)["token"][0]
        owner_sid = client.cookies["__Host-convora_sid"]

        client.cookies.clear()
        acc = client.post(
            "/api/v1/invitations/accept",
            json={"token": raw_inv, "password": member_pw},
        )
        assert acc.status_code == 200
        assert acc.json()["role"] == "sales"
        member_sid = acc.cookies["__Host-convora_sid"]

        # Sales role denied org:read and users:write; durable authz.denied row committed under RLS
        denied_req_id = f"pg-denied-{pid}"
        assert (
            client.get("/api/v1/org", headers={"X-Request-ID": denied_req_id}).status_code == 403
        )
        assert client.get("/api/v1/org/invitations").status_code == 403
        client.cookies.clear()
        client.cookies.set("__Host-convora_sid", owner_sid)
        members = client.get("/api/v1/org/members").json()
        target_mid = next(m["id"] for m in members if m["email"] == member_email)
        assert (
            client.patch(
                f"/api/v1/org/members/{target_mid}",
                json={"role": "manager"},
                headers=headers,
            ).status_code
            == 200
        )
        assert (
            client.delete(
                f"/api/v1/org/members/{target_mid}",
                headers=headers,
            ).status_code
            == 204
        )
        client.cookies.clear()
        client.cookies.set("__Host-convora_sid", member_sid)
        assert client.get("/api/v1/me").status_code == 401

    # Concurrent Postgres invitation claim race test
    async def _verify_pg_invite_race() -> None:
        engine = create_async_db_engine(dsn, app_env="test")
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        try:
            async with session_scope(factory) as s:
                await set_tenant_context(s, uuid.UUID(org2_id))
                denied_row = (
                    await s.execute(
                        text(
                            "SELECT action, result FROM audit_logs "
                            "WHERE request_id = :req_id LIMIT 1"
                        ),
                        {"req_id": denied_req_id},
                    )
                ).one_or_none()
                assert denied_row == ("authz.denied", "denied")

                repo = SqlOrgRepository(s)
                race_tok = secrets.token_urlsafe(32)
                inv_rec = await repo.create_invitation(
                    org_id=uuid.UUID(org2_id),
                    email=f"pg-race-{pid}@convora.example",
                    role_name="analyst",
                    token_hash=hash_token(race_tok),
                    invited_by=uuid.UUID(login.json()["user_id"]),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                )
                uid_a = await repo.create_verified_user(
                    email=f"pg-race-{pid}@convora.example",
                    password_hash=f"test-hash-{pid}",
                    now=inv_rec.created_at,
                )
                await repo.commit()

            async def _claim() -> bool:
                async with session_scope(factory) as s:
                    repo = SqlOrgRepository(s)
                    found = await repo.lookup_invitation_by_token_hash(hash_token(race_tok))
                    assert found is not None
                    ok = await repo.claim_invitation_acceptance(
                        org_id=found.org_id,
                        token_hash=found.token_hash,
                        user_id=uid_a,
                        role_id=found.role_id,
                        invited_by=found.invited_by,
                        now=found.created_at,
                    )
                    await repo.commit()
                    return ok

            outcomes = await asyncio.gather(_claim(), _claim())
            assert sorted(outcomes) == [False, True]
        finally:
            await engine.dispose()

    asyncio.run(_verify_pg_invite_race())
