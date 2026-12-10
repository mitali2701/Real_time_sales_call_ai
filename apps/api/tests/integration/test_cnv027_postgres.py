"""PostgreSQL 16 integration tests for CNV-027 append-only consent_records & cascades."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.consent.repository import SqlConsentRepository
from app.consent.service import ConsentService
from app.core.db import create_session_factory, session_scope
from app.core.models import ConsentRecord, Conversation
from app.core.tenancy import tenant_session_scope
from app.knowledge.storage import InMemoryFileStorageBackend


def test_cnv027_postgres_consent_append_only_and_cascade() -> None:
    """Verify consent_records blocks UPDATE/DELETE by convora_app while delete cascades."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-027 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_id = uuid.uuid4()
        now = datetime.now(UTC)
        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text("INSERT INTO organizations (id, name) VALUES (:oid, 'PG Consent Org')"),
                    {"oid": org_id},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                cust = await repo.create_customer(
                    org_id=org_id,
                    full_name="PG Subject",
                    email="pg@customer.example",
                    phone="",
                    source="call",
                    owner_user_id=None,
                    now=now,
                )
                conv = await repo.create_conversation(
                    org_id=org_id,
                    customer_id=cust.id,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Consent Call",
                    language="en",
                    expires_at=now + timedelta(days=30),
                    now=now,
                )
                consent_row = await repo.append_consent_record(
                    org_id=org_id,
                    conversation_id=conv.id,
                    customer_id=cust.id,
                    consent_type="recording",
                    granted=True,
                    notice_version="v1",
                    notice_text="Call recording notice.",
                    lawful_basis="customer_affirmative",
                    captured_by=None,
                    now=now,
                    withdrawn_at=None,
                )
                cust_id = cust.id
                consent_id = consent_row.id
                await s.commit()

            # Direct UPDATE or DELETE on consent_records as convora_app is forbidden
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_id) as s:
                    await s.execute(
                        text("UPDATE consent_records SET granted = false WHERE id = :id"),
                        {"id": consent_id},
                    )
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_id) as s:
                    await s.execute(
                        text("DELETE FROM consent_records WHERE id = :id"),
                        {"id": consent_id},
                    )

            # Customer deletion cascades cleanly to conversations & consent_records
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                deleted, conv_count, _keys = await repo.delete_customer_cascade(org_id, cust_id)
                assert deleted is True
                assert conv_count == 1
                remaining_convs = (
                    await s.execute(select(Conversation).where(Conversation.org_id == org_id))
                ).scalars().all()
                remaining_consents = (
                    await s.execute(select(ConsentRecord).where(ConsentRecord.org_id == org_id))
                ).scalars().all()
                assert remaining_convs == []
                assert remaining_consents == []

            # Retention purge removes expired conversations cleanly
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                await repo.create_conversation(
                    org_id=org_id,
                    customer_id=None,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Expired Call",
                    language="en",
                    expires_at=now - timedelta(minutes=5),
                    now=now - timedelta(days=5),
                )
                svc = ConsentService(
                    settings=Settings(app_env="test"),
                    storage=InMemoryFileStorageBackend(),
                )
                summary = await svc.run_retention_purge_for_org(
                    repo=repo,
                    org_id=org_id,
                    actor_user_id=None,
                    request_id="pg-retention-1",
                    client_ip="127.0.0.1",
                    now=now,
                )
                assert summary.deleted_conversations == 1
        finally:
            await engine.dispose()

    asyncio.run(_run())
