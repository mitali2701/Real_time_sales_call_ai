"""PostgreSQL 16 RLS and atomic replay-idempotency integration tests for CNV-042."""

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
from app.workflows.repository import SqlWorkflowRepository
from app.workflows.service import TriggerEventContext, WorkflowEngineService

pytestmark = pytest.mark.integration


def test_cnv042_postgres_workflow_replay_idempotency_and_rls() -> None:
    """Verify unique (org_id, workflow_id, idempotency_key) prevents duplicates under PG 16 RLS."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-042 PG test.")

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
                    "VALUES (:a, 'WF Org A', 'general', 'active', 'free'), "
                    "(:b, 'WF Org B', 'general', 'active', 'free')"
                ),
                {"a": org_a, "b": org_b},
            )
            await conn.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'hash')"),
                {"u": user_a, "e": f"wf-{user_a}@example.com".lower()},
            )

        try:
            async with tenant_session_scope(app_factory, org_id=org_a) as session:
                wf_repo = SqlWorkflowRepository(session)
                crm_repo = SqlCrmRepository(session)
                svc = WorkflowEngineService(wf_repo=wf_repo, crm_repo=crm_repo)

                cust = await crm_repo.create_customer(
                    org_id=org_a,
                    full_name="PG WF Buyer",
                    email="wf-buyer@example.com",
                    phone="",
                    source="manual",
                    owner_user_id=user_a,
                    preferences={},
                )
                lead = await crm_repo.create_lead(
                    org_id=org_a,
                    customer_id=cust.id,
                    title="PG Automated Lead",
                    stage="new",
                    score=88,
                    source="manual",
                    assigned_to=user_a,
                    interested_product_ids=[],
                    created_from_conversation=None,
                    idempotency_key=None,
                    notes="",
                )
                from datetime import UTC, datetime

                wf = await wf_repo.create_workflow(
                    org_id=org_a,
                    name="PG Lead Followup",
                    trigger_event="lead.created",
                    condition_json={},
                    actions_json=[
                        {"type": "create_follow_up_task", "title_template": "Follow {title}"},
                        {"type": "request_status_approval", "target_stage": "won"},
                    ],
                    is_enabled=True,
                    retry_max=3,
                    created_by=user_a,
                    now=datetime.now(UTC),
                )
                ctx = TriggerEventContext(
                    org_id=org_a,
                    trigger_event="lead.created",
                    idempotency_key=f"lead.created:{lead.id}",
                    resource_type="lead",
                    resource_id=lead.id,
                    actor_user_id=user_a,
                    customer_id=cust.id,
                    assigned_to=user_a,
                    title=lead.title,
                    score=lead.score,
                    stage=lead.stage,
                )
                _, rep1, exe1 = await svc.dispatch_event(ctx)
                _, rep2, exe2 = await svc.dispatch_event(ctx)
                assert exe1 == 1 and rep1 == 0
                assert exe2 == 0 and rep2 == 1

                tasks, _ = await crm_repo.list_tasks(
                    org_id=org_a, assigned_to=None, status=None, limit=50, offset=0
                )
                assert len(tasks) == 1
                approvals = await wf_repo.list_approvals(org_id=org_a)
                assert len(approvals) == 1 and approvals[0].status == "pending"
                await wf_repo.decide_approval(
                    org_id=org_a,
                    approval_id=approvals[0].id,
                    status="approved",
                    decided_by=user_a,
                    reason="PG test approved",
                    now=datetime.now(UTC),
                )
                await session.commit()

            # Cross-tenant isolation check in Org B
            async with tenant_session_scope(app_factory, org_id=org_b) as session_b:
                wf_b = SqlWorkflowRepository(session_b)
                assert await wf_b.list_workflows(org_id=org_b) == []
                assert await wf_b.get_workflow(org_id=org_b, workflow_id=wf.id) is None
                assert await wf_b.list_approvals(org_id=org_b) == []
        finally:
            async with admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM organizations WHERE id IN (:a, :b)"),
                    {"a": org_a, "b": org_b},
                )
                await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_a})
            await app_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
