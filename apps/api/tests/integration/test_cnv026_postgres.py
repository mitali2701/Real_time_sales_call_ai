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


def test_cnv026_postgres_http_audio_upload_transcription_and_pii_persistence(
    tmp_path: object,
) -> None:
    """Verify HTTP audio upload persists job, masked segments/words & status in fresh PG session."""
    import io
    import secrets
    import wave
    from pathlib import Path
    from urllib.parse import parse_qs, urlparse

    from fastapi import Request
    from fastapi.testclient import TestClient

    from app.auth.email import ConsoleEmailSink
    from app.auth.security import PasswordService
    from app.config import Settings
    from app.core.models import BackgroundJob, Conversation
    from app.deps import get_db_session
    from app.main import create_app
    from app.speech.transcriber import DeterministicStubTranscriber

    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-026 HTTP PG test.")

    storage_dir = Path(str(tmp_path)) / "pg_speech_blobs"
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
        storage_url=f"file://{storage_dir.as_posix()}",
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)
    app.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text="Card 4532-0151-1283-0366 and SSN 123-45-6789 for SUV."
    )

    hooked: set[int] = set()

    async def _convora_db(request: Request) -> object:
        eng = request.app.state.db_engine
        if id(eng.sync_engine) not in hooked:
            hooked.add(id(eng.sync_engine))

            @event.listens_for(eng.sync_engine, "begin")
            def _enforce(conn: Connection) -> None:
                conn.execute(text("SET LOCAL ROLE convora_app"))

        async with session_scope(request.app.state.db_session_factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_db  # type: ignore[assignment]
    email = f"pg-speech-026-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"SpPass!{secrets.token_hex(6)}"

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 16000)
    wav_bytes = buf.getvalue()

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "PG Speech Org"},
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
                json={"channel": "upload", "title": "PG Audio Call"},
                headers=headers,
            ).json()["id"]
        )
        for ctype in ("recording", "transcription"):
            assert (
                client.post(
                    f"/api/v1/conversations/{conv_id}/consent",
                    json={
                        "consent_type": ctype,
                        "granted": True,
                        "lawful_basis": "customer_affirmative",
                    },
                    headers=headers,
                ).status_code
                == 201
            )

        up = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            files={"file": ("call.wav", wav_bytes, "audio/wav")},
            headers=headers,
        )
        assert up.status_code == 202, up.text
        job_id = uuid.UUID(up.json()["job"]["id"])

    # Verify job, masked segments/words_json & conversation status in a BRAND NEW DB session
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
                assert conv.status == "transcribed"
                assert conv.audio_file_object_id is None

                job_row = (
                    await s.execute(select(BackgroundJob).where(BackgroundJob.id == job_id))
                ).scalar_one()
                assert job_row.state == "succeeded"

                segs = (
                    await s.execute(
                        select(ConversationSegment).where(
                            ConversationSegment.conversation_id == conv_id
                        )
                    )
                ).scalars().all()
                assert len(segs) == 1
                assert "[MASKED_CARD]" in segs[0].text
                assert "4532-0151-1283-0366" not in segs[0].text
                assert "123-45-6789" not in segs[0].text
                assert "4532" not in str(segs[0].words_json)
                assert "123-45-6789" not in str(segs[0].words_json)
        finally:
            await eng.dispose()

    asyncio.run(_verify_persisted())
