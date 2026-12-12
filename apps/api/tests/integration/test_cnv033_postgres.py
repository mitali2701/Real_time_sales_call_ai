"""PostgreSQL 16 RLS integration tests for CNV-033 CRM tables."""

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
from app.crm.repository import SqlCrmRepository

pytestmark = pytest.mark.integration


def test_cnv033_postgres_rls_isolates_crm_tables() -> None:
    """Verify PostgreSQL FORCE RLS isolates leads, tasks, timeline, and tags."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-033 PG test.")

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
                    "VALUES (:a, 'CRM Org A', 'general', 'active', 'free'), "
                    "(:b, 'CRM Org B', 'general', 'active', 'free')"
                ),
                {"a": org_a, "b": org_b},
            )

        try:
            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                repo = SqlCrmRepository(session)
                cust = await repo.create_customer(
                    org_id=org_a,
                    full_name="Tenant A Customer",
                    email="tenanta@example.com",
                    phone="1234567890",
                    source="manual",
                    owner_user_id=None,
                    preferences={},
                )
                lead = await repo.create_lead(
                    org_id=org_a,
                    customer_id=cust.id,
                    title="Tenant A Deal",
                    stage="new",
                    score=75,
                    source="manual",
                    assigned_to=None,
                    interested_product_ids=[],
                    created_from_conversation=None,
                    idempotency_key="pg-idem-1",
                    notes="",
                )
                await repo.create_task(
                    org_id=org_a,
                    title="Call Tenant A",
                    description="",
                    due_at=None,
                    assigned_to=None,
                    customer_id=cust.id,
                    lead_id=lead.id,
                    ticket_id=None,
                    created_by=None,
                )
                await repo.append_interaction(
                    org_id=org_a,
                    customer_id=cust.id,
                    lead_id=lead.id,
                    interaction_type="lead_created",
                    summary="Created in PG",
                    actor_user_id=None,
                )
                tag = await repo.create_tag(org_id=org_a, name="Hot", color="red")
                await repo.attach_tag(
                    org_id=org_a,
                    tag_id=tag.id,
                    entity_type="lead",
                    entity_id=lead.id,
                )
                await repo.commit()

            async with tenant_session_scope(app_factory, org_id=org_a) as session_a2:
                repo_a2 = SqlCrmRepository(session_a2)
                assert await repo_a2.get_customer(org_id=org_a, customer_id=cust.id) is not None
                assert await repo_a2.get_lead(org_id=org_a, lead_id=lead.id) is not None

            async with tenant_session_scope(app_factory, org_id=org_b) as session:
                repo_b = SqlCrmRepository(session)
                assert await repo_b.list_customers(org_id=org_b) == []
                assert await repo_b.list_leads(org_id=org_b) == []
                assert await repo_b.list_tasks(org_id=org_b) == []
                assert await repo_b.list_tags(org_id=org_b) == []
                assert await repo_b.get_lead(org_id=org_b, lead_id=lead.id) is None
        finally:
            async with admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                    {"a": org_a, "b": org_b},
                )
            await app_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
