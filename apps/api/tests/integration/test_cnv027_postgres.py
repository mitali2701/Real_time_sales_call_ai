"""PostgreSQL 16 integration tests for CNV-027 append-only consent_records & cascades."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.consent.repository import SqlConsentRepository
from app.consent.service import ConsentService
from app.core.db import create_session_factory, session_scope
from app.core.models import ConsentRecord, Conversation
from app.core.tenancy import tenant_session_scope
from app.knowledge.storage import InMemoryFileStorageBackend


def test_cnv027_postgres_consent_append_only_and_cascade() -> None:
    """Verify consent_records blocks UPDATE/DELETE by convora_app while delete cascades."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-027 PG test.")

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(engine.sync_engine, "begin")
        def _enforce_role(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(engine)
        org_id = uuid.uuid4()
        now = datetime.now(UTC)
        try:
            async with session_scope(factory) as s:
                await s.execute(
                    text("INSERT INTO organizations (id, name) VALUES (:oid, 'PG Consent Org')"),
                    {"oid": org_id},
                )
                await s.commit()

            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                cust = await repo.create_customer(
                    org_id=org_id,
                    full_name="PG Subject",
                    email="pg@customer.example",
                    phone="",
                    source="call",
                    owner_user_id=None,
                    now=now,
                )
                conv = await repo.create_conversation(
                    org_id=org_id,
                    customer_id=cust.id,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Consent Call",
                    language="en",
                    expires_at=now + timedelta(days=30),
                    now=now,
                )
                consent_row = await repo.append_consent_record(
                    org_id=org_id,
                    conversation_id=conv.id,
                    customer_id=cust.id,
                    consent_type="recording",
                    granted=True,
                    notice_version="v1",
                    notice_text="Call recording notice.",
                    lawful_basis="customer_affirmative",
                    captured_by=None,
                    now=now,
                    withdrawn_at=None,
                )
                cust_id = cust.id
                consent_id = consent_row.id
                await s.commit()

            # Direct UPDATE or DELETE on consent_records as convora_app is forbidden
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_id) as s:
                    await s.execute(
                        text("UPDATE consent_records SET granted = false WHERE id = :id"),
                        {"id": consent_id},
                    )
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_id) as s:
                    await s.execute(
                        text("DELETE FROM consent_records WHERE id = :id"),
                        {"id": consent_id},
                    )

            # Customer deletion cascades cleanly to conversations & consent_records
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                deleted, conv_count, _keys = await repo.delete_customer_cascade(org_id, cust_id)
                assert deleted is True
                assert conv_count == 1
                remaining_convs = (
                    await s.execute(select(Conversation).where(Conversation.org_id == org_id))
                ).scalars().all()
                remaining_consents = (
                    await s.execute(select(ConsentRecord).where(ConsentRecord.org_id == org_id))
                ).scalars().all()
                assert remaining_convs == []
                assert remaining_consents == []

            # Retention purge removes expired conversations cleanly
            async with tenant_session_scope(factory, org_id) as s:
                repo = SqlConsentRepository(s)
                await repo.create_conversation(
                    org_id=org_id,
                    customer_id=None,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Expired Call",
                    language="en",
                    expires_at=now - timedelta(minutes=5),
                    now=now - timedelta(days=5),
                )
                svc = ConsentService(
                    settings=Settings(app_env="test"),
                    storage=InMemoryFileStorageBackend(),
                )
                summary = await svc.run_retention_purge_for_org(
                    repo=repo,
                    org_id=org_id,
                    actor_user_id=None,
                    request_id="pg-retention-1",
                    client_ip="127.0.0.1",
                    now=now,
                )
                assert summary.deleted_conversations == 1
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_cnv027_postgres_http_durability_consent_delete_and_retention() -> None:
    """Verify HTTP create, consent, delete & daily retention persist in fresh PG sessions."""
    import secrets
    from urllib.parse import parse_qs, urlparse

    from fastapi import Request
    from fastapi.testclient import TestClient

    from app.auth.email import ConsoleEmailSink
    from app.auth.security import PasswordService
    from app.consent.service import run_daily_retention_job
    from app.core.models import AuditLog
    from app.deps import get_db_session
    from app.knowledge.storage import FileStorageError
    from app.main import create_app

    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-027 HTTP PG test.")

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
    email = f"pg-dur-027-{uuid.uuid4().hex[:8]}@convora.example"
    pw = f"DurPass!{secrets.token_hex(6)}"

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "organization_name": "Durability Org 027"},
            ).status_code
            == 202
        )
        tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
        login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]
        org_id = uuid.UUID(login.json()["active_org_id"])
        headers = {"X-CSRF-Token": csrf, "Origin": "https://testserver"}

        # 1. HTTP POST /conversations
        c_resp = client.post(
            "/api/v1/conversations",
            json={"channel": "upload", "title": "PG Durable Call"},
            headers=headers,
        )
        assert c_resp.status_code == 201, c_resp.text
        conv_id = uuid.UUID(c_resp.json()["id"])

        # 2. HTTP POST /conversations/{id}/consent
        con_resp = client.post(
            f"/api/v1/conversations/{conv_id}/consent",
            json={
                "consent_type": "recording",
                "granted": True,
                "lawful_basis": "customer_affirmative",
            },
            headers=headers,
        )
        assert con_resp.status_code == 201, con_resp.text
        consent_id = uuid.UUID(con_resp.json()["id"])

    # Verify both conversation & consent persisted in a BRAND NEW independent DB session
    async def _verify_created_and_retention() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                conv_row = (
                    await s.execute(select(Conversation).where(Conversation.id == conv_id))
                ).scalar_one_or_none()
                assert conv_row is not None and conv_row.title == "PG Durable Call"
                consent_row = (
                    await s.execute(select(ConsentRecord).where(ConsentRecord.id == consent_id))
                ).scalar_one_or_none()
                assert consent_row is not None and consent_row.granted is True

                # Seed an expired conversation and test real run_daily_retention_job durability
                now = datetime.now(UTC)
                repo = SqlConsentRepository(s)
                exp_conv = await repo.create_conversation(
                    org_id=org_id,
                    customer_id=None,
                    branch_id=None,
                    owner_user_id=None,
                    channel="upload",
                    title="PG Expired Retention Call",
                    language="en",
                    expires_at=now - timedelta(minutes=10),
                    now=now - timedelta(days=5),
                )
                exp_id = exp_conv.id
                await s.commit()

            class _FailingBlobStorage(InMemoryFileStorageBackend):
                def delete_object(self, *, org_id: uuid.UUID, storage_key: str) -> None:
                    raise FileStorageError("Simulated disk failure after commit")

            await run_daily_retention_job(
                session_factory=factory,
                settings=settings,
                storage=_FailingBlobStorage(),
            )

            # Verify retention DB deletion & audit row persisted in a fresh session
            async with tenant_session_scope(factory, org_id) as s:
                gone = (
                    await s.execute(select(Conversation).where(Conversation.id == exp_id))
                ).scalar_one_or_none()
                assert gone is None
                audits = (
                    await s.execute(
                        select(AuditLog).where(
                            AuditLog.org_id == org_id, AuditLog.action == "retention.purged"
                        )
                    )
                ).scalars().all()
                assert len(audits) >= 1
        finally:
            await eng.dispose()

    asyncio.run(_verify_created_and_retention())

    # 3. HTTP DELETE /conversations/{id} persists deletion in a brand new DB session
    with TestClient(app, base_url="https://testserver") as client:
        login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"], "Origin": "https://testserver"}
        assert client.delete(f"/api/v1/conversations/{conv_id}", headers=headers).status_code == 204

    async def _verify_deleted() -> None:
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)

        @event.listens_for(eng.sync_engine, "begin")
        def _enforce(conn: Connection) -> None:
            conn.execute(text("SET LOCAL ROLE convora_app"))

        factory = create_session_factory(eng)
        try:
            async with tenant_session_scope(factory, org_id) as s:
                gone = (
                    await s.execute(select(Conversation).where(Conversation.id == conv_id))
                ).scalar_one_or_none()
                assert gone is None
        finally:
            await eng.dispose()

    asyncio.run(_verify_deleted())
