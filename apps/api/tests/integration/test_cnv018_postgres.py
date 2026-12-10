"""Live PostgreSQL 16 integration tests for CNV-018 products, offers, SKU uniqueness, & B-13."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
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
from app.core.models import Offer, Product
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-018 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def test_cnv018_postgres_products_offers_rls_and_b13_composite_fk() -> None:
    """Verify PostgreSQL 16 SKU uniqueness per org, RLS isolation, and B-13 composite FK."""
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
    email_a = f"pg-prod-a-{pid}-{secrets.token_hex(3)}@convora.example"
    email_b = f"pg-prod-b-{pid}-{secrets.token_hex(3)}@convora.example"

    car_attrs = {
        "make": "Hyundai",
        "model": "Ioniq 5",
        "variant": "RWD Long Range",
        "fuel": "ev",
        "transmission": "automatic",
        "body_type": "suv",
        "seats": 5,
        "ex_showroom_price": 45000.0,
    }

    with TestClient(app, base_url="https://testserver") as client_a:
        assert (
            client_a.post(
                "/api/v1/auth/register",
                json={
                    "email": email_a,
                    "password": pw,
                    "organization_name": f"PG Showroom A {pid}",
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

        created_a = client_a.post(
            "/api/v1/products",
            json={
                "kind": "product",
                "sku": f"SHARED-{pid}",
                "name": "Ioniq 5 AWD",
                "price": 45000.0,
                "currency": "USD",
                "attributes": car_attrs,
            },
            headers={"X-CSRF-Token": csrf_a, "Origin": "https://testserver"},
        )
        assert created_a.status_code == 201
        prod_a_id = uuid.UUID(created_a.json()["id"])

        # Duplicate SKU in Org A returns 409.
        assert (
            client_a.post(
                "/api/v1/products",
                json={
                    "kind": "product",
                    "sku": f"SHARED-{pid}",
                    "name": "Dup",
                    "price": 1.0,
                    "currency": "USD",
                    "attributes": car_attrs,
                },
                headers={"X-CSRF-Token": csrf_a, "Origin": "https://testserver"},
            ).status_code
            == 409
        )

        with TestClient(app, base_url="https://testserver") as client_b:
            assert (
                client_b.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email_b,
                        "password": pw,
                        "organization_name": f"PG Showroom B {pid}",
                        "industry": "car_showroom",
                    },
                ).status_code
                == 202
            )
            tok_b = _extract_token(sink.outbox[-1].verification_url)
            assert client_b.get("/api/v1/auth/verify", params={"token": tok_b}).status_code == 204
            login_b = client_b.post("/api/v1/auth/login", json={"email": email_b, "password": pw})
            assert login_b.status_code == 200
            csrf_b = login_b.json()["csrf_token"]
            org_b = uuid.UUID(login_b.json()["active_org_id"])

            # Identical SKU is allowed in Org B.
            created_b = client_b.post(
                "/api/v1/products",
                json={
                    "kind": "product",
                    "sku": f"SHARED-{pid}",
                    "name": "Org B Ioniq",
                    "price": 46000.0,
                    "currency": "USD",
                    "attributes": car_attrs,
                },
                headers={"X-CSRF-Token": csrf_b, "Origin": "https://testserver"},
            )
            assert created_b.status_code == 201

            async def _verify_rls_and_b13() -> None:
                engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
                _hook_convora_role(engine)
                factory = create_session_factory(engine)
                now = datetime.now(UTC)
                try:
                    async with session_scope(factory) as s:
                        await clear_tenant_context(s)
                        assert (await s.execute(select(Product.id))).scalars().all() == []
                        assert (await s.execute(select(Offer.id))).scalars().all() == []

                    # B-13: Cross-tenant FK from org_b Offer to org_a Product must fail.
                    with pytest.raises(DBAPIError):
                        async with tenant_session_scope(factory, org_b) as s:
                            s.add(
                                Offer(
                                    org_id=org_b,
                                    product_id=prod_a_id,
                                    title="B-13 Cross-Tenant FK Attempt",
                                    discount_type="percent",
                                    discount_value=15,
                                    valid_from=now,
                                    valid_until=now + timedelta(days=3),
                                )
                            )
                            await s.flush()

                    # Verify tenant A query sees only org_a rows.
                    async with tenant_session_scope(factory, org_a) as s:
                        prods = (await s.execute(select(Product.org_id))).scalars().all()
                        assert prods == [org_a]
                finally:
                    await engine.dispose()

            asyncio.run(_verify_rls_and_b13())
