"""Live PostgreSQL 16 integration tests for CNV-015 TOTP MFA and recovery codes."""

from __future__ import annotations

import os
import secrets
from collections.abc import AsyncIterator
from typing import cast
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.core.db import session_scope
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-015 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv015_postgres_totp_mfa_and_single_use_recovery() -> None:
    """Exercise TOTP enrollment, challenge, and recovery single-use against PostgreSQL 16."""
    dsn = _get_migration_dsn()
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
        data_encryption_key=secrets.token_hex(32),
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
    email = f"pg-mfa-{pid}@convora.example"
    password = f"pg-mfa-{secrets.token_hex(10)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": password, "organization_name": "PG MFA Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf, "Origin": "https://testserver"}

        enroll = client.post("/api/v1/me/mfa/enroll", headers=headers)
        assert enroll.status_code == 200
        totp = pyotp.TOTP(enroll.json()["secret"])
        confirm = client.post(
            "/api/v1/me/mfa/confirm", json={"code": totp.now()}, headers=headers
        )
        assert confirm.status_code == 200
        codes = confirm.json()["recovery_codes"]
        assert len(codes) == 10

        client.cookies.clear()
        l2 = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert l2.status_code == 200
        assert l2.json()["mfa_required"] is True
        p_headers = {"X-CSRF-Token": l2.json()["csrf_token"], "Origin": "https://testserver"}
        assert client.get("/api/v1/me").status_code == 403

        # Consume recovery code 0 once -> succeeds; second attempt fails 401
        v1 = client.post(
            "/api/v1/auth/mfa/verify", json={"code": codes[0]}, headers=p_headers
        )
        assert v1.status_code == 200
        assert v1.json()["mfa_verified"] is True
        assert client.get("/api/v1/me").json()["mfa_enabled"] is True

        v2 = client.post(
            "/api/v1/me/mfa/step-up",
            json={"code": codes[0]},
            headers={"X-CSRF-Token": v1.json()["csrf_token"], "Origin": "https://testserver"},
        )
        assert v2.status_code == 401
