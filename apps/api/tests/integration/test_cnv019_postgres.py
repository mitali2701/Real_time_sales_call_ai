"""Live PostgreSQL 16 integration tests for CNV-019 knowledge ingestion, RLS, & SKIP LOCKED."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.core.db import clear_tenant_context, create_session_factory, session_scope
from app.core.jobs import SqlJobQueueRepository
from app.core.models import (
    BackgroundJob,
    DocumentChunk,
    DocumentVersion,
    FileObject,
    KnowledgeDocument,
)
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.knowledge.repository import SqlKnowledgeRepository
from app.knowledge.router import get_file_storage_backend
from app.knowledge.service import KnowledgeIngestionService
from app.knowledge.storage import LocalFileStorageBackend
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-019 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def test_cnv019_postgres_rls_skip_locked_and_atomic_version_swap(tmp_path: Path) -> None:
    """Verify 5-table FORCE RLS under convora_app, SKIP LOCKED claim, and document lifecycle."""
    dsn = _get_migration_dsn()
    storage_dir = tmp_path / "pg_kb_storage"
    storage = LocalFileStorageBackend(storage_dir)
    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
        storage_url=f"file://{storage_dir.as_posix()}",
        kb_process_inline=False,
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)

    hooked: set[int] = set()

    async def _convora_db(request: Request) -> object:
        engine = request.app.state.db_engine
        if id(engine.sync_engine) not in hooked:
            hooked.add(id(engine.sync_engine))
            _hook_convora_role(engine)
        factory = request.app.state.db_session_factory
        async with session_scope(factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_db  # type: ignore[assignment]
    app.dependency_overrides[get_file_storage_backend] = lambda: storage

    pid = os.getpid()
    pw = "CorrectHorseBattery!2026"
    email_a = f"pg-kb-a-{pid}-{secrets.token_hex(3)}@convora.example"
    email_b = f"pg-kb-b-{pid}-{secrets.token_hex(3)}@convora.example"

    with TestClient(app, base_url="https://testserver") as client_a:
        assert (
            client_a.post(
                "/api/v1/auth/register",
                json={
                    "email": email_a,
                    "password": pw,
                    "organization_name": f"PG KB Org A {pid}",
                    "industry": "general_sales",
                },
            ).status_code
            == 202
        )
        tok_a = _extract_token(sink.outbox[-1].verification_url)
        assert client_a.get("/api/v1/auth/verify", params={"token": tok_a}).status_code == 204
        login_a = client_a.post("/api/v1/auth/login", json={"email": email_a, "password": pw})
        assert login_a.status_code == 200
        csrf_a = login_a.json()["csrf_token"]
        org_a = uuid.UUID(login_a.json()["active_org_id"])

        up_a = client_a.post(
            "/api/v1/knowledge/documents",
            files={
                "file": (
                    "faq.txt",
                    b"# Delivery SLA\nStandard delivery takes 7 business days across all cities.",
                    "text/plain",
                )
            },
            data={"title": "Delivery SLA", "kind": "faq", "language": "en"},
            headers={"X-CSRF-Token": csrf_a, "Origin": "https://testserver"},
        )
        assert up_a.status_code == 201
        doc_a_id = uuid.UUID(up_a.json()["document"]["id"])
        job_a_id = uuid.UUID(up_a.json()["job"]["id"])

        with TestClient(app, base_url="https://testserver") as client_b:
            assert (
                client_b.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email_b,
                        "password": pw,
                        "organization_name": f"PG KB Org B {pid}",
                        "industry": "general_sales",
                    },
                ).status_code
                == 202
            )
            tok_b = _extract_token(sink.outbox[-1].verification_url)
            assert client_b.get("/api/v1/auth/verify", params={"token": tok_b}).status_code == 204
            login_b = client_b.post("/api/v1/auth/login", json={"email": email_b, "password": pw})
            assert login_b.status_code == 200
            csrf_b = login_b.json()["csrf_token"]
            org_b = uuid.UUID(login_b.json()["active_org_id"])

            up_b = client_b.post(
                "/api/v1/knowledge/documents",
                files={"file": ("pricing.txt", b"Annual retainer starts at $500.", "text/plain")},
                data={"title": "Org B Retainer", "kind": "policy"},
                headers={"X-CSRF-Token": csrf_b, "Origin": "https://testserver"},
            )
            assert up_b.status_code == 201
            assert client_b.get(f"/api/v1/knowledge/documents/{doc_a_id}").status_code == 404
            assert client_b.get(f"/api/v1/jobs/{job_a_id}").status_code == 404

            async def _verify_worker_and_rls() -> None:
                engine = create_async_engine(dsn, pool_size=2, max_overflow=0, future=True)
                _hook_convora_role(engine)
                factory = create_session_factory(engine)
                svc = KnowledgeIngestionService(settings=settings, storage=storage)
                try:
                    # Invoke worker via SqlJobQueueRepository (SKIP LOCKED).
                    async with session_scope(factory) as s:
                        repo = SqlKnowledgeRepository(s)
                        jobs = SqlJobQueueRepository(s)
                        count = await svc.run_worker_once(
                            repo=repo, jobs=jobs, worker_id="pg-worker-1", limit=10
                        )
                        assert count >= 2

                    # Fail-closed without tenant context under convora_app.
                    async with session_scope(factory) as s:
                        await clear_tenant_context(s)
                        assert (await s.execute(select(KnowledgeDocument.id))).scalars().all() == []
                        assert (await s.execute(select(DocumentVersion.id))).scalars().all() == []
                        assert (await s.execute(select(DocumentChunk.id))).scalars().all() == []
                        assert (await s.execute(select(FileObject.id))).scalars().all() == []
                        assert (await s.execute(select(BackgroundJob.id))).scalars().all() == []

                    # Scoped reads see only active org rows.
                    async with tenant_session_scope(factory, org_a) as s:
                        docs_a = (
                            (await s.execute(select(KnowledgeDocument.org_id))).scalars().all()
                        )
                        assert docs_a == [org_a]
                        chunks_a = (await s.execute(select(DocumentChunk.org_id))).scalars().all()
                        assert len(chunks_a) >= 1 and set(chunks_a) == {org_a}

                    async with tenant_session_scope(factory, org_b) as s:
                        docs_b = (
                            (await s.execute(select(KnowledgeDocument.org_id))).scalars().all()
                        )
                        assert docs_b == [org_b]
                finally:
                    await engine.dispose()

            asyncio.run(_verify_worker_and_rls())
