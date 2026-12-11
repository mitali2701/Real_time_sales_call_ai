"""PostgreSQL 16 integration tests for CNV-034 SQL analytics summary counts."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.analytics.repository import SqlAnalyticsRepository
from app.core.db import create_session_factory
from app.core.tenancy import tenant_session_scope
from app.crm.repository import SqlCrmRepository

pytestmark = pytest.mark.integration


def test_cnv034_postgres_analytics_summary_counts_and_isolation() -> None:
    """Verify SqlAnalyticsRepository computes real SQL counts under convora_app FORCE RLS."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-034 PG test.")

    async def _run() -> None:
        admin_engine = create_async_engine(dsn)
        app_engine = create_async_engine(dsn)

        @event.listens_for(app_engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        app_factory = create_session_factory(app_engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        user_a = uuid.uuid4()

        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO organizations (id, name, industry, status, plan) "
                    "VALUES (:a, 'Ana Org A', 'general', 'active', 'free'), "
                    "(:b, 'Ana Org B', 'general', 'active', 'free')"
                ),
                {"a": org_a, "b": org_b},
            )

        try:
            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                crm = SqlCrmRepository(session)
                cust = await crm.create_customer(
                    org_id=org_a,
                    full_name="SQL Summary Customer",
                    email="sql-ana@example.com",
                    phone="",
                    source="manual",
                    owner_user_id=None,
                    preferences={},
                )
                lead = await crm.create_lead(
                    org_id=org_a,
                    customer_id=cust.id,
                    title="SQL Lead",
                    stage="qualified",
                    score=80,
                    source="manual",
                    assigned_to=None,
                    interested_product_ids=[],
                    created_from_conversation=None,
                    idempotency_key=None,
                    notes="",
                )
                await crm.create_task(
                    org_id=org_a,
                    title="SQL Followup",
                    description="",
                    due_at=None,
                    assigned_to=None,
                    customer_id=cust.id,
                    lead_id=lead.id,
                    ticket_id=None,
                    created_by=None,
                )
                await session.commit()

            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                repo = SqlAnalyticsRepository(session)
                counts_a = await repo.get_summary_counts(
                    org_id=org_a,
                    user_id=user_a,
                    role="owner",
                )
                assert counts_a.leads_count == 1
                assert counts_a.open_tasks_count == 1
                assert counts_a.leads_by_stage == {"qualified": 1}

            async with tenant_session_scope(app_factory, org_id=org_b) as session:
                repo_b = SqlAnalyticsRepository(session)
                counts_b = await repo_b.get_summary_counts(
                    org_id=org_b,
                    user_id=user_a,
                    role="owner",
                )
                assert counts_b.leads_count == 0
                assert counts_b.open_tasks_count == 0
        finally:
            async with admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                    {"a": org_a, "b": org_b},
                )
            await app_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
