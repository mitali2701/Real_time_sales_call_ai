"""PostgreSQL 16 integration test for CNV-030 conversation_participants FORCE RLS isolation."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.db import create_session_factory, session_scope
from app.core.models import Conversation
from app.speech.diarization import SqlParticipantRepository


def _get_app_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_APP", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_APP is not set; skipping PostgreSQL 16 CNV-030 test.")
    return dsn


@pytest.mark.anyio
async def test_cnv030_postgres_conversation_participants_rls() -> None:
    """Verify conversation_participants rows are strictly tenant-isolated under convora_app RLS."""
    dsn = _get_app_dsn()
    engine = create_async_engine(dsn, pool_pre_ping=True)
    factory = create_session_factory(engine)
    now = datetime.now(UTC)

    try:
        async with session_scope(factory) as s:
            org_a = uuid.uuid4()
            org_b = uuid.uuid4()
            await s.execute(
                text(
                    "INSERT INTO organizations (id, name, industry, status, plan) "
                    "VALUES (:a, 'DiarPgA', 'general', 'active', 'starter'), "
                    "(:b, 'DiarPgB', 'general', 'active', 'starter')"
                ),
                {"a": org_a, "b": org_b},
            )
            await s.execute(
                text("SELECT set_config('app.org_id', :oid, true)"), {"oid": str(org_a)}
            )
            conv_a = Conversation(org_id=org_a, source="upload", status="transcribed")
            s.add(conv_a)
            await s.flush()

            repo = SqlParticipantRepository(s)
            await repo.upsert_participant_roles(
                org_id=org_a,
                conversation_id=conv_a.id,
                updates=[("SPEAKER_00", "customer", True, None, None)],
                now=now,
            )
            parts_a = await repo.list_participants(org_id=org_a, conversation_id=conv_a.id)
            assert len(parts_a) == 1 and parts_a[0].role == "customer"

            parts_cross = await repo.list_participants(org_id=org_b, conversation_id=conv_a.id)
            assert parts_cross == []
            await s.rollback()
    finally:
        await engine.dispose()
