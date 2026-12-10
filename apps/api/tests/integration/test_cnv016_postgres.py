"""Live PostgreSQL 16 integration tests for CNV-016 industry templates and RLS snapshots."""

from __future__ import annotations

import asyncio
import copy
import os
import secrets
import uuid
from datetime import UTC, datetime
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
from app.business.templates.catalogue import CANONICAL_TEMPLATES_BY_SLUG
from app.business.templates.repository import SqlTemplateRepository
from app.config import Settings
from app.core.db import clear_tenant_context, create_session_factory, session_scope
from app.core.models import AuditLog, IndustryTemplate, OrganizationSettings
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-016 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def test_cnv016_postgres_seeded_templates_rls_and_snapshot_isolation() -> None:
    """Verify PostgreSQL 16 seeded templates, org_settings RLS, and snapshot upgrades."""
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
    email_a = f"pg-tpl-a-{pid}-{secrets.token_hex(3)}@convora.example"
    email_b = f"pg-tpl-b-{pid}-{secrets.token_hex(3)}@convora.example"
    pw = "CorrectHorseBattery!2026"

    with TestClient(app, base_url="https://testserver") as client_a:
        assert (
            client_a.post(
                "/api/v1/auth/register",
                json={
                    "email": email_a,
                    "password": pw,
                    "organization_name": f"PG Motors {pid}",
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

        # All 10 seeded templates exist in PostgreSQL via migration 0008.
        listing = client_a.get("/api/v1/industry-templates")
        assert listing.status_code == 200
        assert len(listing.json()) == 10

        state_a = client_a.get("/api/v1/org/template")
        assert state_a.status_code == 200
        assert state_a.json()["template_slug"] == "car_showroom"
        assert state_a.json()["template_version"] == "1.0.0"

        # Save a custom override on Org A.
        apply_override = client_a.post(
            "/api/v1/org/template/apply",
            json={
                "slug": "car_showroom",
                "version": "1.0.0",
                "preserve_overrides": True,
                "custom_overrides": {
                    "additional_product_properties": {
                        "dealer_lot": {"type": "string", "title": "Dealer Lot"}
                    },
                    "additional_required_attributes": ["dealer_lot"],
                },
            },
            headers={"X-CSRF-Token": csrf_a, "Origin": "https://testserver"},
        )
        assert apply_override.status_code == 200
        assert "dealer_lot" in apply_override.json()["effective_product_schema"]["properties"]

        with TestClient(app, base_url="https://testserver") as client_b:
            assert (
                client_b.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email_b,
                        "password": pw,
                        "organization_name": f"PG Mobiles {pid}",
                        "industry": "mobile_retail",
                    },
                ).status_code
                == 202
            )
            tok_b = _extract_token(sink.outbox[-1].verification_url)
            assert client_b.get("/api/v1/auth/verify", params={"token": tok_b}).status_code == 204
            login_b = client_b.post("/api/v1/auth/login", json={"email": email_b, "password": pw})
            assert login_b.status_code == 200
            org_b = uuid.UUID(login_b.json()["active_org_id"])

            async def _verify_rls_and_publish_v2() -> None:
                engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
                _hook_convora_role(engine)
                factory = create_session_factory(engine)
                try:
                    # 1. All 10 canonical slugs seeded.
                    async with session_scope(factory) as s:
                        tpl_slugs = set(
                            (await s.execute(select(IndustryTemplate.slug))).scalars().all()
                        )
                        assert len(tpl_slugs) == 10

                        # 2. Unset tenant context sees 0 organization_settings rows under RLS.
                        await clear_tenant_context(s)
                        visible = (
                            await s.execute(select(OrganizationSettings.id))
                        ).scalars().all()
                        assert visible == []

                    # 3. Tenant A context sees only Org A; cross-tenant insert fails RLS CHECK.
                    async with tenant_session_scope(factory, org_a) as s:
                        seen_a = (
                            await s.execute(select(OrganizationSettings.org_id))
                        ).scalars().all()
                        assert seen_a == [org_a]

                    with pytest.raises(DBAPIError):
                        async with tenant_session_scope(factory, org_a) as s:
                            s.add(
                                OrganizationSettings(
                                    org_id=org_b,
                                    template_slug="general",
                                    template_version="1.0.0",
                                    template_snapshot={},
                                )
                            )
                            await s.flush()

                    # 4. Publish global car_showroom 2.0.0 without touching existing org snapshots.
                    v2_def = copy.deepcopy(
                        CANONICAL_TEMPLATES_BY_SLUG["car_showroom"].model_dump(
                            mode="json", by_alias=True
                        )
                    )
                    v2_def["version"] = "2.0.0"
                    v2_def["prompt_fragments"]["tone"] = "Postgres Verified EV Advisor v2."
                    async with session_scope(factory) as s:
                        tpl_repo = SqlTemplateRepository(s)
                        await tpl_repo.upsert_template(
                            slug="car_showroom",
                            version="2.0.0",
                            name=v2_def["name"],
                            description=v2_def["description"],
                            support_class=v2_def["support_class"],
                            schema_version=v2_def["schema_version"],
                            definition=v2_def,
                            now=datetime.now(UTC),
                        )
                        await s.commit()
                finally:
                    await engine.dispose()

            asyncio.run(_verify_rls_and_publish_v2())

        # Org A still has v1.0.0 snapshot while upgrade_available=True.
        pre_up = client_a.get("/api/v1/org/template")
        assert pre_up.status_code == 200
        assert pre_up.json()["template_version"] == "1.0.0"
        assert pre_up.json()["latest_available_version"] == "2.0.0"
        assert pre_up.json()["upgrade_available"] is True

        # Explicit upgrade upgrades Org A to 2.0.0, preserves dealer_lot override, and logs audit.
        up_resp = client_a.post(
            "/api/v1/org/template/apply",
            json={"slug": "car_showroom", "version": "2.0.0", "preserve_overrides": True},
            headers={"X-CSRF-Token": csrf_a, "Origin": "https://testserver"},
        )
        assert up_resp.status_code == 200
        up_body = up_resp.json()
        assert up_body["template_version"] == "2.0.0"
        assert up_body["upgrade_available"] is False
        assert "dealer_lot" in up_body["effective_product_schema"]["properties"]

        async def _verify_audit_row() -> None:
            engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
            _hook_convora_role(engine)
            factory = create_session_factory(engine)
            try:
                async with tenant_session_scope(factory, org_a) as s:
                    actions = (
                        await s.execute(
                            select(AuditLog.action).where(AuditLog.org_id == org_a)
                        )
                    ).scalars().all()
                    assert "org.template.upgraded" in actions
            finally:
                await engine.dispose()

        asyncio.run(_verify_audit_row())
