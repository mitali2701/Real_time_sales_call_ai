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

        # P2-2: switch-org under Postgres RLS preserves mfa_verified & step_up_verified
        v1_csrf = v1.json()["csrf_token"]
        org2 = client.post(
            "/api/v1/orgs",
            json={"name": "PG MFA Org Two"},
            headers={"X-CSRF-Token": v1_csrf, "Origin": "https://testserver"},
        )
        assert org2.status_code == 201
        sw = client.post(
            "/api/v1/auth/switch-org",
            json={"org_id": org2.json()["id"]},
            headers={"X-CSRF-Token": v1_csrf, "Origin": "https://testserver"},
        )
        assert sw.status_code == 200
        assert sw.json()["mfa_verified"] is True
        assert client.get("/api/v1/me/mfa").json()["step_up_verified"] is True

        # P0-3: Invite second MFA account and confirm unauthenticated acceptance sets mfa_pending
        invitee_email = f"pg-mfa-inv-{pid}@convora.example"
        invitee_pw = f"pg-mfa-inv-{secrets.token_hex(10)}"
        with TestClient(app, base_url="https://testserver") as inv_client:
            assert (
                inv_client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": invitee_email,
                        "password": invitee_pw,
                        "organization_name": "PG Inv Self",
                    },
                ).status_code
                == 202
            )
            inv_verify_tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
            verify_res = inv_client.get("/api/v1/auth/verify", params={"token": inv_verify_tok})
            assert verify_res.status_code == 204
            inv_login = inv_client.post(
                "/api/v1/auth/login", json={"email": invitee_email, "password": invitee_pw}
            )
            inv_csrf = inv_login.json()["csrf_token"]
            inv_headers = {"X-CSRF-Token": inv_csrf, "Origin": "https://testserver"}
            inv_enroll = inv_client.post("/api/v1/me/mfa/enroll", headers=inv_headers)
            assert inv_enroll.status_code == 200
            inv_totp = pyotp.TOTP(inv_enroll.json()["secret"])
            inv_conf = inv_client.post(
                "/api/v1/me/mfa/confirm", json={"code": inv_totp.now()}, headers=inv_headers
            )
            assert inv_conf.status_code == 200
            inv_recovery = inv_conf.json()["recovery_codes"]

        sw_csrf = sw.json()["csrf_token"]
        sent = client.post(
            "/api/v1/org/invitations",
            json={"email": invitee_email, "role": "sales"},
            headers={"X-CSRF-Token": sw_csrf, "Origin": "https://testserver"},
        )
        assert sent.status_code == 201
        raw_inv_url = sink.invitation_outbox[-1].invitation_url
        raw_inv_tok = parse_qs(urlparse(raw_inv_url).query)["token"][0]

        with TestClient(app, base_url="https://testserver") as anon_client:
            acc = anon_client.post(
                "/api/v1/invitations/accept",
                json={"token": raw_inv_tok, "password": invitee_pw},
            )
            assert acc.status_code == 200
            assert acc.json()["mfa_required"] is True
            assert anon_client.get("/api/v1/me").status_code == 403
            ver_acc = anon_client.post(
                "/api/v1/auth/mfa/verify",
                json={"code": inv_recovery[0]},
                headers={"X-CSRF-Token": acc.json()["csrf_token"], "Origin": "https://testserver"},
            )
            assert ver_acc.status_code == 200
            assert anon_client.get("/api/v1/me").json()["active_org_id"] == org2.json()["id"]
