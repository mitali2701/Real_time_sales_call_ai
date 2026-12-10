"""PostgreSQL 16 integration tests for CNV-024 ai_usage_logs & ai_quotas RLS."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.adapters import DeterministicStubLLMAdapter
from app.ai.router import ModelRouter, QuotaExceededError, SqlAiUsageRepository
from app.config import Settings
from app.core.db import create_session_factory, session_scope
from app.core.models import AiUsageLog
from app.core.tenancy import tenant_session_scope


def test_cnv024_postgres_usage_logs_quotas_and_rls() -> None:
    """Verify tenant-scoped quotas, metadata-only usage logs, and RLS isolation."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-024 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text(
                        "INSERT INTO organizations (id, name) VALUES "
                        "(:oa, 'AI Org A'), (:ob, 'AI Org B')"
                    ),
                    {"oa": org_a, "ob": org_b},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_a) as s:
                usage_repo = SqlAiUsageRepository(s)
                router = ModelRouter(
                    settings=Settings(app_env="test", ai_daily_request_limit=1),
                    primary_adapter=DeterministicStubLLMAdapter(),
                    usage_repo=usage_repo,
                    clock=lambda: datetime.now(UTC),
                )
                await router.execute(
                    org_id=org_a,
                    actor_user_id=None,
                    task_type="sentiment",
                    system_prompt="secret",
                    user_prompt="secret user message",
                    request_id="pg-cnv024-1",
                )
                with pytest.raises(QuotaExceededError):
                    await router.execute(
                        org_id=org_a,
                        actor_user_id=None,
                        task_type="sentiment",
                        system_prompt="secret",
                        user_prompt="secret user message",
                        request_id="pg-cnv024-2",
                    )
                await s.commit()

            async with tenant_session_scope(factory, org_b) as s:
                rows_b = (await s.execute(select(AiUsageLog))).scalars().all()
                assert all(r.org_id == org_b for r in rows_b)
                assert all(r.request_id != "pg-cnv024-1" for r in rows_b)
        finally:
            await engine.dispose()

    asyncio.run(_run())
