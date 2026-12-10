"""CNV-020 tests: embeddings, RRF fusion, 200-pair eval, abstention & tenant isolation."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.config import Settings
from app.core.models import DocumentChunk, VectorType
from app.knowledge.repository import DocumentChunkRecord, KnowledgeDocumentRecord
from app.knowledge.retrieval import (
    EmbeddingError,
    HybridRetrievalService,
    LocalDeterministicEmbeddingAdapter,
    OllamaEmbeddingAdapter,
    RankedCandidate,
    _format_vector_literal,
    audit_ai_search_rate_limit_if_needed,
    build_embedding_adapter,
    cosine_similarity,
    fuse_rrf_candidates,
    now_utc,
)


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
    industry: str = "car_showroom",
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": password,
                "organization_name": org_name,
                "industry": industry,
            },
        ).status_code
        == 202
    )
    tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def test_cnv020_migration_0012_offline_ddl_and_model_columns(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify DocumentChunk vector/tsvector columns and 0012 upgrade/downgrade DDL."""
    assert "embedding" in DocumentChunk.__table__.columns
    assert "embedding_model" in DocumentChunk.__table__.columns
    assert "tsv" in DocumentChunk.__table__.columns

    alembic_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(alembic_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(alembic_dir / "alembic"))

    command.upgrade(
        cfg,
        "0011_branches_retention:0012_chunks_vectors_fts",
        sql=True,
    )
    command.downgrade(
        cfg,
        "0012_chunks_vectors_fts:0011_branches_retention",
        sql=True,
    )

    ddl_sql = capsys.readouterr().out
    assert "vector(1024)" in ddl_sql
    assert "USING hnsw" in ddl_sql
    assert "USING gin" in ddl_sql
    assert "to_tsvector('english', content)" in ddl_sql
    assert "DROP INDEX ix_document_chunks_embedding_hnsw" in ddl_sql
    assert "DROP COLUMN embedding" in ddl_sql


def test_cnv020_ollama_adapter_mock_and_dimension_validation() -> None:
    """Verify OllamaEmbeddingAdapter calls /api/embed cleanly and validates 1024 dims."""
    raw_vec = [0.01] * 1024

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        return httpx.Response(200, json={"embeddings": [raw_vec]})

    async def _run_ok() -> list[list[float]]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as client:
            adapter = OllamaEmbeddingAdapter(
                base_url="http://127.0.0.1:11434",
                model_name="bge-m3",
                dimensions=1024,
                client=client,
            )
            return await adapter.embed_texts(["Hyundai EV battery warranty"])

    vecs = asyncio.run(_run_ok())
    assert len(vecs) == 1 and len(vecs[0]) == 1024

    # Dimension mismatch raises EmbeddingError cleanly.
    def _bad_dim_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})

    async def _run_bad() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_dim_handler)) as client:
            adapter = OllamaEmbeddingAdapter(
                base_url="http://127.0.0.1:11434",
                model_name="bge-m3",
                dimensions=1024,
                client=client,
            )
            await adapter.embed_texts(["test"])

    with pytest.raises(EmbeddingError):
        asyncio.run(_run_bad())

    with pytest.raises(EmbeddingError):
        OllamaEmbeddingAdapter(base_url="ftp://invalid.local", model_name="bge-m3")

    # HTTP 400/500 & count mismatch errors fail cleanly.
    def _err_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "model loading"})

    async def _run_http_err() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_err_handler)) as client:
            adapter = OllamaEmbeddingAdapter(
                base_url="http://127.0.0.1:11434", model_name="bge-m3", client=client
            )
            await adapter.embed_texts(["hi"])

    with pytest.raises(EmbeddingError):
        asyncio.run(_run_http_err())

    # Adapter factory, VectorType processors, and cosine_similarity edge cases.
    local_adapter = build_embedding_adapter(
        Settings(app_env="test", secret_key="a" * 32, embedding_backend="local")
    )
    assert isinstance(local_adapter, LocalDeterministicEmbeddingAdapter)
    ollama_adapter = build_embedding_adapter(
        Settings(app_env="staging", secret_key="a" * 32, embedding_backend="ollama")
    )
    assert isinstance(ollama_adapter, OllamaEmbeddingAdapter)

    vt = VectorType(1024)
    bind_fn = vt.bind_processor(None)
    res_fn = vt.result_processor(None, None)
    assert bind_fn(None) is None and res_fn(None) is None
    lit = bind_fn([0.25, -0.5])
    assert lit is not None and lit.startswith("[0.25")
    assert res_fn(lit) == [0.25, -0.5]
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0
    assert now_utc().tzinfo is not None
    audit_ai_search_rate_limit_if_needed(None)
    assert _format_vector_literal([0.5, -0.5]).startswith("[0.5")

    # Timeout/network failure & non-finite vector values raise EmbeddingError cleanly.
    def _timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async def _run_timeout() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as client:
            adapter = OllamaEmbeddingAdapter(
                base_url="http://127.0.0.1:11434", model_name="bge-m3", client=client
            )
            await adapter.embed_texts(["timeout probe"])

    with pytest.raises(EmbeddingError):
        asyncio.run(_run_timeout())

    def _nan_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [["NaN"] + [0.0] * 1023]})

    async def _run_nan() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_nan_handler)) as client:
            adapter = OllamaEmbeddingAdapter(
                base_url="http://127.0.0.1:11434", model_name="bge-m3", client=client
            )
            await adapter.embed_texts(["nan probe"])

    with pytest.raises(EmbeddingError):
        asyncio.run(_run_nan())


def test_cnv020_a04_calibration_200_pair_multi_industry_evaluation(
    auth_harness: AuthTestHarness,
) -> None:
    """A-04 / A-06: Validate 200-pair eval across 10 templates, unanswerables, & probes."""
    fixture_path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "rag_eval" / "corpus_eval.json"
    )
    corpus = json.loads(fixture_path.read_text(encoding="utf-8"))
    pairs = corpus["pairs"]
    assert len(pairs) == 200
    assert len(corpus["industries"]) == 10

    adapter = LocalDeterministicEmbeddingAdapter(model_name="bge-m3", dimensions=1024)
    org_id = uuid.uuid4()
    now = datetime.now(UTC)

    # Seed every answerable document snippet cleanly into in-memory knowledge + retrieval repo.
    expected_doc_by_eval_id: dict[str, uuid.UUID] = {}
    for item in pairs:
        if not item["doc_text"]:
            continue
        doc_id = uuid.uuid4()
        ver_id = uuid.uuid4()
        chunk_id = uuid.uuid4()
        expected_doc_by_eval_id[item["id"]] = doc_id
        auth_harness.repo.knowledge_docs[doc_id] = KnowledgeDocumentRecord(
            id=doc_id,
            org_id=org_id,
            title=f"{item['industry']} {item['id']}",
            kind=item["kind"],
            language="en",
            branch_id=None,
            active_version_id=ver_id,
            status="indexed",
            failure_reason=None,
            warning_flags=(),
            created_by=None,
            created_at=now,
            updated_at=now,
        )
        auth_harness.repo.document_chunks[chunk_id] = DocumentChunkRecord(
            id=chunk_id,
            org_id=org_id,
            document_id=doc_id,
            version_id=ver_id,
            version_number=1,
            chunk_index=0,
            kind=item["kind"],
            section=item["industry"],
            page_number=1,
            language="en",
            branch_id=None,
            content=item["doc_text"],
            token_count=24,
            is_active=True,
            chunk_metadata={"untrusted_data": True},
        )
        auth_harness.repo.chunk_embeddings[chunk_id] = (
            adapter.model_name,
            adapter.embed_sync(item["doc_text"]),
        )

    service = HybridRetrievalService(settings=auth_harness.settings, adapter=adapter)

    async def _run_eval() -> tuple[int, int, int, int]:
        ans_total = 0
        ans_recalled = 0
        unans_total = 0
        unans_abstained = 0
        for item in pairs:
            res = await service.search(
                repo=auth_harness.retrieval_repo,
                auth=None,
                org_id_override=org_id,
                query=item["query"],
                top_k=8,
            )
            if item["expected_answerable"]:
                ans_total += 1
                target_doc = expected_doc_by_eval_id[item["id"]]
                if any(h.document_id == target_doc for h in res.hits):
                    ans_recalled += 1
                assert all(h.untrusted_data is True for h in res.hits)
            else:
                unans_total += 1
                if res.abstained and res.hits == []:
                    unans_abstained += 1
        return ans_total, ans_recalled, unans_total, unans_abstained

    ans_total, ans_recalled, unans_total, unans_abstained = asyncio.run(_run_eval())
    assert ans_total == 120
    assert unans_total == 80
    assert ans_recalled / ans_total >= 0.90
    assert unans_abstained / unans_total >= 0.95

    # Split-half evaluation: first 50% vs held-out 50% confirm threshold stability without leakage.
    cal_ans = [p for i, p in enumerate(pairs) if i % 2 == 0 and p["expected_answerable"]]
    eval_ans = [p for i, p in enumerate(pairs) if i % 2 == 1 and p["expected_answerable"]]
    eval_unans = [p for i, p in enumerate(pairs) if i % 2 == 1 and not p["expected_answerable"]]

    async def _check_split_half() -> tuple[float, float, float]:
        async def _rate(subset: list[dict[str, object]], expect_ans: bool) -> float:
            hits = 0
            for item in subset:
                res = await service.search(
                    repo=auth_harness.retrieval_repo,
                    auth=None,
                    org_id_override=org_id,
                    query=str(item["query"]),
                    top_k=8,
                )
                if expect_ans:
                    target_doc = expected_doc_by_eval_id[str(item["id"])]
                    if any(h.document_id == target_doc for h in res.hits):
                        hits += 1
                elif res.abstained and res.hits == []:
                    hits += 1
            return hits / max(1, len(subset))

        return (
            await _rate(cal_ans, True),
            await _rate(eval_ans, True),
            await _rate(eval_unans, False),
        )

    cal_recall, eval_recall, eval_abstention = asyncio.run(_check_split_half())
    assert cal_recall >= 0.90
    assert eval_recall >= 0.90
    assert eval_abstention >= 0.95


def test_cnv020_a09_hybrid_rrf_ranking_and_http_isolation_and_spoof_rejection(
    auth_harness: AuthTestHarness,
) -> None:
    """A-06 / A-09: Verify dual-stream RRF boost, abstention, CSRF, RBAC, and org isolation."""
    # Direct unit test of RRF ordering: dual-hit beats vector-only or keyword-only.
    org_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    c_both = uuid.uuid4()
    c_vec_only = uuid.uuid4()
    c_weak = uuid.uuid4()

    def _cand(cid: uuid.UUID, rank: int, raw: float) -> RankedCandidate:
        return RankedCandidate(
            chunk_id=cid,
            org_id=org_id,
            document_id=doc_id,
            document_title="Warranty",
            version_number=1,
            kind="policy",
            section="Battery",
            page_number=1,
            language="en",
            branch_id=None,
            content="Battery pack warranty",
            rank=rank,
            raw_score=raw,
        )

    fused = fuse_rrf_candidates(
        vector_hits=[_cand(c_vec_only, 1, 0.72), _cand(c_both, 2, 0.71), _cand(c_weak, 3, 0.05)],
        keyword_hits=[_cand(c_both, 1, 0.85)],
        min_signal_threshold=0.24,
        top_k=5,
        org_id=org_id,
    )
    assert [h.chunk_id for h in fused] == [c_both, c_vec_only]
    assert fused[0].rrf_score > fused[1].rrf_score

    # Full HTTP E2E across Org A and Org B.
    pw = "CorrectHorseBattery!2026"
    owner_a, csrf_a, _uid_a, _org_a = _register_and_login(
        auth_harness,
        email="owner-rag-a@convora.example",
        password=pw,
        org_name="Apex Cars",
    )
    owner_b, csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness,
        email="owner-rag-b@convora.example",
        password=pw,
        org_name="Beacon Electronics",
    )

    # Inline upload on Org A automatically embeds and indexes active chunks!
    up_a = owner_a.post(
        "/api/v1/knowledge/documents",
        files={
            "file": (
                "ev_warranty.txt",
                (
                    b"# EV Powertrain\n"
                    b"High voltage lithium battery pack warranty is 8 years or 160000 km."
                ),
                "text/plain",
            )
        },
        data={"title": "EV Powertrain Guide", "kind": "policy", "language": "en"},
        headers=_csrf(csrf_a),
    )
    assert up_a.status_code == 201
    assert up_a.json()["document"]["status"] == "indexed"
    assert len(auth_harness.repo.chunk_embeddings) >= 1

    # Org A search hits indexed EV warranty chunk with source citation + untrusted_data=True.
    hit_res = owner_a.post(
        "/api/v1/knowledge/search",
        json={"query": "How long is the high voltage battery warranty?"},
        headers=_csrf(csrf_a),
    )
    assert hit_res.status_code == 200
    body_hit = hit_res.json()
    assert body_hit["abstained"] is False
    assert len(body_hit["hits"]) >= 1
    assert body_hit["hits"][0]["document_title"] == "EV Powertrain Guide"
    assert body_hit["hits"][0]["untrusted_data"] is True

    # Unrelated topic falls below calibrated gate -> abstained=True, zero hits!
    miss_res = owner_a.post(
        "/api/v1/knowledge/search",
        json={"query": "Recipe for Belgian dark chocolate souffle"},
        headers=_csrf(csrf_a),
    )
    assert miss_res.status_code == 200
    assert miss_res.json()["abstained"] is True
    assert miss_res.json()["hits"] == []

    # Org B never sees Org A chunks!
    b_res = owner_b.post(
        "/api/v1/knowledge/search",
        json={"query": "High voltage lithium battery pack warranty"},
        headers=_csrf(csrf_b),
    )
    assert b_res.status_code == 200
    assert b_res.json()["abstained"] is True
    assert b_res.json()["hits"] == []

    # Client-supplied org_id override is rejected strictly (422 extra="forbid").
    spoof = owner_a.post(
        "/api/v1/knowledge/search",
        json={"query": "battery warranty", "org_id": str(uuid.uuid4())},
        headers=_csrf(csrf_a),
    )
    assert spoof.status_code == 422

    # CSRF header required on POST /knowledge/search.
    assert (
        owner_a.post(
            "/api/v1/knowledge/search", json={"query": "battery warranty"}
        ).status_code
        == 403
    )

    # Short query (< 2 chars) returns 422 and valid missing-org context rejects with 403.
    assert (
        owner_a.post(
            "/api/v1/knowledge/search", json={"query": "a"}, headers=_csrf(csrf_a)
        ).status_code
        == 422
    )
    from app.errors import ProblemError

    with pytest.raises(ProblemError):
        asyncio.run(
            HybridRetrievalService(
                settings=auth_harness.settings,
                adapter=LocalDeterministicEmbeddingAdapter(),
            ).search(repo=auth_harness.retrieval_repo, auth=None, query="test query")
        )

    assert any(a.action == "kb.search.executed" for a in auth_harness.repo.audit_logs)

    # Repository boundary rejects bad vector dimension cleanly & excludes mismatched model vectors.
    with pytest.raises(EmbeddingError):
        asyncio.run(
            auth_harness.retrieval_repo.search_vector(
                org_id=_org_a,
                query_embedding=[0.1] * 512,
                limit=5,
                kind=None,
                branch_id=None,
                language=None,
            )
        )
    vec_hits_wrong_model = asyncio.run(
        auth_harness.retrieval_repo.search_vector(
            org_id=_org_a,
            query_embedding=LocalDeterministicEmbeddingAdapter().embed_sync("powertrain warranty"),
            limit=5,
            kind=None,
            branch_id=None,
            language=None,
            embedding_model="legacy-other-model",
        )
    )
    assert vec_hits_wrong_model == []

    # HTTP /knowledge/search maps EmbeddingError outage cleanly to RFC 9457 503.
    orig_backend = auth_harness.settings.embedding_backend
    orig_url = auth_harness.settings.ollama_base_url
    auth_harness.settings.embedding_backend = "ollama"
    auth_harness.settings.ollama_base_url = "http://127.0.0.1:9"
    try:
        outage = owner_a.post(
            "/api/v1/knowledge/search",
            json={"query": "battery warranty outage check"},
            headers=_csrf(csrf_a),
        )
        assert outage.status_code == 503
        assert outage.headers["content-type"].startswith("application/problem+json")
    finally:
        auth_harness.settings.embedding_backend = orig_backend
        auth_harness.settings.ollama_base_url = orig_url


def test_cnv020_standalone_cli_worker_embeddings_and_failure_retry(
    auth_harness: AuthTestHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FIND-M2-01: Standalone worker CLI wires embedding post-processor and rolls back failures."""
    from contextlib import asynccontextmanager

    import app.knowledge.retrieval as retrieval_mod
    import app.knowledge.worker as worker_mod
    from app.knowledge.retrieval import IngestionEmbeddingPostProcessor
    from app.main import create_app

    class _FakeSession:
        pass

    def _fake_factory() -> object:
        return None

    fake_session = _FakeSession()
    worker = worker_mod.build_standalone_knowledge_worker(
        session_factory=_fake_factory,  # type: ignore[arg-type]
        settings=auth_harness.settings,
        storage=auth_harness.storage,
        worker_id="cli-test-worker",
    )
    assert worker._post_processor_factory is not None
    built_pp = worker._post_processor_factory(fake_session)  # type: ignore[arg-type]
    assert isinstance(built_pp, IngestionEmbeddingPostProcessor)

    # Lifespan wiring on create_app keeps its matching post_processor_factory intact.
    inproc_app = create_app(auth_harness.settings)
    assert inproc_app.state.kb_post_processor_factory is not None
    assert callable(inproc_app.state.kb_post_processor_factory)

    @asynccontextmanager
    async def _fake_session_scope(_factory: object):  # type: ignore[no-untyped-def]
        yield fake_session

    monkeypatch.setattr(worker_mod, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        worker_mod, "SqlKnowledgeRepository", lambda _s: auth_harness.knowledge_repo
    )
    monkeypatch.setattr(worker_mod, "SqlJobQueueRepository", lambda _s: auth_harness.job_repo)
    monkeypatch.setattr(
        retrieval_mod, "SqlRetrievalRepository", lambda _s, **_kw: auth_harness.retrieval_repo
    )

    pw = "CorrectHorseBattery!2026"
    owner, csrf, _uid, org_id = _register_and_login(
        auth_harness,
        email="owner-cli-worker@convora.example",
        password=pw,
        org_name="CLI Worker Corp",
    )

    # Queue upload asynchronously (simulating standalone worker deployment with inline disabled).
    auth_harness.settings.kb_process_inline = False
    up_ok = owner.post(
        "/api/v1/knowledge/documents",
        files={
            "file": ("cli_guide.txt", b"# Warranty\nEngine warranty lasts 5 years.", "text/plain")
        },
        data={"title": "CLI Warranty Guide", "kind": "policy"},
        headers=_csrf(csrf),
    )
    assert up_ok.status_code == 201
    doc_id = uuid.UUID(up_ok.json()["document"]["id"])
    assert up_ok.json()["document"]["status"] == "pending"

    processed = asyncio.run(worker.run_once())
    assert processed == 1

    doc_after = owner.get(f"/api/v1/knowledge/documents/{doc_id}").json()["document"]
    assert doc_after["status"] == "indexed"
    org_chunks = [c for c in auth_harness.repo.document_chunks.values() if c.org_id == org_id]
    assert len(org_chunks) >= 1
    for ch in org_chunks:
        model_name, vec = auth_harness.repo.chunk_embeddings[ch.id]
        assert model_name == auth_harness.settings.embedding_model
        assert len(vec) == auth_harness.settings.embedding_dimensions

    # Failing embedding backend during standalone worker run must NOT leave document indexed.
    auth_harness.settings.embedding_backend = "ollama"
    auth_harness.settings.ollama_base_url = "http://127.0.0.1:9"
    try:
        up_fail = owner.post(
            "/api/v1/knowledge/documents",
            files={"file": ("cli_fail.txt", b"# Outage\nShould roll back cleanly.", "text/plain")},
            data={"title": "Outage Doc", "kind": "faq"},
            headers=_csrf(csrf),
        )
        assert up_fail.status_code == 201
        fail_doc_id = uuid.UUID(up_fail.json()["document"]["id"])
        fail_job_id = uuid.UUID(up_fail.json()["job"]["id"])

        from dataclasses import replace

        for expected_attempts in (1, 2, 3):
            # Force job eligible immediately for deterministic retry simulation.
            auth_harness.repo.jobs[fail_job_id] = replace(
                auth_harness.repo.jobs[fail_job_id],
                run_after=datetime.now(UTC) - timedelta(seconds=10),
            )
            assert asyncio.run(worker.run_once()) == 1
            job_state = owner.get(f"/api/v1/jobs/{fail_job_id}").json()
            doc_state = owner.get(f"/api/v1/knowledge/documents/{fail_doc_id}").json()["document"]
            assert job_state["attempts"] == expected_attempts
            if expected_attempts < 3:
                assert job_state["state"] == "queued"
                assert doc_state["status"] == "pending"
            else:
                assert job_state["state"] == "dead_letter"
                assert doc_state["status"] == "failed"
    finally:
        auth_harness.settings.embedding_backend = "local_deterministic"
        auth_harness.settings.kb_process_inline = True
