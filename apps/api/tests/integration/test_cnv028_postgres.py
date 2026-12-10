"""PostgreSQL 16 integration test for CNV-028 conversation_analysis FORCE RLS isolation."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.schemas.tasks import (
    ConversationAnalysisV1Out,
    EntitiesOut,
    ProvenanceOut,
    SentimentOut,
)
from app.conversations.analysis import SqlConversationAnalysisRepository
from app.core.db import create_session_factory, session_scope
from app.core.models import Conversation


def _get_app_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_APP", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_APP is not set; skipping PostgreSQL 16 CNV-028 test.")
    return dsn


@pytest.mark.anyio
async def test_cnv028_postgres_conversation_analysis_rls() -> None:
    """Verify conversation_analysis rows are strictly tenant-isolated under convora_app RLS."""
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
                    "VALUES (:a, 'ConvOrgA', 'general', 'active', 'starter'), "
                    "(:b, 'ConvOrgB', 'general', 'active', 'starter')"
                ),
                {"a": org_a, "b": org_b},
            )
            await s.execute(
                text("SELECT set_config('app.org_id', :oid, true)"), {"oid": str(org_a)}
            )
            conv_a = Conversation(org_id=org_a, source="upload", status="transcribed")
            s.add(conv_a)
            await s.flush()

            repo = SqlConversationAnalysisRepository(s)
            sample = ConversationAnalysisV1Out(
                schema_version="1",
                sentiment=SentimentOut(label="positive", score=0.8),
                intent="general_inquiry",
                entities=EntitiesOut(),
                summary="Tenant A analysis",
                provenance=ProvenanceOut(model="deterministic_rules", tier="fallback"),
            )
            await repo.upsert_analysis(
                org_id=org_a, conversation_id=conv_a.id, analysis=sample, now=now
            )
            found_a = await repo.get_analysis_for_conversation(
                org_id=org_a, conversation_id=conv_a.id
            )
            assert found_a is not None and found_a.summary == "Tenant A analysis"

            found_cross = await repo.get_analysis_for_conversation(
                org_id=org_b, conversation_id=conv_a.id
            )
            assert found_cross is None
            await s.rollback()
    finally:
        await engine.dispose()
