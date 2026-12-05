"""Characterisation tests freezing current CNV-003 legacy prototype behaviour.

All external models (Whisper, Ollama) and audio hardware (sounddevice, scipy)
are mocked, and filesystem writes are confined to pytest's tmp_path.
"""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from unittest import mock


class _FakeUploadedFile:
    def __init__(self, name: str, payload: bytes) -> None:
        self.name = name
        self._buf = io.BytesIO(payload)

    def read(self) -> bytes:
        return self._buf.read()


# ---------------------------------------------------------------------------
# A. Prompt construction
# ---------------------------------------------------------------------------


def test_sales_prompt_structure_and_interpolation(
    codebase_import_env: Path, reload_module
) -> None:
    prompt_templates = reload_module("ai_reasoning.prompt_templates")

    prompt = prompt_templates.sales_prompt("I need a CRM for 10 reps.")

    assert isinstance(prompt, str)
    assert "You are a professional Sales AI assistant." in prompt
    assert 'Customer message:\n"I need a CRM for 10 reps."' in prompt
    assert "Return ONLY valid JSON:" in prompt
    for key in (
        '"sentiment"',
        '"label"',
        '"score"',
        '"intent"',
        '"entities"',
        '"product"',
        '"price"',
        '"feature"',
        '"ai_reply"',
        '"next_questions"',
        '"objection_handling"',
        '"product_recommendation"',
    ):
        assert key in prompt


# ---------------------------------------------------------------------------
# B. Ollama JSON extraction and fallback
# ---------------------------------------------------------------------------


def test_run_ollama_subprocess_arguments_and_stripping(
    codebase_import_env: Path, reload_module, monkeypatch
) -> None:
    engine = reload_module("nlp.ollama_sales_engine")
    fake_completed = subprocess.CompletedProcess(
        args=[engine.OLLAMA_PATH, "run", "phi3:mini"],
        returncode=0,
        stdout="  {\"intent\": \"demo\"}  \n",
        stderr="",
    )
    mock_run = mock.MagicMock(return_value=fake_completed)
    monkeypatch.setattr(engine.subprocess, "run", mock_run)

    output = engine.run_ollama("PROMPT_TEXT")

    assert output == '{"intent": "demo"}'
    mock_run.assert_called_once_with(
        [engine.OLLAMA_PATH, "run", "phi3:mini"],
        input="PROMPT_TEXT",
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="ignore",
    )


def test_analyze_customer_extracts_json_with_surrounding_prose(
    codebase_import_env: Path, reload_module, monkeypatch
) -> None:
    engine = reload_module("nlp.ollama_sales_engine")
    payload = {
        "sentiment": {"label": "positive", "score": 0.85},
        "intent": "purchase_inquiry",
        "entities": {"product": ["CRM Pro"], "price": ["$49"], "feature": ["SSO"]},
        "ai_reply": "We offer a 14-day trial.",
        "next_questions": ["How many seats?", "What is your timeline?"],
        "objection_handling": "Volume discounts apply.",
        "product_recommendation": "CRM Pro",
    }
    raw_stdout = f"Sure, here is the JSON:\n```json\n{json.dumps(payload)}\n```\nHope this helps."
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        mock.MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout=raw_stdout, stderr=""
            )
        ),
    )

    result = engine.analyze_customer("Tell me about CRM Pro pricing.")

    assert result == payload


def test_analyze_customer_returns_fallback_on_non_json_or_nonzero_exit(
    codebase_import_env: Path, reload_module, monkeypatch
) -> None:
    engine = reload_module("nlp.ollama_sales_engine")
    expected_fallback = {
        "sentiment": {"label": "unknown", "score": 0},
        "intent": "unknown",
        "entities": {},
        "ai_reply": "Could you please clarify?",
        "next_questions": [],
        "objection_handling": "",
        "product_recommendation": "",
    }

    # Case 1: Plain text without braces
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        mock.MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout="No JSON here", stderr=""
            )
        ),
    )
    assert engine.analyze_customer("hi") == expected_fallback

    # Case 2: Malformed JSON between braces
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        mock.MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout="{not valid json}", stderr=""
            )
        ),
    )
    assert engine.analyze_customer("hi") == expected_fallback

    # Case 3: Subprocess fails with non-zero exit code and empty stdout
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        mock.MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="model not found"
            )
        ),
    )
    assert engine.analyze_customer("hi") == expected_fallback


def test_analyze_customer_propagates_subprocess_file_not_found(
    codebase_import_env: Path, reload_module, monkeypatch
) -> None:
    engine = reload_module("nlp.ollama_sales_engine")
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        mock.MagicMock(side_effect=FileNotFoundError("ollama missing")),
    )

    try:
        engine.analyze_customer("hi")
    except FileNotFoundError as exc:
        assert "ollama missing" in str(exc)
    else:
        raise AssertionError("Expected FileNotFoundError when run_ollama fails")


# ---------------------------------------------------------------------------
# C. Whisper wrapper
# ---------------------------------------------------------------------------


def test_whisper_transcribe_uses_base_model_and_strips_text(
    mocked_external_deps: dict[str, object], reload_module
) -> None:
    whisper_stt = reload_module("stt.whisper_stt")

    mocked_external_deps["whisper"].load_model.assert_called_once_with("base")
    text = whisper_stt.transcribe("audio/sample.wav")

    assert text == "hello from mocked whisper"
    mocked_external_deps["whisper_model"].transcribe.assert_called_once_with(
        "audio/sample.wav"
    )


def test_whisper_transcribe_propagates_model_failure(
    mocked_external_deps: dict[str, object], reload_module
) -> None:
    whisper_stt = reload_module("stt.whisper_stt")
    mocked_external_deps["whisper_model"].transcribe.side_effect = RuntimeError(
        "decode failed"
    )

    try:
        whisper_stt.transcribe("audio/broken.wav")
    except RuntimeError as exc:
        assert "decode failed" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError from whisper_stt.transcribe")


# ---------------------------------------------------------------------------
# D. Audio upload helper
# ---------------------------------------------------------------------------


def test_save_uploaded_audio_creates_dir_and_writes_bytes(
    codebase_import_env: Path, reload_module
) -> None:
    audio_utils = reload_module("utils.audio_utils")
    audio_dir = codebase_import_env / "audio"
    assert not audio_dir.exists()

    returned_path = audio_utils.save_uploaded_audio(
        _FakeUploadedFile("customer_call.wav", b"RIFFDATA")
    )

    assert audio_dir.is_dir()
    assert returned_path == str(Path("audio") / "customer_call.wav")
    assert (audio_dir / "customer_call.wav").read_bytes() == b"RIFFDATA"


# ---------------------------------------------------------------------------
# E. Microphone helper
# ---------------------------------------------------------------------------


def test_mic_recorder_default_contract_and_custom_path(
    mocked_external_deps: dict[str, object], reload_module
) -> None:
    mic_mod = reload_module("utils.mic_recorder")
    tmp_path = mocked_external_deps["tmp_path"]
    assert isinstance(tmp_path, Path)

    default_out = mic_mod.mic_recorder()

    assert default_out == "audio/temp.wav"
    assert (tmp_path / "audio" / "temp.wav").is_file()
    mocked_external_deps["sounddevice"].rec.assert_called_with(
        5 * 44100, samplerate=44100, channels=1
    )
    mocked_external_deps["sounddevice"].wait.assert_called()
    mocked_external_deps["wavfile"].write.assert_called_with(
        "audio/temp.wav", 44100, mocked_external_deps["sounddevice"].rec.return_value
    )

    custom_out = mic_mod.mic_recorder(path="nested/clip.wav", duration=2, fs=16000)
    assert custom_out == "nested/clip.wav"
    assert (tmp_path / "nested" / "clip.wav").is_file()
    mocked_external_deps["sounddevice"].rec.assert_called_with(
        2 * 16000, samplerate=16000, channels=1
    )


# ---------------------------------------------------------------------------
# F. Report generation
# ---------------------------------------------------------------------------


def test_generate_summary_formats_chat_turns(
    codebase_import_env: Path, reload_module
) -> None:
    report_gen = reload_module("report_generator")
    chat = [
        {"speaker": "customer", "text": "What does it cost?"},
        {"speaker": "ai", "text": "Plans start at $49."},
    ]

    summary = report_gen.generate_summary(chat)

    assert summary == (
        "Conversation Summary:\n\n"
        "CUSTOMER: What does it cost?\n\n"
        "AI: Plans start at $49.\n\n"
    )


def test_generate_report_writes_call_report_in_cwd(
    codebase_import_env: Path, reload_module
) -> None:
    report_utils = reload_module("utils.report_utils")
    transcript = [
        {
            "speaker": "Customer",
            "text": "Price seems high",
            "analysis": {
                "sentiment": {"label": "negative", "score": 0.3},
                "intent": "price_objection",
                "entities": {"product": ["CRM"]},
                "next_question": ["What is your target budget?"],
                "objection_handling": "Offer annual discount.",
                "product_recommendation": "Starter Plan",
                "auto_reply": "We have flexible tiers.",
            },
        },
        {"speaker": "Salesperson", "text": "Let me walk you through tiers."},
    ]

    report_path = report_utils.generate_report(transcript)

    assert report_path == "call_report.txt"
    written = (codebase_import_env / "call_report.txt").read_text(encoding="utf-8")
    assert "Customer: Price seems high" in written
    assert "  Intent: price_objection" in written
    assert "  Next Questions: ['What is your target budget?']" in written
    assert "  Auto Reply: We have flexible tiers." in written
    assert "Salesperson: Let me walk you through tiers." in written
