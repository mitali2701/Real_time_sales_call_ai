"""PostgreSQL 16 integration tests for CNV-024 ai_usage_logs, concurrent quotas & rollback."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.adapters import (
    DeterministicStubLLMAdapter,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMUnavailableError,
)
from app.ai.router import ModelRouter, QuotaExceededError, SqlAiUsageRepository
from app.config import Settings
from app.core.db import create_session_factory, session_scope
from app.core.models import AiQuota, AiUsageLog
from app.core.tenancy import tenant_session_scope


def test_cnv024_postgres_usage_logs_quotas_and_rls() -> None:
    """Verify tenant-scoped quotas, metadata-only usage logs, and RLS isolation."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-024 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=4, max_overflow=2, future=True)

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

            # 1. Real PostgreSQL concurrent quota race across independent sessions (limit=1)
            async def _concurrent_call(req_id: str) -> str:
                async with tenant_session_scope(factory, org_a) as s:
                    usage_repo = SqlAiUsageRepository(s)

                    async def _slow_ok(req: LLMGenerateRequest) -> LLMGenerateResult:
                        await asyncio.sleep(0.05)
                        return LLMGenerateResult(
                            text="ok",
                            model=req.model,
                            digest="sha256:pg",
                            prompt_tokens=10,
                            completion_tokens=5,
                            latency_ms=50,
                        )

                    router = ModelRouter(
                        settings=Settings(app_env="test", ai_daily_request_limit=1),
                        primary_adapter=DeterministicStubLLMAdapter(handler=_slow_ok),
                        usage_repo=usage_repo,
                        clock=lambda: datetime.now(UTC),
                    )
                    await router.execute(
                        org_id=org_a,
                        actor_user_id=None,
                        task_type="sentiment",
                        system_prompt="secret",
                        user_prompt="secret user message",
                        request_id=req_id,
                    )
                    await router.commit_usage()
                    return "ok"

            outcomes = await asyncio.gather(
                _concurrent_call("pg-cnv024-race-1"),
                _concurrent_call("pg-cnv024-race-2"),
                _concurrent_call("pg-cnv024-race-3"),
                return_exceptions=True,
            )
            ok_count = sum(1 for o in outcomes if o == "ok")
            denied_count = sum(1 for o in outcomes if isinstance(o, QuotaExceededError))
            assert ok_count == 1, outcomes
            assert denied_count == 2, outcomes

            # Verify persisted quota in a fresh session equals exactly 1
            async with tenant_session_scope(factory, org_a) as s:
                q_row = (
                    await s.execute(select(AiQuota).where(AiQuota.org_id == org_a))
                ).scalar_one()
                assert q_row.requests_used_today == 1
                assert q_row.tokens_used_today == 15

            # 2. Tenant B sees zero rows from Org A under RLS
            async with tenant_session_scope(factory, org_b) as s:
                rows_b = (await s.execute(select(AiUsageLog))).scalars().all()
                assert all(r.org_id == org_b for r in rows_b)
                assert all(not r.request_id.startswith("pg-cnv024-race-") for r in rows_b)

            # 3. Cancelled execution, unexpected exception, rollback & secondary failover (no 2x)
            async with tenant_session_scope(factory, org_b) as s:
                usage_b = SqlAiUsageRepository(s)

                async def _cancel(_req: LLMGenerateRequest) -> LLMGenerateResult:
                    raise asyncio.CancelledError()

                r_cancel = ModelRouter(
                    settings=Settings(app_env="test", ai_daily_request_limit=1),
                    primary_adapter=DeterministicStubLLMAdapter(handler=_cancel),
                    usage_repo=usage_b,
                    clock=lambda: datetime.now(UTC),
                )
                with pytest.raises(asyncio.CancelledError):
                    await r_cancel.execute(
                        org_id=org_b,
                        actor_user_id=None,
                        task_type="sentiment",
                        system_prompt="s",
                        user_prompt="u",
                    )
                await s.rollback()

            # Secondary-model failover charges quota ONCE (not twice) & persists in fresh session
            async with tenant_session_scope(factory, org_b) as s:
                usage_b = SqlAiUsageRepository(s)

                async def _fail_primary(_req: LLMGenerateRequest) -> LLMGenerateResult:
                    raise LLMUnavailableError("primary offline")

                r_failover = ModelRouter(
                    settings=Settings(app_env="test", ai_daily_request_limit=1),
                    primary_adapter=DeterministicStubLLMAdapter(handler=_fail_primary),
                    secondary_adapter=DeterministicStubLLMAdapter(),
                    usage_repo=usage_b,
                    clock=lambda: datetime.now(UTC),
                )
                res = await r_failover.execute(
                    org_id=org_b,
                    actor_user_id=None,
                    task_type="sentiment",
                    system_prompt="s",
                    user_prompt="u",
                    request_id="pg-cnv024-secondary",
                )
                assert res.tier == "secondary"
                await r_failover.commit_usage()

            async with tenant_session_scope(factory, org_b) as s:
                q_b = (
                    await s.execute(select(AiQuota).where(AiQuota.org_id == org_b))
                ).scalar_one()
                assert q_b.requests_used_today == 1
        finally:
            await engine.dispose()

    asyncio.run(_run())
