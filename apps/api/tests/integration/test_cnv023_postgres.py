"""PostgreSQL 16 integration verification for CNV-023 seeded model_configs."""

from __future__ import annotations

import asyncio
import os

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.adapters.repository import SqlModelConfigRepository
from app.core.db import create_session_factory, session_scope


def test_cnv023_postgres_model_configs_seeded_and_least_privilege() -> None:
    """Verify seeded model_configs rows are readable by convora_app and read-only."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-023 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        try:
            async with session_scope(factory) as s:
                repo = SqlModelConfigRepository(s)
                configs = await repo.list_configs()
                task_names = {c.task_type for c in configs}
                assert {
                    "intent",
                    "sentiment",
                    "conversation_analysis",
                    "sales_suggestions",
                    "health_probe",
                }.issubset(task_names)

                conv_cfg = await repo.get_for_task("conversation_analysis")
                assert conv_cfg is not None
                assert conv_cfg.primary_model == "qwen3:8b"

            with pytest.raises(DBAPIError):
                async with session_scope(factory) as s:
                    await s.execute(
                        text(
                            "INSERT INTO model_configs "
                            "(task_type, primary_model, secondary_model) "
                            "VALUES ('tamper', 'm1', 'm2')"
                        )
                    )
        finally:
            await engine.dispose()

    asyncio.run(_run())
