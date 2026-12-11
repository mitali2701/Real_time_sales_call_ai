"""PostgreSQL 16 integration tests for CNV-030 conversation_participants RLS & HTTP durability."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.core.db import create_session_factory, session_scope
from app.core.models import Conversation, ConversationParticipant, ConversationSegment
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app
from app.speech.diarization import SqlParticipantRepository


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS is not set; skipping PostgreSQL 16 CNV-030 test.")
    return dsn


def test_cnv030_postgres_conversation_participants_rls_and_http_durability() -> None:
    """Verify conversation_participants RLS & HTTP PATCH /speakers persistence in PG 16."""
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
                        "VALUES (:a, 'DiarPgA', 'general', 'active', 'starter'), "
                        "(:b, 'DiarPgB', 'general', 'active', 'starter')"
                    ),
                    {"a": org_a, "b": org_b},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_a) as s:
                conv_a = Conversation(org_id=org_a, channel="upload", status="transcribed")
                s.add(conv_a)
                await s.flush()

                repo = SqlParticipantRepository(s)
                await repo.upsert_participant_roles(
                    org_id=org_a,
                    conversation_id=conv_a.id,
                    updates=[("SPEAKER_00", "customer", True, None, None)],
                    now=now,
                )
                await repo.commit()
                conv_a_id = conv_a.id

            async with tenant_session_scope(factory, org_b) as s:
                repo_b = SqlParticipantRepository(s)
                assert (
                    await repo_b.list_participants(org_id=org_b, conversation_id=conv_a_id) == []
                )
        finally:
            await engine.dispose()

    asyncio.run(_run_rls())

    # End-to-end HTTP PATCH /speakers backed by real PostgreSQL 16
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
    email = f"pg-diar-030-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"DiarPass!{secrets.token_hex(6)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "PG Diar Org"},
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
                json={"channel": "upload", "title": "PG Speaker Call"},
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
                            speaker_role="salesperson",
                            start_ms=0,
                            end_ms=2000,
                            text="Actually I am the customer.",
                        )
                    )
                    await s.commit()
            finally:
                await seed_eng.dispose()

        asyncio.run(_seed_seg())

        patch = client.patch(
            f"/api/v1/conversations/{conv_id}/speakers",
            json={"speakers": [{"speaker_label": "SPEAKER_00", "role": "customer"}]},
            headers=headers,
        )
        assert patch.status_code == 200, patch.text

    # Verify participant & synced segment role persisted in a BRAND NEW DB session
    async def _verify_persisted() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                part = (
                    await s.execute(
                        select(ConversationParticipant).where(
                            ConversationParticipant.conversation_id == conv_id,
                            ConversationParticipant.speaker_label == "SPEAKER_00",
                        )
                    )
                ).scalar_one()
                assert part.role == "customer"
                assert part.is_user_confirmed is True

                seg = (
                    await s.execute(
                        select(ConversationSegment).where(
                            ConversationSegment.conversation_id == conv_id,
                            ConversationSegment.speaker_label == "SPEAKER_00",
                        )
                    )
                ).scalar_one()
                assert seg.speaker_role == "customer"
        finally:
            await eng.dispose()

    asyncio.run(_verify_persisted())
