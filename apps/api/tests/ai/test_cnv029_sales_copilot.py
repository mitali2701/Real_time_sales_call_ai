"""CNV-029 tests: Sales Copilot SQL-first grounding, DB price checks, R-15 dedup & isolation."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.ai.adapters.base import LLMGenerateRequest, LLMGenerateResult
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import ModelRouter
from app.knowledge.chunker import ChunkDraft
from app.knowledge.retrieval import build_embedding_adapter
from app.speech.transcriber import TranscribedSegment
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


class _ScriptedCopilotAdapter:
    """Scripted LLM adapter double for verifying grounding rejection & repair retry."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        self.calls += 1
        payload = self._responses.pop(0) if self._responses else {}
        return LLMGenerateResult(
            model=request.model,
            digest="sha256:copilot",
            text=json.dumps(payload),
            parsed_json=payload,
            prompt_tokens=90,
            completion_tokens=60,
            latency_ms=31,
        )

    async def health(self) -> Any:
        return {"healthy": True, "base_url": "http://127.0.0.1:11434"}


def _seed_kb_chunk(
    harness: AuthTestHarness, *, org_id: uuid.UUID, user_id: uuid.UUID, content: str
) -> uuid.UUID:
    now = datetime.now(UTC)

    async def _run() -> uuid.UUID:
        _f, doc, ver = await harness.knowledge_repo.create_file_and_document_version(
            org_id=org_id,
            document_id=None,
            title="Warranty Policy",
            kind="policy",
            language="en",
            branch_id=None,
            storage_key=f"org/{org_id}/kb/warranty.txt",
            original_filename="warranty.txt",
            content_type="text/plain",
            size_bytes=len(content),
            sha256="a" * 64,
            created_by=user_id,
            now=now,
        )
        chunks = await harness.knowledge_repo.activate_version_with_chunks(
            org_id=org_id,
            document_id=doc.id,
            version_id=ver.id,
            page_count=1,
            warning_flags=[],
            chunks=[
                ChunkDraft(
                    org_id=org_id,
                    document_id=doc.id,
                    version=1,
                    chunk_index=0,
                    kind="policy",
                    section="Warranty",
                    page_number=1,
                    language="en",
                    branch_id=None,
                    valid_from=None,
                    valid_until=None,
                    content=content,
                    token_count=len(content.split()),
                    chunk_metadata={},
                )
            ],
            now=now,
        )
        adapter = build_embedding_adapter(harness.settings)
        vecs = await adapter.embed_texts([content])
        await harness.retrieval_repo.store_chunk_embeddings(
            org_id=org_id,
            model_name=adapter.model_name,
            chunk_embeddings={chunks[0].id: vecs[0]},
        )
        return chunks[0].id

    return asyncio.run(_run())


def test_a05_a10_r15_sales_copilot_sql_budget_price_guard_and_dedup(
    auth_harness: AuthTestHarness,
) -> None:
    """A-05, A-10, R-15: Enforce DB price/ID grounding, budget filter, KB citation & Q dedup."""
    client, csrf, uid, org_id = _register_and_login(
        auth_harness,
        email="copilot-owner@example.com",
        org_name="ElectroHub",
    )
    headers = _csrf(csrf)

    # Create two active products: one within $500 budget ($450), one above ($1200)
    p_low = client.post(
        "/api/v1/products",
        json={
            "kind": "product",
            "sku": "PHONE-MID-01",
            "name": "NovaPhone 5G",
            "description": "Mid-range 5G phone with 2-year warranty",
            "price": "450.00",
            "currency": "USD",
            "attributes": {"category": "smartphones", "summary": "5G mid-range smartphone"},
        },
        headers=headers,
    )
    assert p_low.status_code == 201, p_low.text
    low_id = p_low.json()["id"]

    p_high = client.post(
        "/api/v1/products",
        json={
            "kind": "product",
            "sku": "PHONE-PRO-99",
            "name": "NovaPhone Ultra",
            "description": "Flagship 5G phone",
            "price": "1200.00",
            "currency": "USD",
            "attributes": {"category": "smartphones", "summary": "5G mid-range smartphone"},
        },
        headers=headers,
    )
    assert p_high.status_code == 201, p_high.text

    kb_chunk_id = _seed_kb_chunk(
        auth_harness,
        org_id=org_id,
        user_id=uid,
        content=(
            "All NovaPhone devices include a 2-year official warranty and 14-day return policy."
        ),
    )

    conv_resp = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Phone inquiry"},
        headers=headers,
    )
    assert conv_resp.status_code == 201
    conv_id = uuid.UUID(conv_resp.json()["id"])

    # Seed transcript with an already-asked budget question (R-15)
    asyncio.run(
        auth_harness.speech_repo.replace_segments(
            org_id=org_id,
            conversation_id=conv_id,
            segments=[
                TranscribedSegment(
                    segment_index=0,
                    speaker_label="SPEAKER_01",
                    speaker_role="salesperson",
                    start_ms=0,
                    end_ms=2000,
                    text="What is your target budget range for this purchase?",
                    confidence=0.96,
                    words=(),
                ),
                TranscribedSegment(
                    segment_index=1,
                    speaker_label="SPEAKER_00",
                    speaker_role="customer",
                    start_ms=2000,
                    end_ms=5000,
                    text="My budget is $500 and I need a NovaPhone 5G with official warranty.",
                    confidence=0.95,
                    words=(),
                ),
            ],
            append=False,
            now=datetime.now(UTC),
        )
    )

    # First LLM attempt hallucinates price $199.00 -> rejected!
    # Second (repair) attempt uses exact DB price USD 450.00 and repeats already-asked budget Q!
    hallucinated = {
        "ai_reply": "You can buy NovaPhone 5G for $199.00 today!",
        "next_questions": ["When would you like delivery?"],
        "objection_handling": "It has a warranty.",
        "product_recommendation": [
            {
                "product_id": low_id,
                "sku": "PHONE-MID-01",
                "name": "NovaPhone 5G",
                "verified_price": "USD 199.00",
                "reason": "Fits budget",
                "sources": [f"product:{low_id}"],
            }
        ],
        "escalation_note": "",
    }
    grounded = {
        "ai_reply": "NovaPhone 5G is available at USD 450.00 with our 2-year official warranty.",
        "next_questions": [
            "What is your target budget range for this purchase?",  # duplicate -> MUST be filtered
            "Which storage capacity do you prefer?",
        ],
        "objection_handling": "Reference our 2-year official warranty and 14-day return policy.",
        "product_recommendation": [
            {
                "product_id": low_id,
                "sku": "PHONE-MID-01",
                "name": "NovaPhone 5G",
                "verified_price": "USD 450.00",
                "reason": "Matches $500 budget and 5G requirement.",
                "sources": [f"product:{low_id}", f"kb:{kb_chunk_id}"],
            }
        ],
        "escalation_note": "",
    }
    adapter = _ScriptedCopilotAdapter([hallucinated, grounded])
    client.app.state.model_router = ModelRouter(
        settings=auth_harness.settings,
        primary_adapter=adapter,
        secondary_adapter=adapter,
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )

    res = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
    assert res.status_code == 200, res.text
    # DEF-M3-FINAL-05: AI quota & usage log writes are durably committed
    assert auth_harness.ai_usage_repo.commits >= 1
    body = res.json()
    assert adapter.calls == 2  # first attempt rejected on hallucinated price, repair succeeded
    assert body["provenance"]["tier"] == "primary"
    recs = body["suggestions"]["product_recommendation"]
    assert len(recs) == 1
    assert recs[0]["product_id"] == low_id
    assert recs[0]["verified_price"] == "USD 450.00"
    assert f"product:{low_id}" in body["sources"]
    assert f"kb:{kb_chunk_id}" in body["sources"]
    # R-15: budget question already asked in transcript MUST NOT be repeated
    assert all("budget" not in q.lower() for q in body["suggestions"]["next_questions"])
    assert "Which storage capacity do you prefer?" in body["suggestions"]["next_questions"]
    # Draft-only lead check
    assert body["lead_draft"]["draft_only"] is True
    assert body["lead_draft"]["recommended_product_ids"] == [low_id]


def test_sales_copilot_offline_fallback_and_cross_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """Offline model falls back to SQL-filtered products & KB; cross-tenant gets 404."""
    client_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness,
        email="copilot-a@example.com",
        org_name="Copilot Org A",
    )
    headers_a = _csrf(csrf_a)
    p = client_a.post(
        "/api/v1/products",
        json={
            "kind": "product",
            "sku": "CAR-SUV-01",
            "name": "Apex SUV",
            "description": "Family SUV",
            "price": "28000.00",
            "currency": "USD",
            "attributes": {"category": "suv", "summary": "Family 7-seat SUV"},
        },
        headers=headers_a,
    )
    assert p.status_code == 201
    prod_id = p.json()["id"]

    conv = client_a.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "SUV call"},
        headers=headers_a,
    )
    conv_id = uuid.UUID(conv.json()["id"])
    asyncio.run(
        auth_harness.speech_repo.replace_segments(
            org_id=org_a,
            conversation_id=conv_id,
            segments=[
                TranscribedSegment(
                    segment_index=0,
                    speaker_label="SPEAKER_00",
                    speaker_role="customer",
                    start_ms=0,
                    end_ms=2000,
                    text="Looking for a family SUV under $30000.",
                    confidence=0.95,
                    words=(),
                )
            ],
            append=False,
            now=datetime.now(UTC),
        )
    )

    # Offline adapter fails closed with 503 (never fabricates copilot recommendations)
    res = client_a.get(f"/api/v1/conversations/{conv_id}/suggestions")
    assert res.status_code == 503, res.text
    assert "ai/provider-unavailable" in res.json()["type"]
    _ = prod_id

    # Tenant B gets 404
    client_b, _csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness,
        email="copilot-b@example.com",
        org_name="Copilot Org B",
    )
    assert client_b.get(f"/api/v1/conversations/{conv_id}/suggestions").status_code == 404


def test_def_m3_06_same_org_sales_rep_cannot_read_other_reps_suggestions(
    auth_harness: AuthTestHarness,
) -> None:
    """DEF-M3-06: Sales rep without conv:read_all gets 403 on another rep's suggestions."""
    from urllib.parse import parse_qs, urlparse

    owner_client, owner_csrf, _owner_uid, org_id = _register_and_login(
        auth_harness,
        email="copilot-owner-idor@example.com",
        org_name="Copilot Ownership Org",
    )
    owner_headers = _csrf(owner_csrf)
    conv = owner_client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Private Deal Call"},
        headers=owner_headers,
    )
    conv_id = uuid.UUID(conv.json()["id"])
    asyncio.run(
        auth_harness.speech_repo.replace_segments(
            org_id=org_id,
            conversation_id=conv_id,
            segments=[
                TranscribedSegment(
                    segment_index=0,
                    speaker_label="SPEAKER_00",
                    speaker_role="customer",
                    start_ms=0,
                    end_ms=1000,
                    text="Interested in your enterprise plan.",
                    confidence=0.95,
                    words=(),
                )
            ],
            append=False,
            now=datetime.now(UTC),
        )
    )

    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": "copilot-rep@example.com", "role": "sales"},
        headers=owner_headers,
    )
    assert inv.status_code == 201, inv.text
    tok = parse_qs(urlparse(auth_harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]
    rep_client = auth_harness.new_client()
    assert (
        rep_client.post(
            "/api/v1/invitations/accept",
            json={"token": tok, "password": "StrongPassword!1234"},
        ).status_code
        == 200
    )
    assert rep_client.get(f"/api/v1/conversations/{conv_id}/suggestions").status_code == 403

    # DEF-M3-REV-01 regression: GET /suggestions enforces AI rate limiting when router responds
    owner_sug_adapter = _ScriptedCopilotAdapter(
        [
            {
                "ai_reply": "Let us review enterprise plan features.",
                "next_questions": ["What team size are you planning for?"],
                "objection_handling": "",
                "product_recommendation": [],
                "escalation_note": "",
            }
        ]
    )
    owner_client.app.state.model_router = ModelRouter(  # type: ignore[union-attr]
        settings=auth_harness.settings,
        primary_adapter=owner_sug_adapter,
        secondary_adapter=owner_sug_adapter,
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )
    try:
        owner_sug = owner_client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert owner_sug.status_code == 200, owner_sug.text
        assert "x-ratelimit-limit" in {k.lower() for k in owner_sug.headers}
    finally:
        owner_client.app.state.model_router = None  # type: ignore[union-attr]
