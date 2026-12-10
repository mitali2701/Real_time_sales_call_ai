"""PostgreSQL 16 integration tests for CNV-026 conversation_segments RLS & cascade."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.consent.repository import SqlConsentRepository
from app.core.db import create_session_factory, session_scope
from app.core.models import ConversationSegment
from app.core.tenancy import tenant_session_scope
from app.speech.repository import SqlSpeechRepository
from app.speech.transcriber import TranscribedSegment, WordTimestamp


def test_cnv026_postgres_segments_rls_and_conversation_cascade() -> None:
    """Verify conversation_segments enforces RLS and cascades cleanly on conversation delete."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-026 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        now = datetime.now(UTC)
        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text(
                        "INSERT INTO organizations (id, name) VALUES "
                        "(:oa, 'Speech Org A'), (:ob, 'Speech Org B')"
                    ),
                    {"oa": org_a, "ob": org_b},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_a) as s:
                c_repo = SqlConsentRepository(s)
                s_repo = SqlSpeechRepository(s)
                conv = await c_repo.create_conversation(
                    org_id=org_a,
                    customer_id=None,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Speech Conv",
                    language="en",
                    expires_at=now + timedelta(days=30),
                    now=now,
                )
                await s_repo.replace_segments(
                    org_id=org_a,
                    conversation_id=conv.id,
                    segments=[
                        TranscribedSegment(
                            segment_index=0,
                            start_ms=0,
                            end_ms=1200,
                            text="Hello from org A",
                            confidence=0.95,
                            words=(WordTimestamp("Hello", 0, 400, 0.98),),
                        )
                    ],
                    append=False,
                    now=now,
                )
                conv_id = conv.id
                await s.commit()

            async with tenant_session_scope(factory, org_b) as s:
                seen_b = (await s.execute(select(ConversationSegment))).scalars().all()
                assert all(seg.org_id == org_b for seg in seen_b)

            async with tenant_session_scope(factory, org_a) as s:
                c_repo = SqlConsentRepository(s)
                deleted, _ = await c_repo.delete_conversation_cascade(org_a, conv_id)
                assert deleted is True
                remaining = (
                    await s.execute(
                        select(ConversationSegment).where(
                            ConversationSegment.conversation_id == conv_id
                        )
                    )
                ).scalars().all()
                assert remaining == []
        finally:
            await engine.dispose()

    asyncio.run(_run())
