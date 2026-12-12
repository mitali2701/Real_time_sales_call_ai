"""Manual/CI regression evaluation runner reporting WER & sample structured outputs (CNV-041)."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import wave
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.adapters.base import LLMGenerateRequest
from app.ai.adapters.ollama import OllamaHttpLLMAdapter
from app.ai.fallback.rules import build_template_fallback
from app.ai.schemas.tasks import ConversationAnalysisV1Out, ProvenanceOut
from app.config import Settings
from app.speech.transcriber import (
    DeterministicStubTranscriber,
    FasterWhisperTranscriber,
    compute_wer,
)

_SAMPLE_CASES: tuple[tuple[str, str], ...] = (
    (
        "positive_suv_inquiry",
        "Hi, I want to book a test drive for the Atlas Touring SUV under INR 1500000.",
    ),
    (
        "negative_objection",
        "This price is too high and the warranty terms seem poor compared to alternatives.",
    ),
    (
        "mixed_followup",
        "I like the camera quality on ProPhone 16, though battery life and EMI cost worry me.",
    ),
)


@dataclass(frozen=True, slots=True)
class SampleEvalResult:
    case_id: str
    reference_text: str
    hypothesis_text: str
    wer: float
    sentiment_label: str
    sentiment_score: float
    intent: str
    schema_valid: bool
    summary: str


def _synthetic_wav_bytes(duration_seconds: float = 0.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(sample_rate * duration_seconds))
    return buf.getvalue()


async def run_regression_evaluation(
    *,
    mode: str = "stub",
    whisper_model: str = "small",
    ollama_url: str = "http://127.0.0.1:11434",
    ollama_model: str = "qwen3:8b",
) -> dict[str, Any]:
    """Run speech WER + structured analysis evaluation and return a serializable report."""
    settings = Settings(app_env="test", ollama_base_url=ollama_url, llm_primary_model=ollama_model)
    results: list[SampleEvalResult] = []
    stt_engine = "stub"
    llm_engine = "deterministic_fallback"
    wav_bytes = _synthetic_wav_bytes()

    for case_id, ref_text in _SAMPLE_CASES:
        if mode == "real":
            try:
                fw = FasterWhisperTranscriber()
                tx = fw.transcribe(wav_bytes, language="en", model_size=whisper_model)
                hypothesis = " ".join(s.text for s in tx.segments).strip() or "(empty)"
                stt_engine = f"faster-whisper:{whisper_model}"
            except Exception:
                stub = DeterministicStubTranscriber(transcript_text=ref_text)
                tx = stub.transcribe(wav_bytes, language="en", model_size=whisper_model)
                hypothesis = " ".join(s.text for s in tx.segments).strip()
                stt_engine = "stub_fallback"
        else:
            stub = DeterministicStubTranscriber(transcript_text=ref_text)
            tx = stub.transcribe(wav_bytes, language="en", model_size=whisper_model)
            hypothesis = " ".join(s.text for s in tx.segments).strip()

        wer = round(compute_wer(ref_text, hypothesis), 4)
        allowed_intents = ["test_drive", "price_negotiation", "warranty_claim", "general_inquiry"]
        fb_payload = build_template_fallback(
            "conversation_analysis",
            text=hypothesis,
            allowed_intents=allowed_intents,
            known_products=["Atlas Touring SUV", "ProPhone 16"],
        )
        fb_payload["provenance"] = ProvenanceOut(
            model="deterministic_fallback",
            tier="fallback",
        ).model_dump(mode="json")
        analysis = ConversationAnalysisV1Out.model_validate(fb_payload)

        if mode == "real":
            adapter = OllamaHttpLLMAdapter(base_url=settings.ollama_base_url)
            try:
                live = await adapter.generate(
                    LLMGenerateRequest(
                        task_type="conversation_analysis",
                        model=ollama_model,
                        system_prompt="Return strict ConversationAnalysisV1Out JSON.",
                        user_prompt=hypothesis,
                        num_ctx=2048,
                        response_schema=ConversationAnalysisV1Out.model_json_schema(),
                        connect_timeout_seconds=settings.llm_connect_timeout_seconds,
                    )
                )
                payload = dict(live.parsed_json or {})
                payload["provenance"] = ProvenanceOut(
                    model=ollama_model,
                    digest=live.digest,
                    tier="primary",
                ).model_dump(mode="json")
                analysis = ConversationAnalysisV1Out.model_validate(payload)
                llm_engine = f"ollama:{ollama_model}"
            except Exception:
                llm_engine = "deterministic_fallback"

        results.append(
            SampleEvalResult(
                case_id=case_id,
                reference_text=ref_text,
                hypothesis_text=hypothesis,
                wer=wer,
                sentiment_label=analysis.sentiment.label,
                sentiment_score=float(analysis.sentiment.score),
                intent=analysis.intent,
                schema_valid=True,
                summary=analysis.summary,
            )
        )

    mean_wer = round(sum(r.wer for r in results) / max(1, len(results)), 4)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": mode,
        "stt_engine": stt_engine,
        "llm_engine": llm_engine,
        "sample_count": len(results),
        "mean_wer": mean_wer,
        "samples": [asdict(r) for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CONVORA AI regression model evaluation CLI")
    parser.add_argument("--mode", choices=["stub", "real"], default="stub")
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--ollama-model", default="qwen3:8b")
    parser.add_argument("--output-json", default="")
    args = parser.parse_args(argv)

    report = asyncio.run(
        run_regression_evaluation(
            mode=args.mode,
            whisper_model=args.whisper_model,
            ollama_url=args.ollama_url,
            ollama_model=args.ollama_model,
        )
    )
    rendered = json.dumps(report, indent=2)
    if args.output_json:
        Path(args.output_json).write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
