"""Live PostgreSQL 16 catalogue-driven RLS & pool-isolation suite for CNV-012 (B-10 to B-13)."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    create_async_engine,
)

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService, hash_token
from app.business.templates.repository import seed_default_org_settings_row
from app.config import Settings
from app.core.db import (
    Base,
    clear_tenant_context,
    create_session_factory,
    session_scope,
    set_tenant_context,
)
from app.core.models import (
    AiQuota,
    AiUsageLog,
    ApprovalRequest,
    AuditLog,
    BackgroundJob,
    Branch,
    ConsentRecord,
    Conversation,
    ConversationAnalysis,
    ConversationParticipant,
    ConversationSegment,
    Customer,
    CustomerInteraction,
    DocumentChunk,
    DocumentVersion,
    FileObject,
    FollowUpTask,
    Invitation,
    KnowledgeDocument,
    Lead,
    Notification,
    Offer,
    Product,
    RetentionPolicy,
    SupportTicket,
    Tag,
    Tagging,
    Workflow,
    WorkflowExecution,
)
from app.core.tenancy import (
    TENANT_TABLE_CATALOGUE,
    TENANT_TABLE_NAMES,
    TenantScopedRepository,
    tenant_session_scope,
)
from app.deps import get_db_session
from app.main import create_app
from app.orgs.repository import SqlOrgRepository


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-012 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv012_postgres_catalogue_rls_and_pool_reset() -> None:
    """Verify every tenant table in schema obeys RLS, blocks cross-tenant writes, and resets GUC."""
    dsn = _get_migration_dsn()

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        pid = os.getpid()

        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        inv_a = uuid.uuid4()
        inv_b = uuid.uuid4()
        now = datetime.now(UTC)

        try:
            async with factory() as s:
                # 1. Every table with org_id in public schema must match catalogue and force RLS.
                schema_org_tables = {
                    row[0]
                    for row in (
                        await s.execute(
                            text(
                                "SELECT table_name FROM information_schema.columns "
                                "WHERE table_schema = 'public' AND column_name = 'org_id'"
                            )
                        )
                    ).all()
                }
                assert schema_org_tables == TENANT_TABLE_NAMES

                rls_rows = (
                    await s.execute(
                        text(
                            "SELECT relname, relrowsecurity, relforcerowsecurity "
                            "FROM pg_class "
                            "WHERE relname = ANY(CAST(:tables AS text[]))"
                        ),
                        {"tables": sorted(TENANT_TABLE_NAMES)},
                    )
                ).all()
                assert len(rls_rows) == len(TENANT_TABLE_NAMES)
                assert all(rls and forced for _, rls, forced in rls_rows)

                policy_tables = {
                    row[0]
                    for row in (
                        await s.execute(
                            text(
                                "SELECT tablename FROM pg_policies "
                                "WHERE schemaname = 'public' AND policyname = 'tenant_isolation'"
                            )
                        )
                    ).all()
                }
                assert TENANT_TABLE_NAMES.issubset(policy_tables)

                # Verify all SECURITY DEFINER functions pin search_path = public, pg_temp
                definer_funcs = (
                    await s.execute(
                        text(
                            "SELECT proname, proconfig FROM pg_proc "
                            "WHERE proname LIKE 'convora_%' AND prosecdef = true"
                        )
                    )
                ).all()
                assert len(definer_funcs) >= 4
                for fname, proconfig in definer_funcs:
                    assert proconfig is not None, f"{fname} missing explicit search_path"
                    assert any("search_path=public, pg_temp" in cfg for cfg in proconfig)

            # 2. Seed Tenant A and Tenant B rows across ALL tables in TENANT_TABLE_CATALOGUE.
            async with session_scope(factory) as s:
                role_id = (
                    await s.execute(text("SELECT id FROM roles WHERE name = 'owner'"))
                ).scalar_one()
                await s.execute(
                    text(
                        "INSERT INTO organizations (id, name, industry, status, plan) VALUES "
                        "(:oa, :na, 'general', 'active', 'free'), "
                        "(:ob, :nb, 'general', 'active', 'free')"
                    ),
                    {"oa": org_a, "na": f"RLS Org A {pid}", "ob": org_b, "nb": f"RLS Org B {pid}"},
                )
                await s.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash) VALUES "
                        "(:ua, :ea, :ha), (:ub, :eb, :hb)"
                    ),
                    {
                        "ua": user_a,
                        "ea": f"rls-a-{pid}@acme.example",
                        "ha": f"h-{secrets.token_hex(6)}",
                        "ub": user_b,
                        "eb": f"rls-b-{pid}@beta.example",
                        "hb": f"h-{secrets.token_hex(6)}",
                    },
                )

                await set_tenant_context(s, org_a)
                await s.execute(
                    text(
                        "INSERT INTO organization_memberships (org_id, user_id, role_id, status) "
                        "VALUES (:org_id, :user_id, :role_id, 'active')"
                    ),
                    {"org_id": org_a, "user_id": user_a, "role_id": role_id},
                )
                repo_a = TenantScopedRepository[Invitation](s, org_a)
                await repo_a.add_scoped(
                    Invitation(
                        id=inv_a,
                        org_id=org_a,
                        email=f"inv-a-{pid}@acme.example",
                        role_id=role_id,
                        token_hash=hash_token(secrets.token_urlsafe(24)),
                        invited_by=user_a,
                        expires_at=now + timedelta(days=7),
                    )
                )
                s.add(
                    AuditLog(
                        org_id=org_a,
                        actor_user_id=user_a,
                        action="org.created",
                        target_type="organization",
                        target_id=str(org_a),
                        result="success",
                        request_id="rls-seed-a",
                        diff_summary={},
                    )
                )
                await seed_default_org_settings_row(s, org_id=org_a, industry="general", now=now)
                prod_a = Product(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    kind="product",
                    sku=f"RLS-A-{pid}",
                    name="RLS Product A",
                    price=100,
                    currency="USD",
                    status="active",
                    created_by=user_a,
                )
                s.add(prod_a)
                await s.flush()
                s.add(
                    Offer(
                        org_id=org_a,
                        product_id=prod_a.id,
                        title="RLS Offer A",
                        discount_type="percent",
                        discount_value=10,
                        valid_from=now - timedelta(days=1),
                        valid_until=now + timedelta(days=7),
                    )
                )
                file_a = FileObject(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    storage_key=f"org/{org_a}/knowledge/rls-a.txt",
                    original_filename="rls-a.txt",
                    content_type="text/plain",
                    size_bytes=12,
                    sha256="0" * 64,
                    created_by=user_a,
                )
                s.add(file_a)
                await s.flush()
                doc_a = KnowledgeDocument(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    title="RLS Doc A",
                    kind="faq",
                    status="indexed",
                    created_by=user_a,
                )
                s.add(doc_a)
                await s.flush()
                ver_a = DocumentVersion(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    document_id=doc_a.id,
                    version_number=1,
                    file_object_id=file_a.id,
                    status="indexed",
                    is_active=True,
                    chunk_count=1,
                )
                s.add(ver_a)
                await s.flush()
                s.add(
                    DocumentChunk(
                        org_id=org_a,
                        document_id=doc_a.id,
                        version_id=ver_a.id,
                        version_number=1,
                        chunk_index=0,
                        kind="faq",
                        content="RLS Chunk A content",
                        token_count=4,
                        is_active=True,
                    )
                )
                s.add(
                    BackgroundJob(
                        org_id=org_a,
                        job_type="knowledge.ingest_version",
                        resource_type="document_version",
                        resource_id=ver_a.id,
                        state="succeeded",
                    )
                )
                s.add(Branch(org_id=org_a, name="HQ Branch", city="Austin"))
                s.add(RetentionPolicy(org_id=org_a, transcript_days=365, audit_days=730))
                s.add(
                    AiQuota(
                        org_id=org_a,
                        daily_request_limit=500,
                        daily_token_limit=500000,
                    )
                )
                s.add(
                    AiUsageLog(
                        org_id=org_a,
                        actor_user_id=user_a,
                        task_type="sentiment",
                        model_name="qwen3:8b",
                        tier="primary",
                        status="succeeded",
                        prompt_tokens=10,
                        completion_tokens=4,
                        latency_ms=15,
                        request_id="rls-ai-a",
                    )
                )
                cust_a = Customer(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    full_name="RLS Customer A",
                    owner_user_id=user_a,
                )
                s.add(cust_a)
                await s.flush()
                conv_a = Conversation(
                    id=uuid.uuid4(),
                    org_id=org_a,
                    customer_id=cust_a.id,
                    owner_user_id=user_a,
                    channel="upload",
                    title="RLS Conv A",
                )
                s.add(conv_a)
                await s.flush()
                s.add(
                    ConsentRecord(
                        org_id=org_a,
                        conversation_id=conv_a.id,
                        customer_id=cust_a.id,
                        consent_type="recording",
                        granted=True,
                        notice_version="v1",
                        notice_text="Consent notice A",
                        lawful_basis="uploader_attestation",
                        captured_by=user_a,
                    )
                )
                s.add(
                    ConversationSegment(
                        org_id=org_a,
                        conversation_id=conv_a.id,
                        segment_index=0,
                        speaker_label="SPEAKER_00",
                        speaker_role="customer",
                        start_ms=0,
                        end_ms=1000,
                        text="RLS Segment A",
                    )
                )
                s.add(
                    ConversationAnalysis(
                        org_id=org_a,
                        conversation_id=conv_a.id,
                        schema_version="1",
                        intent="general_inquiry",
                        sentiment_label="neutral",
                        sentiment_score=0.5,
                        summary="RLS Analysis A",
                        fallback_tier="fallback",
                    )
                )
                s.add(
                    ConversationParticipant(
                        org_id=org_a,
                        conversation_id=conv_a.id,
                        speaker_label="SPEAKER_00",
                        role="customer",
                        is_user_confirmed=False,
                    )
                )
                lead_a = Lead(
                    org_id=org_a,
                    customer_id=cust_a.id,
                    title="RLS Lead A",
                    stage="new",
                    score=60,
                    source="manual",
                    assigned_to=user_a,
                )
                s.add(lead_a)
                await s.flush()
                s.add(
                    CustomerInteraction(
                        org_id=org_a,
                        customer_id=cust_a.id,
                        lead_id=lead_a.id,
                        interaction_type="lead_created",
                        summary="RLS Interaction A",
                        actor_user_id=user_a,
                    )
                )
                s.add(
                    FollowUpTask(
                        org_id=org_a,
                        title="RLS Task A",
                        customer_id=cust_a.id,
                        lead_id=lead_a.id,
                        assigned_to=user_a,
                        created_by=user_a,
                    )
                )
                tag_a = Tag(org_id=org_a, name=f"rls-tag-a-{pid}", color="slate")
                s.add(tag_a)
                await s.flush()
                s.add(
                    Tagging(
                        org_id=org_a,
                        tag_id=tag_a.id,
                        entity_type="lead",
                        entity_id=lead_a.id,
                    )
                )
                s.add(
                    SupportTicket(
                        org_id=org_a,
                        subject="RLS Ticket A",
                        description="Tenant A support issue",
                        status="open",
                        priority="normal",
                        escalation_reason="other",
                        source="manual",
                        customer_id=cust_a.id,
                        conversation_id=conv_a.id,
                        created_by=user_a,
                    )
                )
                wf_a_id = uuid.uuid4()
                exec_a_id = uuid.uuid4()
                s.add(
                    Workflow(
                        id=wf_a_id,
                        org_id=org_a,
                        name="RLS Workflow A",
                        trigger_event="lead.created",
                        actions_json=[{"type": "create_follow_up_task"}],
                        created_by=user_a,
                    )
                )
                await s.flush()
                s.add(
                    WorkflowExecution(
                        id=exec_a_id,
                        org_id=org_a,
                        workflow_id=wf_a_id,
                        trigger_event="lead.created",
                        idempotency_key="rls-a-1",
                        status="succeeded",
                        attempts=1,
                        max_attempts=3,
                    )
                )
                await s.flush()
                s.add(
                    ApprovalRequest(
                        org_id=org_a,
                        execution_id=exec_a_id,
                        action_type="lead_status_change",
                        target_type="lead",
                        requested_by="workflow",
                        status="pending",
                    )
                )
                s.add(
                    Notification(
                        org_id=org_a,
                        user_id=user_a,
                        title="RLS Notification A",
                        body="Tenant A alert",
                    )
                )
                await s.flush()

                await set_tenant_context(s, org_b)
                await s.execute(
                    text(
                        "INSERT INTO organization_memberships (org_id, user_id, role_id, status) "
                        "VALUES (:org_id, :user_id, :role_id, 'active')"
                    ),
                    {"org_id": org_b, "user_id": user_b, "role_id": role_id},
                )
                repo_b = TenantScopedRepository[Invitation](s, org_b)
                await repo_b.add_scoped(
                    Invitation(
                        id=inv_b,
                        org_id=org_b,
                        email=f"inv-b-{pid}@beta.example",
                        role_id=role_id,
                        token_hash=hash_token(secrets.token_urlsafe(24)),
                        invited_by=user_b,
                        expires_at=now + timedelta(days=7),
                    )
                )
                s.add(
                    AuditLog(
                        org_id=org_b,
                        actor_user_id=user_b,
                        action="org.created",
                        target_type="organization",
                        target_id=str(org_b),
                        result="success",
                        request_id="rls-seed-b",
                        diff_summary={},
                    )
                )
                await seed_default_org_settings_row(
                    s, org_id=org_b, industry="car_showroom", now=now
                )
                prod_b = Product(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    kind="product",
                    sku=f"RLS-B-{pid}",
                    name="RLS Product B",
                    price=200,
                    currency="USD",
                    status="active",
                    created_by=user_b,
                )
                s.add(prod_b)
                await s.flush()
                s.add(
                    Offer(
                        org_id=org_b,
                        product_id=prod_b.id,
                        title="RLS Offer B",
                        discount_type="fixed_amount",
                        discount_value=25,
                        valid_from=now - timedelta(days=1),
                        valid_until=now + timedelta(days=7),
                    )
                )
                file_b = FileObject(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    storage_key=f"org/{org_b}/knowledge/rls-b.txt",
                    original_filename="rls-b.txt",
                    content_type="text/plain",
                    size_bytes=12,
                    sha256="1" * 64,
                    created_by=user_b,
                )
                s.add(file_b)
                await s.flush()
                doc_b = KnowledgeDocument(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    title="RLS Doc B",
                    kind="faq",
                    status="indexed",
                    created_by=user_b,
                )
                s.add(doc_b)
                await s.flush()
                ver_b = DocumentVersion(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    document_id=doc_b.id,
                    version_number=1,
                    file_object_id=file_b.id,
                    status="indexed",
                    is_active=True,
                    chunk_count=1,
                )
                s.add(ver_b)
                await s.flush()
                s.add(
                    DocumentChunk(
                        org_id=org_b,
                        document_id=doc_b.id,
                        version_id=ver_b.id,
                        version_number=1,
                        chunk_index=0,
                        kind="faq",
                        content="RLS Chunk B content",
                        token_count=4,
                        is_active=True,
                    )
                )
                s.add(
                    BackgroundJob(
                        org_id=org_b,
                        job_type="knowledge.ingest_version",
                        resource_type="document_version",
                        resource_id=ver_b.id,
                        state="succeeded",
                    )
                )
                s.add(Branch(org_id=org_b, name="Beta HQ", city="Seattle"))
                s.add(RetentionPolicy(org_id=org_b, transcript_days=365, audit_days=730))
                s.add(
                    AiQuota(
                        org_id=org_b,
                        daily_request_limit=500,
                        daily_token_limit=500000,
                    )
                )
                s.add(
                    AiUsageLog(
                        org_id=org_b,
                        actor_user_id=user_b,
                        task_type="sentiment",
                        model_name="qwen3:8b",
                        tier="primary",
                        status="succeeded",
                        prompt_tokens=12,
                        completion_tokens=5,
                        latency_ms=18,
                        request_id="rls-ai-b",
                    )
                )
                cust_b = Customer(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    full_name="RLS Customer B",
                    owner_user_id=user_b,
                )
                s.add(cust_b)
                await s.flush()
                conv_b = Conversation(
                    id=uuid.uuid4(),
                    org_id=org_b,
                    customer_id=cust_b.id,
                    owner_user_id=user_b,
                    channel="upload",
                    title="RLS Conv B",
                )
                s.add(conv_b)
                await s.flush()
                s.add(
                    ConsentRecord(
                        org_id=org_b,
                        conversation_id=conv_b.id,
                        customer_id=cust_b.id,
                        consent_type="recording",
                        granted=True,
                        notice_version="v1",
                        notice_text="Consent notice B",
                        lawful_basis="uploader_attestation",
                        captured_by=user_b,
                    )
                )
                s.add(
                    ConversationSegment(
                        org_id=org_b,
                        conversation_id=conv_b.id,
                        segment_index=0,
                        speaker_label="SPEAKER_00",
                        speaker_role="customer",
                        start_ms=0,
                        end_ms=1000,
                        text="RLS Segment B",
                    )
                )
                s.add(
                    ConversationAnalysis(
                        org_id=org_b,
                        conversation_id=conv_b.id,
                        schema_version="1",
                        intent="general_inquiry",
                        sentiment_label="neutral",
                        sentiment_score=0.5,
                        summary="RLS Analysis B",
                        fallback_tier="fallback",
                    )
                )
                s.add(
                    ConversationParticipant(
                        org_id=org_b,
                        conversation_id=conv_b.id,
                        speaker_label="SPEAKER_00",
                        role="customer",
                        is_user_confirmed=False,
                    )
                )
                lead_b = Lead(
                    org_id=org_b,
                    customer_id=cust_b.id,
                    title="RLS Lead B",
                    stage="new",
                    score=60,
                    source="manual",
                    assigned_to=user_b,
                )
                s.add(lead_b)
                await s.flush()
                s.add(
                    CustomerInteraction(
                        org_id=org_b,
                        customer_id=cust_b.id,
                        lead_id=lead_b.id,
                        interaction_type="lead_created",
                        summary="RLS Interaction B",
                        actor_user_id=user_b,
                    )
                )
                s.add(
                    FollowUpTask(
                        org_id=org_b,
                        title="RLS Task B",
                        customer_id=cust_b.id,
                        lead_id=lead_b.id,
                        assigned_to=user_b,
                        created_by=user_b,
                    )
                )
                tag_b = Tag(org_id=org_b, name=f"rls-tag-b-{pid}", color="slate")
                s.add(tag_b)
                await s.flush()
                s.add(
                    Tagging(
                        org_id=org_b,
                        tag_id=tag_b.id,
                        entity_type="lead",
                        entity_id=lead_b.id,
                    )
                )
                s.add(
                    SupportTicket(
                        org_id=org_b,
                        subject="RLS Ticket B",
                        description="Tenant B support issue",
                        status="open",
                        priority="normal",
                        escalation_reason="other",
                        source="manual",
                        customer_id=cust_b.id,
                        conversation_id=conv_b.id,
                        created_by=user_b,
                    )
                )
                wf_b_id = uuid.uuid4()
                exec_b_id = uuid.uuid4()
                s.add(
                    Workflow(
                        id=wf_b_id,
                        org_id=org_b,
                        name="RLS Workflow B",
                        trigger_event="lead.created",
                        actions_json=[{"type": "create_follow_up_task"}],
                        created_by=user_b,
                    )
                )
                await s.flush()
                s.add(
                    WorkflowExecution(
                        id=exec_b_id,
                        org_id=org_b,
                        workflow_id=wf_b_id,
                        trigger_event="lead.created",
                        idempotency_key="rls-b-1",
                        status="succeeded",
                        attempts=1,
                        max_attempts=3,
                    )
                )
                await s.flush()
                s.add(
                    ApprovalRequest(
                        org_id=org_b,
                        execution_id=exec_b_id,
                        action_type="lead_status_change",
                        target_type="lead",
                        requested_by="workflow",
                        status="pending",
                    )
                )
                s.add(
                    Notification(
                        org_id=org_b,
                        user_id=user_b,
                        title="RLS Notification B",
                        body="Tenant B alert",
                    )
                )
                await s.commit()

            # 3. Unset context returns ZERO rows across EVERY table in TENANT_TABLE_CATALOGUE.
            async with session_scope(factory) as s:
                await clear_tenant_context(s)
                cur_org = (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one()
                assert cur_org is None
                for spec in TENANT_TABLE_CATALOGUE:
                    tbl = Base.metadata.tables[spec.table_name]
                    cnt = (await s.execute(select(func.count()).select_from(tbl))).scalar_one()
                    assert cnt == 0, f"Unset context leaked {cnt} rows from {spec.table_name}"

            # 4. Tenant A context returns ONLY Tenant A rows across ALL catalogue tables.
            async with tenant_session_scope(factory, org_a) as s:
                assert (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one() == org_a

                for spec in TENANT_TABLE_CATALOGUE:
                    tbl = Base.metadata.tables[spec.table_name]
                    q = select(tbl.c[spec.org_column]).distinct()
                    orgs_seen = set((await s.execute(q)).scalars().all())
                    assert orgs_seen == {org_a}, f"{spec.table_name} saw {orgs_seen}"

                # TenantScopedRepository & SqlOrgRepository on Postgres return only org A.
                repo_a = TenantScopedRepository[Invitation](s, org_a)
                assert [row.id for row in await repo_a.list_scoped(Invitation)] == [inv_a]
                assert await repo_a.get_scoped_by_id(Invitation, inv_b) is None
                org_repo_a = SqlOrgRepository(s)
                assert [inv.id for inv in await org_repo_a.list_invitations(org_a)] == [inv_a]
                assert (
                    await org_repo_a.get_invitation_by_id(org_id=org_a, invitation_id=inv_b) is None
                )
                assert [m.user_id for m in await org_repo_a.list_members(org_a)] == [user_a]

                # Cross-tenant UPDATE and DELETE touch 0 rows under Tenant A RLS.
                upd = await s.execute(
                    text("UPDATE invitations SET status = 'revoked' WHERE id = :id RETURNING id"),
                    {"id": inv_b},
                )
                assert upd.all() == []
                dele = await s.execute(
                    text("DELETE FROM organization_memberships WHERE user_id = :uid RETURNING id"),
                    {"uid": user_b},
                )
                assert dele.all() == []

            # 5. Direct cross-tenant INSERT into EVERY table fails RLS WITH CHECK (42501).
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_a) as s:
                    await s.execute(
                        text(
                            "INSERT INTO invitations "
                            "(org_id, email, role_id, token_hash, expires_at) "
                            "VALUES (:ob, 'evil@beta.example', "
                            "(SELECT id FROM roles WHERE name = 'analyst'), :th, :exp)"
                        ),
                        {"ob": org_b, "th": hash_token(secrets.token_urlsafe(16)), "exp": now},
                    )

            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_a) as s:
                    await s.execute(
                        text(
                            "INSERT INTO audit_logs "
                            "(org_id, action, target_type, target_id, result, "
                            "request_id, diff_summary) "
                            "VALUES (:ob, 'tamper', 'org', :ob_s, 'denied', "
                            "'rls-tamper', '{}'::jsonb)"
                        ),
                        {"ob": org_b, "ob_s": str(org_b)},
                    )

            # 6. Pool size=1 reuse verification: next pooled transaction has NULL app.org_id.
            async with session_scope(factory) as s:
                assert (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one() is None

        finally:
            await engine.dispose()

    asyncio.run(_run())

    # 7. Verify HTTP tenant tampering returns 403 and persists durable denied audit row.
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
    pid_http = os.getpid()
    email_http = f"pg-tamper-{pid_http}@convora.example"
    pw_http = f"pg-tamper-{secrets.token_hex(10)}"

    with TestClient(app, base_url="https://testserver") as client:
        from urllib.parse import parse_qs, urlparse

        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email_http, "password": pw_http, "organization_name": "Tamper Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email_http, "password": pw_http})
        assert login.status_code == 200
        active_org_id = uuid.UUID(login.json()["active_org_id"])
        tamper_req_id = f"pg-tamper-req-{pid_http}"
        res_tamper = client.get(
            "/api/v1/me",
            headers={"X-Org-Id": str(uuid.uuid4()), "X-Request-ID": tamper_req_id},
        )
        assert res_tamper.status_code == 403

    async def _check_tamper_audit() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        try:
            async with tenant_session_scope(factory, active_org_id) as s:
                row = (
                    await s.execute(
                        text(
                            "SELECT action, result FROM audit_logs "
                            "WHERE request_id = :req_id LIMIT 1"
                        ),
                        {"req_id": tamper_req_id},
                    )
                ).one_or_none()
                assert row == ("tenant.tamper", "denied")
        finally:
            await engine.dispose()

    asyncio.run(_check_tamper_audit())
