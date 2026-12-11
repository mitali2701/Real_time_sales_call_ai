"""CNV-030 tests: Diarization alignment, fallback, speaker PATCH, DER harness & token safety."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login

from app.config import Settings
from app.speech.diarization import (
    DiarizationTurn,
    PyannoteDiarizationAdapter,
    align_words_to_speakers,
    diarize_with_fallback,
    extract_customer_dialogue,
    suggest_speaker_roles,
)
from app.speech.diarization_eval import compute_der
from app.speech.diarization_eval import main as der_cli_main
from app.speech.transcriber import TranscribedSegment


def test_r05_r06_r07_alignment_single_speaker_fallback_and_customer_extraction(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R-05..R-07: Word-turn overlap alignment, fallback without HF_TOKEN, and secret safety."""
    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFF0000WAVEfmt ")

    # R-06: Pyannote adapter without HF_TOKEN degrades cleanly to single-speaker fallback
    fake_secret = "hf_super_secret_token_do_not_log_98765"
    settings_with_token = Settings(
        app_env="test",
        diarization_backend="pyannote",
        hf_token=SecretStr(fake_secret),
    )
    assert fake_secret not in repr(settings_with_token)

    with caplog.at_level(logging.DEBUG):
        adapter_no_token = PyannoteDiarizationAdapter(settings=Settings(app_env="test"))
        turns_fb, engine_used = diarize_with_fallback(wav_path=wav, engine=adapter_no_token)
        assert engine_used == "single_speaker_fallback"
        assert len(turns_fb) == 1
        assert turns_fb[0].speaker_label == "SPEAKER_00"

        # Even if token is set and pyannote isn't installed, token MUST NEVER appear in logs
        adapter_with_token = PyannoteDiarizationAdapter(settings=settings_with_token)
        turns_fb2, engine_used2 = diarize_with_fallback(wav_path=wav, engine=adapter_with_token)
        assert engine_used2 == "single_speaker_fallback"
        assert turns_fb2[0].speaker_label == "SPEAKER_00"

    assert fake_secret not in caplog.text

    # R-05: Two-speaker turn alignment & role suggestion
    raw_segments = [
        TranscribedSegment(
            segment_index=0,
            speaker_label="SPEAKER_00",
            speaker_role="unknown",
            start_ms=0,
            end_ms=2000,
            text="Hello, welcome to Apex Motors!",
            confidence=0.95,
            words=(),
        ),
        TranscribedSegment(
            segment_index=1,
            speaker_label="SPEAKER_00",
            speaker_role="unknown",
            start_ms=2100,
            end_ms=4500,
            text="Hi, I am looking for a hybrid SUV.",
            confidence=0.94,
            words=(),
        ),
    ]
    turns = [
        DiarizationTurn(speaker_label="spk_A", start_ms=0, end_ms=2050),
        DiarizationTurn(speaker_label="spk_B", start_ms=2050, end_ms=4600),
    ]
    aligned = align_words_to_speakers(raw_segments, turns)
    assert [s.speaker_label for s in aligned] == ["SPEAKER_00", "SPEAKER_01"]

    roles = suggest_speaker_roles(aligned)
    assert roles == {"SPEAKER_00": "salesperson", "SPEAKER_01": "customer"}


def test_r05_r07_speaker_role_patch_endpoint_and_cross_tenant_isolation(
    auth_harness: AuthTestHarness,
) -> None:
    """R-05, R-07: PATCH /speakers confirms roles, updates segments & isolates across tenants."""
    client_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness,
        email="diar-a@example.com",
        org_name="Diar Org A",
    )
    headers_a = _csrf(csrf_a)

    conv_resp = client_a.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Two-speaker call"},
        headers=headers_a,
    )
    assert conv_resp.status_code == 201
    conv_id = uuid.UUID(conv_resp.json()["id"])

    asyncio.run(
        auth_harness.speech_repo.replace_segments(
            org_id=org_a,
            conversation_id=conv_id,
            segments=[
                TranscribedSegment(
                    segment_index=0,
                    speaker_label="SPEAKER_00",
                    speaker_role="salesperson",
                    start_ms=0,
                    end_ms=2000,
                    text="Actually I am the customer calling about pricing.",
                    confidence=0.93,
                    words=(),
                ),
                TranscribedSegment(
                    segment_index=1,
                    speaker_label="SPEAKER_01",
                    speaker_role="customer",
                    start_ms=2100,
                    end_ms=4000,
                    text="Sure, I am the sales rep and can help.",
                    confidence=0.96,
                    words=(),
                ),
            ],
            append=False,
            now=datetime.now(UTC),
        )
    )

    # User swaps roles via PATCH /speakers
    patch_resp = client_a.patch(
        f"/api/v1/conversations/{conv_id}/speakers",
        json={
            "speakers": [
                {"speaker_label": "SPEAKER_00", "role": "customer"},
                {"speaker_label": "SPEAKER_01", "role": "salesperson"},
            ]
        },
        headers=headers_a,
    )
    assert patch_resp.status_code == 200, patch_resp.text
    # DEF-M3-FINAL-06: Speaker role updates commit durably
    assert auth_harness.participant_repo.commits >= 1
    body = patch_resp.json()
    assert body["customer_utterance_count"] == 1
    role_by_label = {p["speaker_label"]: p["role"] for p in body["participants"]}
    assert role_by_label == {"SPEAKER_00": "customer", "SPEAKER_01": "salesperson"}
    assert all(p["is_user_confirmed"] is True for p in body["participants"])

    # R-07: Customer dialogue extraction now returns SPEAKER_00's line
    segs = asyncio.run(
        auth_harness.speech_repo.list_segments(org_id=org_a, conversation_id=conv_id)
    )
    customer_lines = extract_customer_dialogue(segs)
    assert customer_lines == ["Actually I am the customer calling about pricing."]

    # Cross-tenant GET and PATCH return 404
    client_b, csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness,
        email="diar-b@example.com",
        org_name="Diar Org B",
    )
    assert client_b.get(f"/api/v1/conversations/{conv_id}/speakers").status_code == 404
    assert (
        client_b.patch(
            f"/api/v1/conversations/{conv_id}/speakers",
            json={"speakers": [{"speaker_label": "SPEAKER_00", "role": "customer"}]},
            headers=_csrf(csrf_b),
        ).status_code
        == 404
    )


def test_a14_der_computation_and_cli_harness(tmp_path: Path) -> None:
    """A-14: Verify standard DER formula with permutation-invariant speaker mapping & CLI."""
    ref = [
        DiarizationTurn("SPK_A", 0, 5000),
        DiarizationTurn("SPK_B", 5000, 10000),
    ]
    # Exact match with permuted labels -> DER == 0.0
    hyp_perfect = [
        DiarizationTurn("SPEAKER_01", 0, 5000),
        DiarizationTurn("SPEAKER_00", 5000, 10000),
    ]
    perfect_res = compute_der(ref, hyp_perfect)
    assert perfect_res.der == 0.0
    assert perfect_res.false_alarm_ms == 0
    assert perfect_res.missed_speech_ms == 0
    assert perfect_res.speaker_confusion_ms == 0

    # 1000ms confusion out of 10000ms reference -> DER == 0.10
    hyp_10pct = [
        DiarizationTurn("SPEAKER_01", 0, 6000),
        DiarizationTurn("SPEAKER_00", 6000, 10000),
    ]
    res_10 = compute_der(ref, hyp_10pct)
    assert res_10.speaker_confusion_ms == 1000
    assert res_10.der == pytest.approx(0.10, abs=1e-6)

    ref_file = tmp_path / "ref.json"
    hyp_file = tmp_path / "hyp.json"
    ref_rows = [
        {"speaker_label": t.speaker_label, "start_ms": t.start_ms, "end_ms": t.end_ms} for t in ref
    ]
    hyp_rows = [
        {"speaker_label": t.speaker_label, "start_ms": t.start_ms, "end_ms": t.end_ms}
        for t in hyp_10pct
    ]
    ref_file.write_text(json.dumps(ref_rows), encoding="utf-8")
    hyp_file.write_text(json.dumps(hyp_rows), encoding="utf-8")
    args_pass = ["--reference", str(ref_file), "--hypothesis", str(hyp_file), "--threshold", "0.20"]
    args_fail = ["--reference", str(ref_file), "--hypothesis", str(hyp_file), "--threshold", "0.05"]
    assert der_cli_main(args_pass) == 0
    assert der_cli_main(args_fail) == 1

    # DEF-M3-08: Malformed DER datasets raise ValueError cleanly
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(
        json.dumps([{"speaker_label": "SPK_A", "start_ms": 5000, "end_ms": 1000}]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid bounds"):
        der_cli_main(["--reference", str(bad_file), "--hypothesis", str(hyp_file)])


def test_def_m3_07_same_org_sales_rep_cannot_read_or_patch_other_reps_speakers(
    auth_harness: AuthTestHarness,
) -> None:
    """DEF-M3-07: Sales rep lacking conv:read_all gets 403 on another rep's speakers."""
    from urllib.parse import parse_qs, urlparse

    owner_client, owner_csrf, _uid, _org_id = _register_and_login(
        auth_harness,
        email="diar-owner-idor@example.com",
        org_name="Diar Ownership Org",
    )
    owner_headers = _csrf(owner_csrf)
    conv_id = owner_client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Private Speaker Call"},
        headers=owner_headers,
    ).json()["id"]

    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": "diar-rep@example.com", "role": "sales"},
        headers=owner_headers,
    )
    assert inv.status_code == 201
    tok = parse_qs(urlparse(auth_harness.email_sink.invitation_outbox[-1].invitation_url).query)[
        "token"
    ][0]
    rep_client = auth_harness.new_client()
    acc = rep_client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200
    rep_headers = _csrf(acc.json()["csrf_token"])

    assert rep_client.get(f"/api/v1/conversations/{conv_id}/speakers").status_code == 403
    assert (
        rep_client.patch(
            f"/api/v1/conversations/{conv_id}/speakers",
            json={"speakers": [{"speaker_label": "SPEAKER_00", "role": "customer"}]},
            headers=rep_headers,
        ).status_code
        == 403
    )

    # DEF-CNV030-02 regression: duplicate speaker_label in batch rejected with HTTP 422
    dup_resp = owner_client.patch(
        f"/api/v1/conversations/{conv_id}/speakers",
        json={
            "speakers": [
                {"speaker_label": "SPEAKER_00", "role": "customer"},
                {"speaker_label": "SPEAKER_00", "role": "salesperson"},
            ]
        },
        headers=owner_headers,
    )
    assert dup_resp.status_code == 422


def test_def_cnv030_01_der_edge_cases_empty_ref_false_alarm_and_invalid_bounds(
    tmp_path: Path,
) -> None:
    """DEF-CNV030-01: empty ref + false alarm must not pass (DER=1.0); invalid bounds raise."""
    from app.speech.diarization_eval import main as eval_main

    fa_only = compute_der([], [DiarizationTurn("SPEAKER_00", 0, 1000)])
    assert fa_only.der == 1.0
    assert fa_only.false_alarm_ms == 1000

    with pytest.raises(ValueError, match="Invalid reference turn"):
        compute_der([DiarizationTurn("A", 500, 500)], [])

    with pytest.raises(ValueError, match="Invalid hypothesis turn"):
        compute_der([DiarizationTurn("A", 0, 1000)], [DiarizationTurn("B", -10, 500)])

    empty_ref = tmp_path / "empty_ref.json"
    hyp_file = tmp_path / "hyp.json"
    empty_ref.write_text("[]", encoding="utf-8")
    hyp_file.write_text(
        '[{"speaker_label": "SPEAKER_00", "start_ms": 0, "end_ms": 1000}]',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="at least one labelled speaker turn"):
        eval_main(["--reference", str(empty_ref), "--hypothesis", str(hyp_file)])

    with pytest.raises(ValueError, match="Threshold must be in"):
        eval_main(
            ["--reference", str(empty_ref), "--hypothesis", str(hyp_file), "--threshold", "1.5"]
        )


def test_pyannote_v4_diarize_output_speaker_diarization_support(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DEF-CNV030-04: PyannoteDiarizationAdapter supports pyannote 4.x DiarizeOutput."""
    import importlib
    import types
    from dataclasses import dataclass

    from pydantic import SecretStr

    from app.config import Settings
    from app.speech.diarization import PyannoteDiarizationAdapter

    @dataclass
    class _Seg:
        start: float
        end: float

    class _FakeAnnotation:
        def itertracks(self, *, yield_label: bool = True) -> list[tuple[_Seg, str, str]]:
            assert yield_label is True
            return [(_Seg(0.0, 1.5), "t0", "SPEAKER_A"), (_Seg(1.5, 3.0), "t1", "SPEAKER_B")]

    class _FakeDiarizeOutput:
        speaker_diarization = _FakeAnnotation()

    class _FakePipeline:
        @classmethod
        def from_pretrained(cls, model_id: str, *, token: str) -> object:
            assert model_id == "pyannote/speaker-diarization-community-1"
            assert token == "hf-test-secret-not-logged"
            return lambda _path, min_speakers=1, max_speakers=4: _FakeDiarizeOutput()

    fake_mod = types.SimpleNamespace(Pipeline=_FakePipeline)
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: fake_mod if name == "pyannote.audio" else real_import(name),
    )

    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFF")
    adapter = PyannoteDiarizationAdapter(
        settings=Settings(app_env="test", hf_token=SecretStr("hf-test-secret-not-logged"))
    )
    turns = adapter.diarize(wav, min_speakers=1, max_speakers=4)
    assert [(t.speaker_label, t.start_ms, t.end_ms) for t in turns] == [
        ("SPEAKER_00", 0, 1500),
        ("SPEAKER_01", 1500, 3000),
    ]


def test_def_cnv030_05_wav_in_memory_audio_input_avoids_torchcodec(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DEF-CNV030-05: 16-bit PCM WAV loads into waveform mapping when torch is available."""
    import array as py_array
    import importlib
    import types
    import wave

    from app.speech.diarization import _build_pyannote_audio_input

    wav = tmp_path / "pcm16.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(py_array.array("h", [0, 16384, -16384, 0]).tobytes())

    class _FakeTensor:
        def __init__(self, data: object) -> None:
            self.data = list(data)  # type: ignore[arg-type]

        def div(self, denom: float) -> _FakeTensor:
            return _FakeTensor([x / denom for x in self.data])

        def view(self, *_shape: int) -> _FakeTensor:
            return self

        def t(self) -> _FakeTensor:
            return self

        def contiguous(self) -> _FakeTensor:
            return self

    fake_torch = types.SimpleNamespace(
        float32="float32",
        tensor=lambda buf, dtype=None: _FakeTensor(buf),
    )
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: fake_torch if name == "torch" else real_import(name),
    )

    loaded = _build_pyannote_audio_input(wav)
    assert isinstance(loaded, dict)
    assert loaded["sample_rate"] == 16000
    assert isinstance(loaded["waveform"], _FakeTensor)
    assert loaded["waveform"].data == [0.0, 0.5, -0.5, 0.0]
