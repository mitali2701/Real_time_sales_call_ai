"""CNV-026 tests for audio validation (S-04, R-02), transcription (R-01, R-03, R-04) & TTL."""

from __future__ import annotations

import io
import uuid
import wave
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from tests.auth.conftest import AuthTestHarness

from app.speech import (
    DeterministicStubTranscriber,
    SpeechPipelineService,
    compute_wer,
    sniff_audio_format,
)


def _make_wav_bytes(*, duration_seconds: float = 1.0, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_frames = int(sample_rate * duration_seconds)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()


def _register_and_login(
    harness: AuthTestHarness, *, email: str, org_name: str
) -> tuple[Any, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "StrongPassword!1234", "organization_name": org_name},
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    res = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!1234"},
    )
    assert res.status_code == 200
    body = res.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def _csrf(tok: str) -> dict[str, str]:
    return {"X-CSRF-Token": tok, "Origin": "https://testserver"}


def _grant_recording_and_transcription(client: Any, csrf: str, conv_id: str) -> None:
    for ctype in ("recording", "transcription"):
        res = client.post(
            f"/api/v1/conversations/{conv_id}/consent",
            json={"consent_type": ctype, "granted": True, "lawful_basis": "uploader_attestation"},
            headers=_csrf(csrf),
        )
        assert res.status_code == 201


def test_r01_r02_s04_audio_upload_consent_gate_magic_bytes_and_temp_cleanup(
    auth_harness: AuthTestHarness,
) -> None:
    """R-01 / R-02 / S-04: Consent enforced, bad files 415 without storage, temp audio cleaned."""
    client, csrf, _uid, org_id = _register_and_login(
        auth_harness, email="speech@acme.example", org_name="Speech Org"
    )
    conv_id = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Sales Call 1", "language": "en"},
        headers=_csrf(csrf),
    ).json()["id"]

    wav_data = _make_wav_bytes(duration_seconds=1.0)

    # Without consent -> HTTP 409 and nothing stored
    blocked = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("../../evil.wav", wav_data, "audio/wav")},
        headers=_csrf(csrf),
    )
    assert blocked.status_code == 409
    assert len(auth_harness.repo.file_objects) == 0

    _grant_recording_and_transcription(client, csrf, conv_id)

    # R-02 / S-04: Text, PDF, polyglot, zero-byte rejected with 415 and never stored
    for bad_name, bad_bytes in (
        ("fake.wav", b"Hello plain text masquerading as wav"),
        ("fake.mp3", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"),
        ("polyglot.wav", b"RIFF1234WAVE<script>alert(1)</script>"),
        ("empty.wav", b""),
    ):
        rej = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            files={"file": (bad_name, bad_bytes, "audio/wav")},
            headers=_csrf(csrf),
        )
        assert rej.status_code == 415
    assert len(auth_harness.repo.file_objects) == 0

    # Sniffing accepts valid WAV, MP3 (ID3), M4A (ftyp), WebM (EBML)
    assert sniff_audio_format(wav_data) == "wav"
    assert sniff_audio_format(b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00") == "mp3"
    assert sniff_audio_format(b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00") == "m4a"
    assert sniff_audio_format(b"\x1a\x45\xdf\xa3\x01\x00\x00\x00\x00\x00\x00\x00") == "webm"

    # R-01 / R-04: Valid WAV with path-traversal client filename succeeds, masks card, cleans temp
    ref_text = "I want the automatic SUV under USD 30000."
    app_ref: Any = auth_harness.client.app
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text=f"{ref_text} Card 4111111111111111."
    )
    ok = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("../../../client_secret_name.wav", wav_data, "audio/wav")},
        headers=_csrf(csrf),
    )
    assert ok.status_code == 202
    body = ok.json()
    assert body["job"]["state"] == "succeeded"
    assert len(body["segments"]) == 1
    seg = body["segments"][0]
    assert seg["start_ms"] == 0
    assert seg["end_ms"] > 0
    assert len(seg["words"]) >= 5
    # Luhn card masked before persistence!
    assert "4111111111111111" not in seg["text"]
    assert "[MASKED_CARD]" in seg["text"]
    assert compute_wer(ref_text, ref_text) == 0.0

    # Temp audio deleted immediately after successful transcription (audio_retention_enabled=False)
    assert len(auth_harness.repo.file_objects) == 0
    assert auth_harness.consent_repo.conversations[uuid.UUID(conv_id)].status == "transcribed"

    # R-03: Chunk upload appends segments cleanly
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(
        transcript_text="Second chunk follow-up question."
    )
    chunk_res = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("chunk1.wav", wav_data, "audio/wav")},
        data={"is_chunk": "true", "chunk_index": "1"},
        headers=_csrf(csrf),
    )
    assert chunk_res.status_code == 202
    segs_all = client.get(f"/api/v1/conversations/{conv_id}/segments").json()
    assert len(segs_all) == 2
    assert segs_all[0]["segment_index"] == 0
    assert segs_all[1]["segment_index"] == 1


@pytest.mark.anyio
async def test_failed_transcription_retry_and_ttl_sweeper_cleanup(
    auth_harness: AuthTestHarness,
) -> None:
    """STT retries with smaller model on failure; persistent failure leaves audio until TTL."""
    client, csrf, _uid, org_id = _register_and_login(
        auth_harness, email="ttl-speech@acme.example", org_name="TTL Speech Org"
    )
    conv_id = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Failing Call", "language": "en"},
        headers=_csrf(csrf),
    ).json()["id"]
    _grant_recording_and_transcription(client, csrf, conv_id)

    wav_data = _make_wav_bytes(duration_seconds=0.5)
    app_ref: Any = auth_harness.client.app
    failing_stt = DeterministicStubTranscriber(always_fail=True)
    app_ref.state.speech_transcriber = failing_stt

    res = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("fail.wav", wav_data, "audio/wav")},
        headers=_csrf(csrf),
    )
    assert res.status_code == 202
    assert res.json()["job"]["state"] == "failed"
    # Retried primary ("small") then fallback ("tiny")
    assert failing_stt.called_models == ["small", "tiny"]
    # Temp audio remains until TTL expires
    assert len(auth_harness.repo.file_objects) == 1

    # Sweeper before TTL removes 0; sweeper after TTL removes the expired temp audio
    svc = SpeechPipelineService(settings=auth_harness.settings, storage=auth_harness.storage)
    assert (
        await svc.sweep_expired_temp_audio(
            speech_repo=auth_harness.speech_repo,
            org_id=org_id,
            now=datetime.now(UTC) + timedelta(minutes=10),
        )
        == 0
    )
    assert (
        await svc.sweep_expired_temp_audio(
            speech_repo=auth_harness.speech_repo,
            org_id=org_id,
            now=datetime.now(UTC) + timedelta(hours=2),
        )
        == 1
    )
    assert len(auth_harness.repo.file_objects) == 0


def test_def_m3_04_worker_offloads_to_thread_and_strips_pii_from_words_json(
    auth_harness: AuthTestHarness,
) -> None:
    """DEF-M3-04: STT runs off the event loop via to_thread & PII never leaks into words_json."""
    import threading

    from app.speech.transcriber import TranscribedSegment, TranscriptionResult, WordTimestamp

    client, csrf, _uid, _org_id = _register_and_login(
        auth_harness, email="stt-pii@example.com", org_name="PII Speech Org"
    )
    conv_id = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Card Readout"},
        headers=_csrf(csrf),
    ).json()["id"]
    _grant_recording_and_transcription(client, csrf, conv_id)

    main_thread_id = threading.get_ident()
    worker_thread_ids: list[int] = []

    class _PiiTranscriber:
        def transcribe(
            self, wav_bytes: bytes, *, language: str = "en", model_size: str = "small"
        ) -> TranscriptionResult:
            del wav_bytes
            worker_thread_ids.append(threading.get_ident())
            return TranscriptionResult(
                language=language,
                model_size=model_size,
                duration_seconds=1.0,
                segments=(
                    TranscribedSegment(
                        segment_index=0,
                        start_ms=0,
                        end_ms=1000,
                        text="My card is 4532-0151-1283-0366 and SSN 123-45-6789.",
                        confidence=0.95,
                        words=(
                            WordTimestamp("4532-0151-1283-0366", 200, 600, 0.99),
                            WordTimestamp("123-45-6789", 700, 950, 0.99),
                        ),
                    ),
                ),
            )

    app_ref: Any = auth_harness.client.app
    app_ref.state.speech_transcriber = _PiiTranscriber()

    res = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("card.wav", _make_wav_bytes(duration_seconds=1.0), "audio/wav")},
        headers=_csrf(csrf),
    )
    assert res.status_code == 202, res.text
    segs = res.json()["segments"]
    assert len(segs) == 1
    assert "[MASKED_CARD]" in segs[0]["text"]
    assert "4532-0151-1283-0366" not in segs[0]["text"]
    assert "123-45-6789" not in segs[0]["text"]
    # Raw PII digits must not leak through words_json either, while preserving timestamps
    assert len(segs[0]["words"]) == 2
    assert all(w["word"] == "[MASKED]" for w in segs[0]["words"])
    assert "4532" not in str(segs[0]["words"])
    assert "123-45-6789" not in str(segs[0]["words"])
    assert worker_thread_ids and worker_thread_ids[0] != main_thread_id
    # DEF-M3-FINAL-03: Audio upload & transcription commit DB transactions durably
    assert auth_harness.repo.commits >= 2
