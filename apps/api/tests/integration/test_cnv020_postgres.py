"""Live PostgreSQL 16 + pgvector HNSW/GIN + FORCE RLS hybrid retrieval test (CNV-020)."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.auth.email import ConsoleEmailSink
from app.auth.security import PasswordService
from app.config import Settings
from app.core.db import clear_tenant_context, create_session_factory, session_scope
from app.core.models import DocumentChunk
from app.core.tenancy import tenant_session_scope
from app.deps import get_db_session
from app.knowledge.retrieval import (
    HybridRetrievalService,
    LocalDeterministicEmbeddingAdapter,
    SqlRetrievalRepository,
)
from app.knowledge.router import get_file_storage_backend
from app.knowledge.storage import LocalFileStorageBackend
from app.main import create_app


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-020 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def test_cnv020_postgres_pgvector_hnsw_gin_hybrid_search_and_rls(tmp_path: Path) -> None:
    """Verify pgvector(1024), HNSW + GIN indexes, RRF hybrid search, & FORCE RLS isolation."""
    dsn = _get_migration_dsn()
    storage_dir = tmp_path / "pg_rag_storage"
    storage = LocalFileStorageBackend(storage_dir)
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
    email_a = f"pg-rag-a-{pid}-{secrets.token_hex(3)}@convora.example"
    email_b = f"pg-rag-b-{pid}-{secrets.token_hex(3)}@convora.example"

    with TestClient(app, base_url="https://testserver") as client_a:
        assert (
            client_a.post(
                "/api/v1/auth/register",
                json={
                    "email": email_a,
                    "password": pw,
                    "organization_name": f"PG RAG Org A {pid}",
                    "industry": "car_showroom",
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
        headers_a = {"X-CSRF-Token": csrf_a, "Origin": "https://testserver"}

        up_a = client_a.post(
            "/api/v1/knowledge/documents",
            files={
                "file": (
                    "warranty.txt",
                    (
                        b"# Hybrid Battery\n"
                        b"Lithium powertrain battery coverage is 8 years across sedans."
                    ),
                    "text/plain",
                )
            },
            data={"title": "Battery Warranty PG", "kind": "policy"},
            headers=headers_a,
        )
        assert up_a.status_code == 201
        assert up_a.json()["document"]["status"] == "indexed"

        res_a = client_a.post(
            "/api/v1/knowledge/search",
            json={"query": "powertrain lithium battery coverage"},
            headers=headers_a,
        )
        assert res_a.status_code == 200
        assert res_a.json()["abstained"] is False
        assert len(res_a.json()["hits"]) >= 1

        # Unrelated topic must abstain cleanly via calibrated gate.
        res_miss = client_a.post(
            "/api/v1/knowledge/search",
            json={"query": "Antarctic penguin migration statistics"},
            headers=headers_a,
        )
        assert res_miss.status_code == 200
        assert res_miss.json()["abstained"] is True

        with TestClient(app, base_url="https://testserver") as client_b:
            assert (
                client_b.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email_b,
                        "password": pw,
                        "organization_name": f"PG RAG Org B {pid}",
                        "industry": "general",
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

            res_b = client_b.post(
                "/api/v1/knowledge/search",
                json={"query": "powertrain lithium battery coverage"},
                headers={"X-CSRF-Token": csrf_b, "Origin": "https://testserver"},
            )
            assert res_b.status_code == 200
            assert res_b.json()["abstained"] is True
            assert res_b.json()["hits"] == []

            async def _verify_indexes_and_sql() -> None:
                engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
                _hook_convora_role(engine)
                factory = create_session_factory(engine)
                try:
                    async with session_scope(factory) as s:
                        await clear_tenant_context(s)
                        assert (await s.execute(select(DocumentChunk.id))).scalars().all() == []
                        idx_rows = (
                            await s.execute(
                                text(
                                    "SELECT indexname FROM pg_indexes "
                                    "WHERE tablename = 'document_chunks'"
                                )
                            )
                        ).scalars().all()
                        assert "ix_document_chunks_embedding_hnsw" in idx_rows
                        assert "ix_document_chunks_tsv_gin" in idx_rows

                    async with tenant_session_scope(factory, org_a) as s:
                        ret_svc = HybridRetrievalService(
                            settings=settings,
                            adapter=LocalDeterministicEmbeddingAdapter(),
                        )
                        out = await ret_svc.search(
                            repo=SqlRetrievalRepository(s),
                            auth=None,
                            org_id_override=org_a,
                            query="powertrain lithium battery",
                        )
                        assert out.abstained is False
                        assert out.hits[0].document_title == "Battery Warranty PG"

                    async with tenant_session_scope(factory, org_b) as s:
                        out_b = await ret_svc.search(
                            repo=SqlRetrievalRepository(s),
                            auth=None,
                            org_id_override=org_b,
                            query="powertrain lithium battery",
                        )
                        assert out_b.abstained is True

                    # Expired validity window excludes chunks from both vector and keyword SQL!
                    async with tenant_session_scope(factory, org_a) as s:
                        expired_at = datetime.now(UTC) - timedelta(days=1)
                        await s.execute(
                            update(DocumentChunk)
                            .where(DocumentChunk.org_id == org_a)
                            .values(valid_until=expired_at)
                        )
                        await s.commit()

                    async with tenant_session_scope(factory, org_a) as s:
                        expired_res = await ret_svc.search(
                            repo=SqlRetrievalRepository(s),
                            auth=None,
                            org_id_override=org_a,
                            query="powertrain lithium battery coverage",
                        )
                        assert expired_res.abstained is True
                        assert expired_res.hits == []
                finally:
                    await engine.dispose()

            asyncio.run(_verify_indexes_and_sql())
