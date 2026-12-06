"""Live PostgreSQL + RLS end-to-end integration tests for CNV-009 (run in ci-api)."""

from __future__ import annotations

import asyncio
import os
import secrets
from collections.abc import AsyncIterator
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
    clear_tenant_context,
    create_async_db_engine,
    create_session_factory,
    session_scope,
)
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL auth test.")
    return dsn


def test_cnv009_postgres_rls_end_to_end_auth_lifecycle() -> None:
    """Exercise register, verify, login, /me, CSRF, and logout via live convora_app role."""
    migration_dsn = _get_migration_dsn()

    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=migration_dsn,
        secret_key=secrets.token_hex(32),
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)

    hooked_engines: set[int] = set()

    async def _convora_app_db_session(request: Request) -> AsyncIterator[AsyncSession]:
        engine = cast(AsyncEngine, request.app.state.db_engine)
        if id(engine.sync_engine) not in hooked_engines:
            hooked_engines.add(id(engine.sync_engine))

            @event.listens_for(engine.sync_engine, "begin")
            def _enforce_convora_role(conn: Connection) -> None:
                conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = cast(async_sessionmaker[AsyncSession], request.app.state.db_session_factory)
        async with session_scope(factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_app_db_session

    unique_email = f"pg-owner-{os.getpid()}@convora.example"
    passphrase = f"pg-int-{secrets.token_hex(12)}"

    with TestClient(app, base_url="https://testserver") as client:
        # B-01: register owner + org + membership + email token + audit log via convora_app
        reg_res = client.post(
            "/api/v1/auth/register",
            json={
                "email": unique_email,
                "password": passphrase,
                "organization_name": "PG Test Showroom",
                "industry": "general",
            },
        )
        assert reg_res.status_code == 202
        assert len(sink.outbox) == 1

        # B-02: duplicate email returns 202 with no new email sent
        dup_res = client.post(
            "/api/v1/auth/register",
            json={
                "email": unique_email,
                "password": passphrase,
                "organization_name": "Duplicate Showroom",
            },
        )
        assert dup_res.status_code == 202
        assert len(sink.outbox) == 1

        # B-03: login before verification fails 401
        pre_login = client.post(
            "/api/v1/auth/login",
            json={"email": unique_email, "password": passphrase},
        )
        assert pre_login.status_code == 401

        raw_token = parse_qs(urlparse(sink.outbox[0].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": raw_token}).status_code == 204
        assert client.get("/api/v1/auth/verify", params={"token": raw_token}).status_code == 400

        # Login succeeds, issues __Host-convora_sid cookie
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": unique_email, "password": passphrase},
        )
        assert login_res.status_code == 200
        csrf_token = login_res.json()["csrf_token"]
        raw_sid = client.cookies.get("__Host-convora_sid")
        assert raw_sid is not None

        # /me works with active session
        me_res = client.get("/api/v1/me")
        assert me_res.status_code == 200
        assert me_res.json()["role"] == "owner"

        # Unknown-email login exercises global audit helper with NULL org/actor
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"email": "unknown-pg@convora.example", "password": passphrase},
        )
        assert bad_login.status_code == 401

        # B-09: logout without CSRF rejected 403
        assert client.post("/api/v1/auth/logout").status_code == 403

        # B-05: logout with CSRF succeeds 204 and immediately revokes session
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": csrf_token, "Origin": "https://testserver"},
            ).status_code
            == 204
        )
        client.cookies.set("__Host-convora_sid", raw_sid, domain="testserver", path="/")
        assert client.get("/api/v1/me").status_code == 401

    async def _inspect_db() -> None:
        engine = create_async_db_engine(migration_dsn, app_env="test")
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                user_row = (
                    await session.execute(
                        text(
                            "SELECT id, password_hash, email_verified_at "
                            "FROM users WHERE email = :email"
                        ),
                        {"email": unique_email},
                    )
                ).one()
                assert user_row[1].startswith("$argon2id$")
                assert user_row[2] is not None

                tok_row = (
                    await session.execute(
                        text(
                            "SELECT token_hash, used_at FROM email_tokens WHERE user_id = :uid"
                        ),
                        {"uid": user_row[0]},
                    )
                ).one()
                assert tok_row[0] == hash_token(raw_token)
                assert tok_row[1] is not None

                sess_row = (
                    await session.execute(
                        text("SELECT token_hash, revoked_at FROM sessions WHERE user_id = :uid"),
                        {"uid": user_row[0]},
                    )
                ).one()
                assert sess_row[0] == hash_token(raw_sid)
                assert sess_row[1] is not None

                actions = (
                    await session.execute(
                        text("SELECT action FROM audit_logs WHERE actor_user_id = :uid"),
                        {"uid": user_row[0]},
                    )
                ).scalars().all()
                assert {
                    "auth.register",
                    "auth.verify_email",
                    "auth.login",
                    "auth.logout",
                }.issubset(set(actions))

                # Confirm convora_app still sees zero RLS rows when app.org_id is unset
                await session.execute(text("SET LOCAL ROLE convora_app"))
                await clear_tenant_context(session)
                assert (
                    await session.execute(text("SELECT count(*) FROM organization_memberships"))
                ).scalar_one() == 0
        finally:
            await engine.dispose()

    asyncio.run(_inspect_db())
