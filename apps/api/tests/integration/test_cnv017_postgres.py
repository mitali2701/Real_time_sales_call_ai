"""Live PostgreSQL 16 integration tests for CNV-017 setup, branches, and retention RLS."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.core.db import clear_tenant_context, create_session_factory, session_scope
from app.core.models import Branch, KnowledgeDocument, RetentionPolicy
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-017 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def test_cnv017_postgres_onboarding_branches_and_retention_rls() -> None:
    """Verify PostgreSQL 16 setup persistence, branch uniqueness per org, and FORCE RLS."""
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

    async def _convora_db(request: Request) -> object:
        engine = request.app.state.db_engine
        if id(engine.sync_engine) not in hooked:
            hooked.add(id(engine.sync_engine))
            _hook_convora_role(engine)
        factory = request.app.state.db_session_factory
        async with session_scope(factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_db  # type: ignore[assignment]
    pid = os.getpid()
    pw = "CorrectHorseBattery!2026"
    email_a = f"pg-setup-a-{pid}-{secrets.token_hex(3)}@convora.example"
    email_b = f"pg-setup-b-{pid}-{secrets.token_hex(3)}@convora.example"

    with TestClient(app, base_url="https://testserver") as client_a:
        assert (
            client_a.post(
                "/api/v1/auth/register",
                json={
                    "email": email_a,
                    "password": pw,
                    "organization_name": f"PG Setup Org A {pid}",
                    "industry": "car_showroom",
                },
            ).status_code
            == 202
        )
        tok_a = _extract_token(sink.outbox[-1].verification_url)
        assert client_a.get("/api/v1/auth/verify", params={"token": tok_a}).status_code == 204
        login_a = client_a.post("/api/v1/auth/login", json={"email": email_a, "password": pw})
        assert login_a.status_code == 200
        csrf_a = login_a.json()["csrf_token"]
        org_a = uuid.UUID(login_a.json()["active_org_id"])
        headers_a = {"X-CSRF-Token": csrf_a, "Origin": "https://testserver"}

        branch_res = client_a.post(
            "/api/v1/org/branches",
            json={"name": f"Main Branch {pid}", "city": "Mumbai"},
            headers=headers_a,
        )
        assert branch_res.status_code == 201
        branch_a_id = uuid.UUID(branch_res.json()["id"])
        assert (
            client_a.put(
                "/api/v1/org/setup",
                json={
                    "step": "privacy",
                    "retention": {
                        "transcript_days": 120,
                        "audit_days": 400,
                        "audio_retention_enabled": True,
                        "audio_days": 15,
                        "consent_notice": "PG compliance consent notice active.",
                    },
                },
                headers=headers_a,
            ).status_code
            == 200
        )

        with TestClient(app, base_url="https://testserver") as client_b:
            assert (
                client_b.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email_b,
                        "password": pw,
                        "organization_name": f"PG Setup Org B {pid}",
                        "industry": "general",
                    },
                ).status_code
                == 202
            )
            tok_b = _extract_token(sink.outbox[-1].verification_url)
            assert client_b.get("/api/v1/auth/verify", params={"token": tok_b}).status_code == 204
            login_b = client_b.post("/api/v1/auth/login", json={"email": email_b, "password": pw})
            assert login_b.status_code == 200
            org_b = uuid.UUID(login_b.json()["active_org_id"])

            async def _verify_rls() -> None:
                engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
                _hook_convora_role(engine)
                factory = create_session_factory(engine)
                try:
                    async with session_scope(factory) as s:
                        await clear_tenant_context(s)
                        assert (await s.execute(select(Branch.id))).scalars().all() == []
                        assert (await s.execute(select(RetentionPolicy.id))).scalars().all() == []

                    async with tenant_session_scope(factory, org_a) as s:
                        assert (await s.execute(select(Branch.org_id))).scalars().all() == [org_a]
                        ret = (await s.execute(select(RetentionPolicy))).scalar_one()
                        assert ret.org_id == org_a
                        assert ret.transcript_days == 120

                    async with tenant_session_scope(factory, org_b) as s:
                        assert (await s.execute(select(Branch.org_id))).scalars().all() == []
                        assert (
                            await s.execute(select(RetentionPolicy.org_id))
                        ).scalars().all() == []

                    # B-13: Cross-tenant branch_id FK attempt from org_b -> org_a Branch must fail.
                    with pytest.raises(DBAPIError):
                        async with tenant_session_scope(factory, org_b) as s:
                            s.add(
                                KnowledgeDocument(
                                    org_id=org_b,
                                    title="Cross-Tenant Branch FK Attempt",
                                    kind="faq",
                                    language="en",
                                    branch_id=branch_a_id,
                                )
                            )
                            await s.flush()
                finally:
                    await engine.dispose()

            asyncio.run(_verify_rls())
