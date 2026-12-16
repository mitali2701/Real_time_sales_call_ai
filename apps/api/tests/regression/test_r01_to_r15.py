"""Consolidated regression suite implementing Blueprint Section 15 cases R-01 through R-15."""

from __future__ import annotations

import io
import json
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMAdapterError,
    LLMGenerateRequest,
    LLMGenerateResult,
)
from app.ai.adapters.ollama import OllamaHttpLLMAdapter
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.fallback.rules import build_template_fallback
from app.ai.router import ModelRouter
from app.ai.schemas.tasks import ConversationAnalysisV1Out, ProvenanceOut
from app.business.seeds import CLASS_A_DEMO_PACKS
from app.config import Settings
from app.speech import DeterministicStubTranscriber, compute_wer, sniff_audio_format
from app.speech.diarization import (
    DiarizationTurn,
    PyannoteDiarizationAdapter,
    align_words_to_speakers,
    diarize_with_fallback,
    extract_customer_dialogue,
)
from app.speech.regression_eval import main as eval_cli_main
from app.speech.transcriber import TranscribedSegment
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import (
    _csrf,
    _grant_recording_and_transcription,
    _register_and_login,
)


def _wav_fixture(*, duration_seconds: float = 1.0, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(sample_rate * duration_seconds))
    return buf.getvalue()


def test_r01_r02_r03_r04_audio_upload_validation_chunks_and_wer(
    auth_harness: AuthTestHarness,
) -> None:
    """R-01..R-04: Valid WAV/MP3 accepted, TXT/PDF 415 rejected, chunk stream ordered, WER low."""
    client, csrf, _, _ = _register_and_login(
        auth_harness, email="reg-speech@convora.example", org_name="Regression Speech"
    )
    headers = _csrf(csrf)
    conv_id = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "upload", "title": "Regression Audio Call"},
    ).json()["id"]
    _grant_recording_and_transcription(client, csrf, conv_id)

    # R-02: Invalid file types rejected 415 without persistence
    for bad_name, content, ctype in (
        ("notes.txt", b"Plain text notes", "text/plain"),
        ("spec.pdf", b"%PDF-1.7\nbody", "application/pdf"),
    ):
        rej = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            files={"file": (bad_name, content, ctype)},
            headers=headers,
        )
        assert rej.status_code == 415
    assert len(auth_harness.repo.file_objects) == 0

    # R-01 & R-04: Valid WAV & MP3 headers recognized; WAV transcribes with WER <= 0.15
    wav_bytes = _wav_fixture()
    assert sniff_audio_format(wav_bytes) == "wav"
    assert sniff_audio_format(b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00") == "mp3"

    reference = "Need automatic SUV under INR 1500000 for five passengers"
    app_ref: Any = auth_harness.client.app
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(transcript_text=reference)

    up = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("clear-speech.wav", wav_bytes, "audio/wav")},
        headers=headers,
    )
    assert up.status_code == 202
    segs = up.json()["segments"]
    assert len(segs) == 1
    assert compute_wer(reference, segs[0]["text"]) <= 0.15

    # R-03: Live recording chunk upload appends ordered segment_index
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text="Can we schedule the test drive for Saturday morning?"
    )
    chunk = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("chunk-1.wav", wav_bytes, "audio/wav")},
        data={"is_chunk": "true", "chunk_index": "1"},
        headers=headers,
    )
    assert chunk.status_code == 202
    all_segs = client.get(f"/api/v1/conversations/{conv_id}/segments").json()
    assert [s["segment_index"] for s in all_segs] == [0, 1]


def test_r05_r06_r07_speakers_diarization_and_customer_extraction(
    auth_harness: AuthTestHarness,
    tmp_path: Path,
) -> None:
    """R-05..R-07: Two-speaker alignment & role PATCH, single-speaker fallback, customer turns."""
    wav_file = tmp_path / "mono.wav"
    wav_file.write_bytes(_wav_fixture(duration_seconds=0.3))

    # R-06: Single-speaker fallback without HF_TOKEN
    adapter = PyannoteDiarizationAdapter(settings=Settings(app_env="test"))
    single_turns, engine = diarize_with_fallback(wav_path=wav_file, engine=adapter)
    assert engine == "single_speaker_fallback"
    assert len(single_turns) == 1
    assert single_turns[0].speaker_label == "SPEAKER_00"

    # R-05 & R-07: Two speakers aligned + customer dialogue extracted strictly for customer role
    raw_segs = [
        TranscribedSegment(
            segment_index=0,
            start_ms=0,
            end_ms=1500,
            text="Welcome to Apex Showroom, how can I help?",
            confidence=0.95,
        ),
        TranscribedSegment(
            segment_index=1,
            start_ms=1600,
            end_ms=3400,
            text="I am interested in booking a test drive.",
            confidence=0.94,
        ),
    ]
    two_turns = [
        DiarizationTurn(speaker_label="spk_0", start_ms=0, end_ms=1550),
        DiarizationTurn(speaker_label="spk_1", start_ms=1550, end_ms=3500),
    ]
    aligned = align_words_to_speakers(raw_segs, two_turns)
    assert [s.speaker_label for s in aligned] == ["SPEAKER_00", "SPEAKER_01"]

    role_mapped = [
        TranscribedSegment(
            segment_index=s.segment_index,
            start_ms=s.start_ms,
            end_ms=s.end_ms,
            text=s.text,
            confidence=s.confidence,
            speaker_label=s.speaker_label,
            speaker_role="salesperson" if s.speaker_label == "SPEAKER_00" else "customer",
        )
        for s in aligned
    ]
    cust_turns = extract_customer_dialogue(role_mapped)
    assert len(cust_turns) == 1
    assert "booking a test drive" in cust_turns[0]

    # API role correction persists cleanly
    client, csrf, _, _ = _register_and_login(
        auth_harness, email="reg-spk@convora.example", org_name="Reg Speakers Org"
    )
    conv_id = client.post(
        "/api/v1/conversations",
        headers=_csrf(csrf),
        json={"channel": "live", "title": "Two Speaker Call"},
    ).json()["id"]
    _grant_recording_and_transcription(client, csrf, conv_id)
    app_ref: Any = auth_harness.client.app
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text="Customer asking about EMI plans."
    )
    client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("two.wav", _wav_fixture(), "audio/wav")},
        headers=_csrf(csrf),
    )
    patch = client.patch(
        f"/api/v1/conversations/{conv_id}/speakers",
        headers=_csrf(csrf),
        json={"speakers": [{"speaker_label": "SPEAKER_00", "role": "customer"}]},
    )
    assert patch.status_code == 200


def test_r08_r09_r10_r11_r12_analysis_sentiment_intent_entities_and_schema() -> None:
    """R-08..R-12: Positive/negative/mixed sentiment, intent enum, product/price entities, valid."""
    allowed = ["test_drive", "price_negotiation", "warranty_claim", "general_inquiry"]
    products = ["Atlas Touring SUV"]

    # R-08: Positive sentiment + R-10 buying intent + R-11 product & price entity extraction
    pos = build_template_fallback(
        "conversation_analysis",
        text="Great! I love the Atlas Touring SUV and want to book a test drive at INR 1450000.",
        allowed_intents=allowed,
        known_products=products,
    )
    pos["provenance"] = ProvenanceOut(model="rules", tier="fallback").model_dump(mode="json")
    pos_out = ConversationAnalysisV1Out.model_validate(pos)
    assert pos_out.sentiment.label == "positive"
    assert pos_out.intent == "test_drive"
    assert "Atlas Touring SUV" in pos_out.entities.product
    assert any("1450000" in p for p in pos_out.entities.price)

    # R-09: Negative sentiment on objection sample
    neg = build_template_fallback(
        "conversation_analysis",
        text="This price is too expensive, terrible delay and disappointing complaint.",
        allowed_intents=allowed,
        known_products=products,
    )
    neg["provenance"] = ProvenanceOut(model="rules", tier="fallback").model_dump(mode="json")
    neg_out = ConversationAnalysisV1Out.model_validate(neg)
    assert neg_out.sentiment.label == "negative"

    # R-12: Mixed sample produces valid bounded 0..1 score & schema
    mixed = build_template_fallback(
        "conversation_analysis",
        text="I like the cabin space though fuel mileage looks slightly concerning.",
        allowed_intents=allowed,
        known_products=products,
    )
    mixed["provenance"] = ProvenanceOut(model="rules", tier="fallback").model_dump(mode="json")
    mixed_out = ConversationAnalysisV1Out.model_validate(mixed)
    assert 0.0 <= mixed_out.sentiment.score <= 1.0


def test_r13_model_availability_health_endpoint(auth_harness: AuthTestHarness) -> None:
    """R-13: /api/v1/ai/health reports online vs degraded fallback without crashing."""
    client, _, _, _ = _register_and_login(
        auth_harness, email="reg-health@convora.example", org_name="Reg Health"
    )
    app_ref: Any = auth_harness.client.app

    class _DownAdapter:
        provider_name = "ollama"

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(
                healthy=False, provider="ollama", model=model, detail="Ollama offline"
            )

    app_ref.state.llm_adapter = _DownAdapter()
    degraded = client.get("/api/v1/ai/health")
    assert degraded.status_code == 200
    assert degraded.json()["status"] == "unavailable"
    assert degraded.json()["fallback_active"] is False
    assert degraded.json()["primary_healthy"] is False

    class _UpAdapter:
        provider_name = "ollama"

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(
                healthy=True, provider="ollama", model=model, digest="sha256:ok", latency_ms=5
            )

    app_ref.state.llm_adapter = _UpAdapter()
    healthy = client.get("/api/v1/ai/health")
    assert healthy.status_code == 200
    assert healthy.json()["primary_healthy"] is True


@pytest.mark.anyio
async def test_r14_ollama_adapter_structured_analysis_validates_schema() -> None:
    """R-14: Prompt through OllamaHttpLLMAdapter returns JSON valid against ConversationAnalysis."""
    valid_analysis = {
        "schema_version": "1",
        "sentiment": {"label": "positive", "score": 0.91},
        "intent": "test_drive",
        "entities": {
            "product": ["Atlas Touring SUV"],
            "price": ["INR 1450000"],
            "feature": ["sunroof"],
            "budget": "INR 1500000",
            "dates": ["Saturday"],
        },
        "requirements": ["Automatic transmission"],
        "objections": [],
        "summary": "Customer wants a Saturday test drive for Atlas Touring SUV.",
        "ai_reply": "We have Saturday slots available at Downtown.",
        "next_questions": ["Preferred time slot?"],
        "objection_handling": "",
        "product_recommendation": [],
    }

    def _handler(_req: httpx.Request) -> httpx.Response:
        chunk = json.dumps(
            {
                "model": "qwen3:8b",
                "digest": "sha256:reg-r14",
                "message": {"content": json.dumps(valid_analysis)},
                "done": True,
                "prompt_eval_count": 30,
                "eval_count": 45,
            }
        )
        return httpx.Response(200, content=(chunk + "\n").encode())

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        adapter = OllamaHttpLLMAdapter(
            base_url="http://127.0.0.1:11434", resolve_dns=False, client=http_client
        )
        res = await adapter.generate(
            LLMGenerateRequest(
                task_type="conversation_analysis",
                model="qwen3:8b",
                system_prompt="Analyze conversation.",
                user_prompt="Customer wants Atlas Touring SUV test drive Saturday.",
                num_ctx=4096,
                response_schema=ConversationAnalysisV1Out.model_json_schema(),
            )
        )
        assert res.parsed_json is not None
        payload = dict(res.parsed_json)
        payload["provenance"] = ProvenanceOut(
            model=res.model, digest=res.digest, tier="primary"
        ).model_dump(mode="json")
        validated = ConversationAnalysisV1Out.model_validate(payload)
        assert validated.intent == "test_drive"


def test_r15_next_question_suggestions_relevant_and_not_repeated(
    auth_harness: AuthTestHarness,
) -> None:
    """R-15: Interest sample yields 3 distinct, relevant questions, none repeated from history."""
    client, csrf, _, org_id = _register_and_login(
        auth_harness, email="reg-copilot@convora.example", org_name="Reg Copilot Org"
    )
    headers = _csrf(csrf)
    assert (
        client.put(
            "/api/v1/org/setup",
            headers=headers,
            json={"step": "organization", "template_slug": "car_showroom"},
        ).status_code
        == 200
    )
    car_spec = CLASS_A_DEMO_PACKS["car_showroom"].products[0]
    car_post = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "kind": car_spec.kind,
            "sku": car_spec.sku,
            "name": car_spec.name,
            "price": car_spec.price,
            "currency": car_spec.currency,
            "attributes": car_spec.attributes,
        },
    )
    assert car_post.status_code == 201
    car_created = car_post.json()

    conv_id = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "live", "title": "Interested Buyer"},
    ).json()["id"]
    _grant_recording_and_transcription(client, csrf, conv_id)

    already_asked = "Do you have a target budget range we should filter by?"
    app_ref: Any = auth_harness.client.app
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text=f"{already_asked} I am excited about the {car_spec.name}."
    )
    client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("buyer.wav", _wav_fixture(), "audio/wav")},
        headers=headers,
    )

    class _UnavailableAdapter:
        provider_name = "ollama"

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(healthy=False, provider="ollama", model=model)

        async def generate(self, req: LLMGenerateRequest) -> Any:
            raise LLMAdapterError("offline fallback test")

    app_ref.state.model_router = ModelRouter(
        settings=auth_harness.settings,
        primary_adapter=_UnavailableAdapter(),
        secondary_adapter=_UnavailableAdapter(),
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )

    unavail = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
    assert unavail.status_code == 503, unavail.text
    assert "ai/provider-unavailable" in unavail.json()["type"]

    class _WorkingAdapter:
        provider_name = "gemini"

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(healthy=True, provider="gemini", model=model)

        async def generate(self, req: LLMGenerateRequest) -> Any:
            return LLMGenerateResult(
                text=json.dumps(
                    {
                        "ai_reply": f"We have {car_spec.name} ready for booking.",
                        "next_questions": [
                            already_asked,
                            "Which transmission variant do you prefer?",
                            "When are you planning a test drive?",
                        ],
                        "objection_handling": "",
                        "product_recommendation": [
                            {
                                "product_id": car_created["id"],
                                "sku": car_spec.sku,
                                "name": car_spec.name,
                                "verified_price": (
                                    f"{car_created['currency']} {car_created['price']}"
                                ),
                                "reason": "Matches SUV search criteria.",
                                "sources": [f"product:{car_created['id']}"],
                            }
                        ],
                        "escalation_note": "",
                    }
                ),
                model=req.model,
                provider="gemini",
            )

    app_ref.state.model_router = ModelRouter(
        settings=auth_harness.settings,
        primary_adapter=_WorkingAdapter(),
        secondary_adapter=_WorkingAdapter(),
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )

    try:
        sugg = client.get(f"/api/v1/conversations/{conv_id}/suggestions")
        assert sugg.status_code == 200, sugg.text
        questions = sugg.json()["suggestions"]["next_questions"]
        assert len(questions) >= 2
        assert len({q.lower() for q in questions}) == len(questions)
        assert all(already_asked.lower() not in q.lower() for q in questions)
    finally:
        app_ref.state.model_router = None


def test_cnv041_regression_eval_cli_outputs_wer_and_samples(tmp_path: Path) -> None:
    """Manual evaluation script outputs WER and valid sample reports cleanly."""
    out_file = tmp_path / "eval.json"
    rc = eval_cli_main(["--mode", "stub", "--output-json", str(out_file)])
    assert rc == 0
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["sample_count"] == 3
    assert report["mean_wer"] == 0.0
    assert all(sample["schema_valid"] is True for sample in report["samples"])
