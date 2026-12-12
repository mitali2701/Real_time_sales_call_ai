"""PostgreSQL 16 RLS integration tests for CNV-036 support_tickets table."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.db import create_session_factory
from app.core.tenancy import tenant_session_scope
from app.support.repository import SqlSupportRepository

pytestmark = pytest.mark.integration


def test_cnv036_postgres_rls_isolates_support_tickets() -> None:
    """Verify PostgreSQL FORCE RLS isolates support_tickets across tenants."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-036 PG test.")

    async def _run() -> None:
        admin_engine = create_async_engine(dsn)
        app_engine = create_async_engine(dsn)

        @event.listens_for(app_engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        app_factory = create_session_factory(app_engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()

        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO organizations (id, name, industry, status, plan) "
                    "VALUES (:a, 'Support Org A', 'general', 'active', 'free'), "
                    "(:b, 'Support Org B', 'general', 'active', 'free')"
                ),
                {"a": org_a, "b": org_b},
            )

        try:
            async with tenant_session_scope(app_factory, org_id=org_a) as session_a:
                repo_a = SqlSupportRepository(session_a)
                ticket = await repo_a.create_ticket(
                    org_id=org_a,
                    subject="Escalated billing query",
                    description="Needs manager review",
                    status="draft",
                    priority="high",
                    escalation_reason="pricing_question",
                    source="assistant",
                    assigned_to=None,
                    customer_id=None,
                    conversation_id=None,
                    created_by=None,
                )
                await repo_a.commit()

            # Cross-session read under Org A confirms commit durability
            async with tenant_session_scope(app_factory, org_id=org_a) as session_a2:
                repo_a2 = SqlSupportRepository(session_a2)
                loaded = await repo_a2.get_ticket(org_id=org_a, ticket_id=ticket.id)
                assert loaded is not None
                assert loaded.subject == "Escalated billing query"
                assert await repo_a2.count_active(org_id=org_a, assigned_to=None) == 0

            # Org B cannot see Org A ticket under PostgreSQL FORCE RLS
            async with tenant_session_scope(app_factory, org_id=org_b) as session_b:
                repo_b = SqlSupportRepository(session_b)
                assert await repo_b.list_tickets(org_id=org_b) == []
                assert await repo_b.get_ticket(org_id=org_b, ticket_id=ticket.id) is None
        finally:
            async with admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                    {"a": org_a, "b": org_b},
                )
            await app_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
