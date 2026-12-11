"""PostgreSQL 16 integration tests for CNV-031 Conversations search, handoff & job polling."""

from __future__ import annotations

import asyncio
import io
import os
import secrets
import uuid
import wave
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
from app.core.models import Conversation
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.main import create_app
from app.speech.transcriber import DeterministicStubTranscriber


def test_cnv031_postgres_conversations_search_handoff_and_job_polling(
    tmp_path: object,
) -> None:
    """Verify CNV-031 wildcard search, handoff persistence, & job polling under convora_app RLS."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-031 PG test.")

    storage_dir = f"{tmp_path}/pg_cnv031"
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
        storage_url=f"file://{storage_dir}",
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)
    app.state.speech_transcriber = DeterministicStubTranscriber(transcript_text="PG 031 call.")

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
    email = f"pg-conv-031-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"ConvPass!{secrets.token_hex(6)}"

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    wav_bytes = buf.getvalue()

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "PG Conv 031 Org"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login.status_code == 200
        org_id = uuid.UUID(login.json()["active_org_id"])
        headers = {"X-CSRF-Token": login.json()["csrf_token"], "Origin": "https://testserver"}

        c1 = client.post(
            "/api/v1/conversations",
            json={"channel": "live", "title": "100% Enterprise Call"},
            headers=headers,
        )
        assert c1.status_code == 201, c1.text
        conv_id = uuid.UUID(c1.json()["id"])

        assert (
            client.post(
                "/api/v1/conversations",
                json={"channel": "upload", "title": "Routine Sync"},
                headers=headers,
            ).status_code
            == 201
        )

        # Wildcard search escapes '%'
        filtered = client.get("/api/v1/conversations", params={"q": "100%"})
        assert filtered.status_code == 200
        assert [row["id"] for row in filtered.json()] == [str(conv_id)]

        # Grant consent & upload chunk -> poll GET /jobs/{id}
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
            files={"file": ("chunk0.wav", wav_bytes, "audio/wav")},
            data={"is_chunk": "true", "chunk_index": "0"},
            headers=headers,
        )
        assert up.status_code == 202, up.text
        job_id = up.json()["job"]["id"]
        job_poll = client.get(f"/api/v1/jobs/{job_id}")
        assert job_poll.status_code == 200, job_poll.text
        assert job_poll.json()["resource_type"] == "conversation"

        # Flag human handoff
        ho = client.post(
            f"/api/v1/conversations/{conv_id}/handoff",
            json={"reason": "Customer requested human specialist"},
            headers=headers,
        )
        assert ho.status_code == 200, ho.text
        assert ho.json()["handoff_required"] is True
        assert ho.json()["status"] == "transcribed"

    # Verify handoff persisted in a fresh PG session under convora_app
    async def _verify() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                row = (
                    await s.execute(select(Conversation).where(Conversation.id == conv_id))
                ).scalar_one()
                assert row.handoff_required is True
                assert row.handoff_reason == "Customer requested human specialist"
                assert row.status == "transcribed"
        finally:
            await eng.dispose()

    asyncio.run(_verify())
