"""PostgreSQL 16 integration test for CNV-029 Sales Copilot quota & usage log durability."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMGenerateRequest,
    LLMGenerateResult,
)
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import ModelRouter, SqlAiUsageRepository
from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.conversations.analysis import get_model_router
from app.core.db import create_session_factory, session_scope
from app.core.models import AiQuota, AiUsageLog, ConversationSegment
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app


def test_cnv029_postgres_http_sales_copilot_quota_and_usage_durability() -> None:
    """Verify GET /suggestions durably commits ai_quotas & ai_usage_logs in a fresh PG session."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-029 PG test.")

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

    async def _convora_db() -> object:
        eng = app.state.db_engine
        if id(eng.sync_engine) not in hooked:
            hooked.add(id(eng.sync_engine))

            @event.listens_for(eng.sync_engine, "begin")
            def _enforce(conn: Connection) -> None:
                conn.execute(text("SET LOCAL ROLE convora_app"))

        async with session_scope(app.state.db_session_factory) as session:
            yield session

    class _MockCopilotAdapter:
        provider_name = "gemini"

        async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
            recs = []
            for line in request.user_prompt.splitlines():
                if "product_id=" in line and " sku=" in line and " name=" in line:
                    after_pid = line.split("product_id=", 1)[1]
                    pid, rest = after_pid.split(" sku=", 1)
                    sku = rest.split(" name=", 1)[0].strip()
                    recs.append(
                        {
                            "product_id": pid.strip(),
                            "sku": sku,
                            "name": "NovaPhone PG",
                            "verified_price": "USD 450.00",
                            "reason": "Matches budget criteria.",
                            "sources": [f"product:{pid.strip()}"],
                        }
                    )
                    break
            return LLMGenerateResult(
                text=json.dumps(
                    {
                        "ai_reply": "We recommend NovaPhone PG at USD 450.00.",
                        "next_questions": ["Which storage variant would you prefer?"],
                        "objection_handling": "",
                        "product_recommendation": recs,
                        "escalation_note": "",
                    }
                ),
                model=request.model,
                provider="gemini",
            )

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(healthy=True, provider="gemini", model=model)

    def _pg_router(session: AsyncSession = Depends(get_db_session)) -> ModelRouter:
        adapter = _MockCopilotAdapter()
        return ModelRouter(
            settings=settings,
            primary_adapter=adapter,  # type: ignore[arg-type]
            secondary_adapter=adapter,  # type: ignore[arg-type]
            config_repo=StaticModelConfigRepository(settings=settings),
            usage_repo=SqlAiUsageRepository(session),
        )

    app.dependency_overrides[get_db_session] = _convora_db  # type: ignore[assignment]
    app.dependency_overrides[get_model_router] = _pg_router
    email = f"pg-cop-029-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"CopPass!{secrets.token_hex(6)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "PG Copilot Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login.status_code == 200
        org_id = uuid.UUID(login.json()["active_org_id"])
        headers = {"X-CSRF-Token": login.json()["csrf_token"], "Origin": "https://testserver"}

        p_res = client.post(
            "/api/v1/products",
            json={
                "kind": "product",
                "sku": "PG-COP-01",
                "name": "NovaPhone PG",
                "description": "5G phone",
                "price": "450.00",
                "currency": "USD",
                "attributes": {"category": "phones", "summary": "5G phone"},
            },
            headers=headers,
        )
        assert p_res.status_code == 201, p_res.text
        prod_id = p_res.json()["id"]

        conv_id = uuid.UUID(
            client.post(
                "/api/v1/conversations",
                json={"channel": "upload", "title": "PG Copilot Call"},
                headers=headers,
            ).json()["id"]
        )

        async def _seed_seg() -> None:
            seed_eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

            @event.listens_for(seed_eng.sync_engine, "begin")
            def _enforce_seed(conn: Connection) -> None:
                conn.execute(text("SET LOCAL ROLE convora_app"))

            seed_factory = create_session_factory(seed_eng)
            try:
                async with tenant_session_scope(seed_factory, org_id) as s:
                    s.add(
                        ConversationSegment(
                            org_id=org_id,
                            conversation_id=conv_id,
                            segment_index=0,
                            speaker_label="SPEAKER_00",
                            speaker_role="customer",
                            start_ms=0,
                            end_ms=2000,
                            text="Looking for NovaPhone under $500.",
                        )
                    )
                    await s.commit()
            finally:
                await seed_eng.dispose()

        asyncio.run(_seed_seg())

        sug = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert sug.status_code == 200, sug.text
        body = sug.json()
        assert body["suggestions"]["product_recommendation"][0]["product_id"] == prod_id
        assert body["suggestions"]["product_recommendation"][0]["verified_price"] == "USD 450.00"
        assert body["lead_draft"]["draft_only"] is True

    # Verify ai_quotas & ai_usage_logs durably persisted in a BRAND NEW DB session
    async def _verify_persisted() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                q = (
                    await s.execute(select(AiQuota).where(AiQuota.org_id == org_id))
                ).scalar_one()
                assert q.requests_used_today == 1
                logs = (
                    await s.execute(
                        select(AiUsageLog).where(
                            AiUsageLog.org_id == org_id,
                            AiUsageLog.task_type == "sales_suggestions",
                        )
                    )
                ).scalars().all()
                assert len(logs) == 1
                assert logs[0].tier == "primary"
                assert logs[0].status == "succeeded"
        finally:
            await eng.dispose()

    asyncio.run(_verify_persisted())
