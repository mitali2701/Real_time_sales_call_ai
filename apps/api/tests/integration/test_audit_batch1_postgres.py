"""Live PG 16 integration tests for Audit Batch 1 (migration 0022, FKs, retention, roles)."""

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
from app.core.models import (
    CustomerInteraction,
    DocumentVersion,
    FileObject,
    KnowledgeDocument,
    Lead,
    SupportTicket,
)
from app.core.tenancy import tenant_session_scope
from app.knowledge.storage import InMemoryFileStorageBackend


def test_audit_batch1_postgres_composite_fk_deletes_retention_and_roles_privs() -> None:
    """Verify migration 0022 column-targeted SET NULL FKs, KB-safe purge, and roles SELECT-only."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping Audit Batch 1 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_id = uuid.uuid4()
        now = datetime.now(UTC)
        old_ts = now - timedelta(days=90)

        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text("INSERT INTO organizations (id, name) VALUES (:oid, 'Audit B1 Org')"),
                    {"oid": org_id},
                )
                await s.commit()

            # 1. roles table is SELECT-only for convora_app
            with pytest.raises(DBAPIError):
                async with session_scope(factory) as s:
                    await s.execute(
                        text("INSERT INTO roles (id, name) VALUES (:id, 'rogue_role')"),
                        {"id": uuid.uuid4()},
                    )

            # 2. Seed customer, conversation (with audio), lead, interaction, ticket, & old KB doc
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                cust = await repo.create_customer(
                    org_id=org_id,
                    full_name="Audit Subject",
                    email="audit-subject@example.com",
                    phone="+15551112222",
                    source="call",
                    owner_user_id=None,
                    now=now,
                )
                audio_f = FileObject(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    storage_key=f"org/{org_id}/knowledge/old-audio.wav",
                    original_filename="old-audio.wav",
                    content_type="audio/wav",
                    size_bytes=128,
                    sha256="a" * 64,
                    created_at=old_ts,
                    expires_at=now - timedelta(hours=1),
                )
                kb_f = FileObject(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    storage_key=f"org/{org_id}/knowledge/old-kb.txt",
                    original_filename="old-kb.txt",
                    content_type="text/plain",
                    size_bytes=64,
                    sha256="b" * 64,
                    created_at=old_ts,
                    expires_at=None,
                )
                s.add_all([audio_f, kb_f])
                await s.flush()

                kb_doc = KnowledgeDocument(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    title="Permanent Policy",
                    kind="policy",
                    language="en",
                    status="indexed",
                    created_at=old_ts,
                    updated_at=old_ts,
                )
                s.add(kb_doc)
                await s.flush()
                kb_ver = DocumentVersion(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    document_id=kb_doc.id,
                    version_number=1,
                    file_object_id=kb_f.id,
                    status="indexed",
                    is_active=True,
                    created_at=old_ts,
                )
                s.add(kb_ver)

                conv = await repo.create_conversation(
                    org_id=org_id,
                    customer_id=cust.id,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="Active Call With Expired Audio",
                    language="en",
                    expires_at=now + timedelta(days=90),
                    now=now,
                )
                await repo.update_conversation_audio(
                    org_id=org_id,
                    conversation_id=conv.id,
                    audio_file_object_id=audio_f.id,
                    duration_seconds=30,
                    status="transcribed",
                    now=now,
                )
                # Consent record with contractual_notice basis succeeds against CHECK constraint
                await repo.append_consent_record(
                    org_id=org_id,
                    conversation_id=conv.id,
                    customer_id=cust.id,
                    consent_type="recording",
                    granted=True,
                    notice_version="v1",
                    notice_text="Notice",
                    lawful_basis="contractual_notice",
                    captured_by=None,
                    now=now,
                    withdrawn_at=None,
                )

                lead = Lead(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    customer_id=cust.id,
                    title="Linked Deal",
                    stage="new",
                    score=75,
                    source="call",
                    created_from_conversation=conv.id,
                )
                s.add(lead)
                await s.flush()

                interaction = CustomerInteraction(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    customer_id=cust.id,
                    lead_id=lead.id,
                    conversation_id=conv.id,
                    interaction_type="lead_created",
                    summary="Created from call",
                )
                ticket = SupportTicket(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    customer_id=cust.id,
                    conversation_id=conv.id,
                    subject="Escalated Question",
                    description="Needs callback",
                    status="open",
                    priority="normal",
                )
                s.add_all([interaction, ticket])
                await s.commit()

                conv_id = conv.id
                cust_id = cust.id
                lead_id = lead.id
                ticket_id = ticket.id
                kb_file_id = kb_f.id
                audio_file_id = audio_f.id

            # 3. Retention purge removes expired audio (without FK crash) & preserves KB doc
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                svc = ConsentService(
                    settings=Settings(app_env="test"),
                    storage=InMemoryFileStorageBackend(),
                )
                summary = await svc.run_retention_purge_for_org(
                    repo=repo,
                    org_id=org_id,
                    actor_user_id=None,
                    request_id="pg-b1-ret",
                    client_ip="127.0.0.1",
                    now=now,
                )
                assert summary.deleted_conversations == 0
                assert summary.deleted_audio_files == 1
                assert (
                    await s.execute(select(FileObject).where(FileObject.id == kb_file_id))
                ).scalar_one_or_none() is not None
                assert (
                    await s.execute(select(FileObject).where(FileObject.id == audio_file_id))
                ).scalar_one_or_none() is None

            # 4. Deleting conversation detaches Lead, Interaction, SupportTicket cleanly (no 23502)
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                deleted, _ = await repo.delete_conversation_cascade(org_id, conv_id)
                assert deleted is True
                await s.commit()

            async with tenant_session_scope(factory, org_id) as s:
                lead_row = (
                    await s.execute(select(Lead).where(Lead.id == lead_id))
                ).scalar_one()
                assert lead_row.org_id == org_id
                assert lead_row.created_from_conversation is None

                ticket_row = (
                    await s.execute(select(SupportTicket).where(SupportTicket.id == ticket_id))
                ).scalar_one()
                assert ticket_row.org_id == org_id
                assert ticket_row.conversation_id is None

            # 5. Customer deletion detaches SupportTicket cleanly (no 23502)
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                deleted_cust, _, _ = await repo.delete_customer_cascade(org_id, cust_id)
                assert deleted_cust is True
                await s.commit()

            async with tenant_session_scope(factory, org_id) as s:
                ticket_row = (
                    await s.execute(select(SupportTicket).where(SupportTicket.id == ticket_id))
                ).scalar_one()
                assert ticket_row.org_id == org_id
                assert ticket_row.customer_id is None
        finally:
            await engine.dispose()

    asyncio.run(_run())
