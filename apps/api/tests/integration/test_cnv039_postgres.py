"""PostgreSQL 16 integration tests for CNV-039 analytics breakdowns and exports."""

from __future__ import annotations

import asyncio
import csv
import io
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.analytics.repository import SqlAnalyticsRepository, build_safe_csv
from app.core.db import create_session_factory
from app.core.jobs import SqlJobQueueRepository
from app.core.tenancy import tenant_session_scope
from app.crm.repository import SqlCrmRepository

pytestmark = pytest.mark.integration


def test_cnv039_postgres_metric_series_export_and_rls() -> None:
    """Verify SQL breakdowns, role scoping, CSV formula neutralization & RLS on Postgres 16."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-039 PG test.")

    async def _run() -> None:
        admin_engine = create_async_engine(dsn)
        app_engine = create_async_engine(dsn)

        @event.listens_for(app_engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        app_factory = create_session_factory(app_engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        sales_user = uuid.uuid4()
        other_user = uuid.uuid4()

        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO organizations (id, name, industry, status, plan) "
                    "VALUES (:a, 'CNV039 Org A', 'general', 'active', 'free'), "
                    "(:b, 'CNV039 Org B', 'general', 'active', 'free')"
                ),
                {"a": org_a, "b": org_b},
            )
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name) VALUES "
                    "(:u1, :e1, 'hash', 'Sales One'), (:u2, :e2, 'hash', 'Sales Two')"
                ),
                {
                    "u1": sales_user,
                    "u2": other_user,
                    "e1": f"u1-{sales_user}@example.com",
                    "e2": f"u2-{other_user}@example.com",
                },
            )

        try:
            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                crm = SqlCrmRepository(session)
                cust = await crm.create_customer(
                    org_id=org_a,
                    full_name="PG Export Customer",
                    email="pg-export@example.com",
                    phone="",
                    source="manual",
                    owner_user_id=None,
                    preferences={},
                )
                await crm.create_lead(
                    org_id=org_a,
                    customer_id=cust.id,
                    title="=CMD|' /C calc'!A0 Risky",
                    stage="qualified",
                    score=90,
                    source="manual",
                    assigned_to=sales_user,
                    interested_product_ids=[],
                    created_from_conversation=None,
                    idempotency_key=None,
                    notes="+FormulaNote",
                )
                await crm.create_lead(
                    org_id=org_a,
                    customer_id=cust.id,
                    title="Other Rep Lead",
                    stage="new",
                    score=40,
                    source="manual",
                    assigned_to=other_user,
                    interested_product_ids=[],
                    created_from_conversation=None,
                    idempotency_key=None,
                    notes="Private",
                )
                await session.commit()

            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                repo = SqlAnalyticsRepository(session)
                owner_series = await repo.get_metric_series(
                    org_id=org_a,
                    user_id=sales_user,
                    role="owner",
                    metric="leads",
                )
                assert owner_series.total == 2

                sales_series = await repo.get_metric_series(
                    org_id=org_a,
                    user_id=sales_user,
                    role="sales",
                    metric="leads",
                )
                assert sales_series.total == 1

                dataset = await repo.get_export_dataset(
                    org_id=org_a,
                    user_id=sales_user,
                    role="sales",
                    metric="leads",
                )
                csv_text = build_safe_csv(headers=dataset.headers, rows=dataset.rows).decode(
                    "utf-8"
                )
                parsed = list(csv.reader(io.StringIO(csv_text)))
                assert len(parsed) == 2
                assert parsed[1][1] == "'=CMD|' /C calc'!A0 Risky"
                assert parsed[1][5] == "'+FormulaNote"

                jobs = SqlJobQueueRepository(session)
                job = await jobs.enqueue_job(
                    org_id=org_a,
                    job_type="analytics_export",
                    resource_type="analytics_export",
                    resource_id=uuid.uuid4(),
                    payload={"metric": "leads", "row_count": 1},
                    max_attempts=1,
                    now=datetime.now(UTC),
                )
                await jobs.mark_succeeded(org_id=org_a, job_id=job.id, now=datetime.now(UTC))
                await session.commit()

            # Cross-tenant check in Org B returns 0 rows
            async with tenant_session_scope(app_factory, org_id=org_b) as session:
                repo_b = SqlAnalyticsRepository(session)
                series_b = await repo_b.get_metric_series(
                    org_id=org_b,
                    user_id=sales_user,
                    role="owner",
                    metric="leads",
                )
                assert series_b.total == 0
                assert await SqlJobQueueRepository(session).get_job(org_b, job.id) is None
        finally:
            async with admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                    {"a": org_a, "b": org_b},
                )
                await conn.execute(
                    text("DELETE FROM users WHERE id IN (:u1, :u2)"),
                    {"u1": sales_user, "u2": other_user},
                )
            await app_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
