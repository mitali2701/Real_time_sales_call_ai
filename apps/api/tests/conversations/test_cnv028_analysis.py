"""CNV-028 tests: Conversation analysis pipeline, closed template intents, PII masking & RLS."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login

from app.ai.adapters.base import LLMGenerateRequest, LLMGenerateResult
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import ModelRouter
from app.speech.transcriber import TranscribedSegment


class _ScriptedLLMAdapter:
    """Controllable LLM adapter double recording prompts and returning scripted JSON responses."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.prompts_seen: list[str] = []

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        self.prompts_seen.append(request.user_prompt)
        payload = self._responses.pop(0) if self._responses else {}
        return LLMGenerateResult(
            model=request.model,
            digest="sha256:testdigest",
            text=json.dumps(payload),
            parsed_json=payload,
            prompt_tokens=120,
            completion_tokens=80,
            latency_ms=42,
        )

    async def health(self) -> Any:
        return {"healthy": True, "base_url": "http://127.0.0.1:11434"}


def _seed_conversation_with_segments(
    harness: AuthTestHarness,
    *,
    client: Any,
    headers: dict[str, str],
    org_id: uuid.UUID,
    texts: list[str],
) -> uuid.UUID:
    resp = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Discovery Call"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    conv_id = uuid.UUID(resp.json()["id"])

    drafts = [
        TranscribedSegment(
            segment_index=idx,
            speaker_label="SPEAKER_00" if idx % 2 == 0 else "SPEAKER_01",
            speaker_role="customer" if idx % 2 == 0 else "salesperson",
            start_ms=idx * 2000,
            end_ms=(idx + 1) * 2000,
            text=txt,
            confidence=0.95,
            words=(),
        )
        for idx, txt in enumerate(texts)
    ]
    asyncio.run(
        harness.speech_repo.replace_segments(
            org_id=org_id,
            conversation_id=conv_id,
            segments=drafts,
            append=False,
            now=datetime.now(UTC),
        )
    )
    return conv_id


def test_r08_to_r12_analysis_primary_template_enum_pii_masking_and_detail(
    auth_harness: AuthTestHarness,
) -> None:
    """R-08..R-12: Primary model output is validated against org template intents and PII-masked."""
    client, csrf, _uid, org_id = _register_and_login(
        auth_harness,
        email="owner-cnv028@example.com",
        org_name="Apex Motors",
    )
    headers = _csrf(csrf)

    # Apply car_showroom template and resolve a real intent from its closed taxonomy
    apply_resp = client.post(
        "/api/v1/org/template/apply",
        json={"slug": "car_showroom"},
        headers=headers,
    )
    assert apply_resp.status_code == 200, apply_resp.text
    intents = apply_resp.json()["effective_template"]["intents"]
    valid_intent = intents[0]["code"] if isinstance(intents[0], dict) else intents[0]

    conv_id = _seed_conversation_with_segments(
        auth_harness,
        client=client,
        headers=headers,
        org_id=org_id,
        texts=[
            "I want to book a test drive for the SUV tomorrow, budget $35000. "
            "My card is 4532-0151-1283-0366 and SSN 123-45-6789.",
            "Great, I will schedule that for you!",
        ],
    )

    # First response intentionally returns an out-of-taxonomy intent -> repair retry succeeds!
    bad_payload = {
        "schema_version": "1",
        "sentiment": {"label": "positive", "score": 0.85},
        "intent": "invented_invalid_intent",
        "entities": {"product": ["SUV"], "price": ["$35000"], "feature": [], "dates": ["tomorrow"]},
        "requirements": ["Book SUV test drive"],
        "objections": [],
        "summary": "Customer wants SUV test drive.",
    }
    good_payload = {
        "schema_version": "1",
        "sentiment": {"label": "positive", "score": 0.88},
        "intent": valid_intent,
        "entities": {
            "product": ["SUV 4532-0151-1283-0366"],
            "price": ["$35000"],
            "feature": ["automatic"],
            "budget": "$35000",
            "dates": ["tomorrow"],
        },
        "requirements": ["Schedule SUV test drive"],
        "objections": [],
        "summary": "Customer wants SUV test drive <script>alert(1)</script> 4532-0151-1283-0366.",
        "ai_reply": "We can confirm your SUV test drive tomorrow.",
        "next_questions": ["Which trim level do you prefer?"],
        "objection_handling": "",
        "product_recommendation": [],
    }
    scripted = _ScriptedLLMAdapter([bad_payload, good_payload])
    client.app.state.model_router = ModelRouter(
        settings=auth_harness.settings,
        primary_adapter=scripted,
        secondary_adapter=scripted,
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )

    commits_before = auth_harness.repo.commits
    res = client.post(f"/api/v1/conversations/{conv_id}/analyze", headers=headers)
    assert res.status_code == 200, res.text
    # DEF-M3-FINAL-04: Transaction committed & entity PII masked before persistence
    assert auth_harness.repo.commits > commits_before
    body = res.json()
    assert "4532-0151-1283-0366" not in str(body["entities"])
    assert body["schema_version"] == "1"
    assert body["intent"] == valid_intent
    assert body["sentiment"]["label"] == "positive"
    assert body["provenance"]["tier"] == "primary"
    assert body["provenance"]["digest"] == "sha256:testdigest"
    # Raw card & SSN must never be sent to LLM or persisted in summary
    assert all("4532-0151-1283-0366" not in p for p in scripted.prompts_seen)
    assert all("123-45-6789" not in p for p in scripted.prompts_seen)
    assert "[MASKED_CARD]" in scripted.prompts_seen[0]
    assert "4532-0151-1283-0366" not in body["summary"]
    assert "<script>" not in body["summary"]

    # GET /conversations/{id} returns conversation (status=analyzed), segments, and analysis
    detail = client.get(f"/api/v1/conversations/{conv_id}")
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert d["conversation"]["status"] == "analyzed"
    assert len(d["segments"]) == 2
    assert d["analysis"]["intent"] == valid_intent
    assert d["analysis"]["provenance"]["tier"] == "primary"


def test_a01_deterministic_fallback_missing_transcript_and_cross_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """A-01: Offline model falls back to deterministic v1 rules; cross-tenant access gets 404."""
    client_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness,
        email="org-a-cnv028@example.com",
        org_name="Org A",
    )
    headers_a = _csrf(csrf_a)

    # Conversation with no segments returns 422
    empty_conv = client_a.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Empty"},
        headers=headers_a,
    )
    assert empty_conv.status_code == 201, empty_conv.text
    empty_id = empty_conv.json()["id"]
    err = client_a.post(f"/api/v1/conversations/{empty_id}/analyze", headers=headers_a)
    assert err.status_code == 422

    # Conversation with segments runs deterministic fallback (default offline adapter in harness)
    conv_a = _seed_conversation_with_segments(
        auth_harness,
        client=client_a,
        headers=headers_a,
        org_id=org_a,
        texts=[
            "This product is too expensive for my $500 budget, I need a 2-year warranty.",
        ],
    )
    fb_res = client_a.post(f"/api/v1/conversations/{conv_a}/analyze", headers=headers_a)
    assert fb_res.status_code == 200, fb_res.text
    fb = fb_res.json()
    assert fb["schema_version"] == "1"
    assert fb["provenance"]["tier"] == "fallback"
    assert fb["provenance"]["model"] == "deterministic_rules"
    assert "price_too_high" in fb["objections"]
    assert "warranty_concern" in fb["objections"]
    assert fb["sentiment"]["label"] in {"positive", "neutral", "negative"}

    # Tenant B cannot read or analyze Tenant A's conversation
    client_b, csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness,
        email="org-b-cnv028@example.com",
        org_name="Org B",
    )
    headers_b = _csrf(csrf_b)
    assert client_b.get(f"/api/v1/conversations/{conv_a}").status_code == 404
    assert (
        client_b.post(f"/api/v1/conversations/{conv_a}/analyze", headers=headers_b).status_code
        == 404
    )


def test_def_m3_05_same_org_sales_rep_cannot_read_or_analyze_other_reps_conversation(
    auth_harness: AuthTestHarness,
) -> None:
    """DEF-M3-05: A sales rep lacking conv:read_all gets 403 on another rep's conversation."""
    from urllib.parse import parse_qs, urlparse

    owner_client, owner_csrf, _owner_uid, org_id = _register_and_login(
        auth_harness,
        email="owner-idor-028@example.com",
        org_name="Ownership Org",
    )
    owner_headers = _csrf(owner_csrf)
    conv_id = _seed_conversation_with_segments(
        auth_harness,
        client=owner_client,
        headers=owner_headers,
        org_id=org_id,
        texts=["Owner's private customer conversation."],
    )

    # Invite a sales rep into the same organization
    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": "sales-rep-028@example.com", "role": "sales"},
        headers=owner_headers,
    )
    assert inv.status_code == 201, inv.text
    inv_url = auth_harness.email_sink.invitation_outbox[-1].invitation_url
    assert inv_url is not None
    tok = parse_qs(urlparse(inv_url).query)["token"][0]

    rep_client = auth_harness.new_client()
    acc = rep_client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200, acc.text
    rep_headers = _csrf(acc.json()["csrf_token"])

    # Sales rep without conv:read_all cannot GET or POST /analyze on owner's conversation -> 403
    assert rep_client.get(f"/api/v1/conversations/{conv_id}").status_code == 403
    assert (
        rep_client.post(f"/api/v1/conversations/{conv_id}/analyze", headers=rep_headers).status_code
        == 403
    )
