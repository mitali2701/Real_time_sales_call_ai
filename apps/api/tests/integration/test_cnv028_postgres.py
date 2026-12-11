"""PostgreSQL 16 integration tests for CNV-028 conversation_analysis RLS, HTTP durability & PII."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.adapters.base import LLMGenerateRequest, LLMGenerateResult
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import ModelRouter, SqlAiUsageRepository
from app.ai.schemas.tasks import (
    ConversationAnalysisV1Out,
    EntitiesOut,
    ProvenanceOut,
    SentimentOut,
)
from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.conversations.analysis import SqlConversationAnalysisRepository
from app.core.db import create_session_factory, session_scope
from app.core.models import Conversation, ConversationAnalysis, ConversationSegment
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS is not set; skipping PostgreSQL 16 CNV-028 test.")
    return dsn


def test_cnv028_postgres_conversation_analysis_rls_http_durability_and_pii() -> None:
    """Verify conversation_analysis RLS, HTTP commit persistence & masked stored PII in PG 16."""
    dsn = _get_migration_dsn()
    now = datetime.now(UTC)

    async def _run_rls() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text(
                        "INSERT INTO organizations (id, name, industry, status, plan) "
                        "VALUES (:a, 'ConvOrgA', 'general', 'active', 'starter'), "
                        "(:b, 'ConvOrgB', 'general', 'active', 'starter')"
                    ),
                    {"a": org_a, "b": org_b},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_a) as s:
                conv_a = Conversation(org_id=org_a, channel="upload", status="transcribed")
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
                await repo.commit()
                conv_a_id = conv_a.id

            async with tenant_session_scope(factory, org_b) as s:
                repo_b = SqlConversationAnalysisRepository(s)
                assert await repo_b.get_analysis_for_conversation(
                    org_id=org_b, conversation_id=conv_a_id
                ) is None
        finally:
            await engine.dispose()

    asyncio.run(_run_rls())

    # End-to-end HTTP POST /analyze backed by real PostgreSQL 16 + persisted PII masking check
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

    app.dependency_overrides[get_db_session] = _convora_db  # type: ignore[assignment]
    email = f"pg-an-028-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"AnPass!{secrets.token_hex(6)}"

    class _PiiEchoAdapter:
        async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
            payload = {
                "schema_version": "1",
                "sentiment": {"label": "positive", "score": 0.9},
                "intent": "general_inquiry",
                "entities": {
                    "product": ["SUV 4532-0151-1283-0366"],
                    "price": ["$35000"],
                    "feature": ["SSN 123-45-6789"],
                    "budget": "$35000",
                    "dates": ["tomorrow"],
                },
                "requirements": ["Confirm card 4532-0151-1283-0366"],
                "objections": ["Worried about SSN 123-45-6789"],
                "summary": "Summary 4532-0151-1283-0366 and 123-45-6789.",
                "ai_reply": "Happy to help.",
                "next_questions": ["Confirm SSN 123-45-6789?"],
                "objection_handling": "",
                "product_recommendation": [],
            }
            return LLMGenerateResult(
                model=request.model,
                digest="sha256:pg28",
                text=json.dumps(payload),
                parsed_json=payload,
                prompt_tokens=50,
                completion_tokens=40,
                latency_ms=25,
            )

        async def health(self) -> Any:
            return {"healthy": True}

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "PG Analysis Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login.status_code == 200
        org_id = uuid.UUID(login.json()["active_org_id"])
        headers = {"X-CSRF-Token": login.json()["csrf_token"], "Origin": "https://testserver"}

        conv_id = uuid.UUID(
            client.post(
                "/api/v1/conversations",
                json={"channel": "upload", "title": "PG Analyze Call"},
                headers=headers,
            ).json()["id"]
        )

        # Seed a transcript segment directly in PG using an isolated engine/event loop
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
                            text="Looking for an SUV tomorrow.",
                        )
                    )
                    await s.commit()
            finally:
                await seed_eng.dispose()

        asyncio.run(_seed_seg())

        # Override get_model_router to use _PiiEchoAdapter backed by real SqlAiUsageRepository
        from app.conversations.analysis import get_model_router

        def _pg_scripted_router(session: Any = Depends(get_db_session)) -> ModelRouter:
            return ModelRouter(
                settings=settings,
                primary_adapter=_PiiEchoAdapter(),  # type: ignore[arg-type]
                config_repo=StaticModelConfigRepository(settings=settings),
                usage_repo=SqlAiUsageRepository(session),
            )

        app.dependency_overrides[get_model_router] = _pg_scripted_router
        res = client.post(f"/api/v1/conversations/{conv_id}/analyze", headers=headers)
        assert res.status_code == 200, res.text

    # Verify in a BRAND NEW DB session that persisted PG row has zero raw PII & status='analyzed'
    async def _verify_persisted() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                conv = (
                    await s.execute(select(Conversation).where(Conversation.id == conv_id))
                ).scalar_one()
                assert conv.status == "analyzed"
                row = (
                    await s.execute(
                        select(ConversationAnalysis).where(
                            ConversationAnalysis.conversation_id == conv_id
                        )
                    )
                ).scalar_one()
                persisted_blob = json.dumps(
                    {
                        "summary": row.summary,
                        "entities": row.entities_json,
                        "requirements": row.requirements_json,
                        "objections": row.objections_json,
                        "payload": row.analysis_payload,
                    }
                )
                assert "4532-0151-1283-0366" not in persisted_blob
                assert "123-45-6789" not in persisted_blob
                assert "[MASKED_CARD]" in persisted_blob
                assert "[MASKED_ID]" in persisted_blob
        finally:
            await eng.dispose()

    asyncio.run(_verify_persisted())
