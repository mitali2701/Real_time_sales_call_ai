"""PostgreSQL 16 RLS integration tests for CNV-033 CRM tables."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.tenancy import tenant_session_scope
from app.crm.repository import SqlCrmRepository

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_cnv033_postgres_rls_isolates_crm_tables(
    pg_app_session_factory: async_sessionmaker[AsyncSession],
    pg_admin_engine: AsyncEngine,
) -> None:
    """Verify PostgreSQL FORCE RLS isolates leads, tasks, timeline, and tags."""
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()

    async with pg_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO organizations (id, name, industry, status, plan) "
                "VALUES (:a, 'CRM Org A', 'general', 'active', 'free'), "
                "(:b, 'CRM Org B', 'general', 'active', 'free')"
            ),
            {"a": org_a, "b": org_b},
        )

    try:
        async with tenant_session_scope(pg_app_session_factory, org_id=org_a) as session:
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
            await session.commit()

        async with tenant_session_scope(pg_app_session_factory, org_id=org_b) as session:
            repo_b = SqlCrmRepository(session)
            assert await repo_b.list_customers(org_id=org_b) == []
            assert await repo_b.list_leads(org_id=org_b) == []
            assert await repo_b.list_tasks(org_id=org_b) == []
            assert await repo_b.list_tags(org_id=org_b) == []
            assert await repo_b.get_lead(org_id=org_b, lead_id=lead.id) is None
    finally:
        async with pg_admin_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                {"a": org_a, "b": org_b},
            )
