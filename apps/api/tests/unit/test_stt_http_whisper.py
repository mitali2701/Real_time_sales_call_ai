"""Unit tests for HttpWhisperTranscriber, FasterWhisper lazy-load, and /api/v1/speech/health."""

from __future__ import annotations

import io
import socket
import sys
import types
import wave
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from pypdf.errors import LimitReachedError

from app.auth.email import EmailDeliveryError, HttpsEmailSender
from app.config import Settings
from app.deps import get_app_settings
from app.knowledge.parsers import DocumentParseError
from app.knowledge.parsers.pdf import _strip_hidden_pdf_operators
from app.speech.transcriber import (
    DeterministicStubTranscriber,
    FasterWhisperTranscriber,
    HttpWhisperTranscriber,
    TranscriptionError,
    build_speech_transcriber,
    inspect_stt_health,
    validate_stt_https_url,
)
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://api.groq.com/openai/v1/audio/transcriptions",
        "https://user:pass@api.groq.com/openai/v1/audio/transcriptions",
        "https://api.groq.com/openai/v1/audio/transcriptions?a=1",
        "https://localhost/v1/audio/transcriptions",
        "https://127.0.0.1/v1/audio/transcriptions",
        "https://10.0.0.1/v1/audio/transcriptions",
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/v1",
    ],
)
def test_validate_stt_https_url_blocks_ssrf_and_non_https(bad_url: str) -> None:
    """STT external URL guard rejects non-HTTPS, private IPs, and cloud metadata hosts."""
    with pytest.raises(TranscriptionError):
        validate_stt_https_url(bad_url, resolve_dns=False)


def test_http_whisper_fails_closed_without_cloud_opt_in_or_key() -> None:
    """build_speech_transcriber rejects http_whisper when ALLOW_CLOUD_INFERENCE=false."""
    with pytest.raises(TranscriptionError, match="ALLOW_CLOUD_INFERENCE=false"):
        build_speech_transcriber(
            Settings(
                stt_backend="http_whisper",
                allow_cloud_inference=False,
                stt_api_url="https://api.groq.com/openai/v1/audio/transcriptions",
                stt_api_key=SecretStr("sk-stt-secret"),
            )
        )

    with pytest.raises(TranscriptionError, match="STT_API_KEY"):
        HttpWhisperTranscriber(
            api_url="https://api.groq.com/openai/v1/audio/transcriptions",
            api_key="",
            allow_cloud_inference=True,
            resolve_dns=False,
        )


def test_http_whisper_transcribes_verbose_json_and_plain_text() -> None:
    """HttpWhisperTranscriber parses verbose_json segments/words and plain text fallback."""
    seen_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("Authorization", ""))
        return httpx.Response(
            200,
            json={
                "language": "en",
                "duration": 3.5,
                "text": "Interested in automatic SUV",
                "segments": [
                    {
                        "start": 0.0,
                        "end": 3.5,
                        "text": "Interested in automatic SUV",
                        "words": [
                            {"word": "Interested", "start": 0.0, "end": 0.9, "probability": 0.98},
                            {"word": "SUV", "start": 2.4, "end": 3.5, "probability": 0.95},
                        ],
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        transcriber = HttpWhisperTranscriber(
            api_url="https://api.example-stt.test/v1/audio/transcriptions",
            api_key="sk-stt-live-key",
            model="whisper-large-v3-turbo",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=client,
        )
        res = transcriber.transcribe(b"RIFF....WAVE", language="en")

    assert seen_headers == ["Bearer sk-stt-live-key"]
    assert res.language == "en"
    assert res.duration_seconds == 3.5
    assert res.model_size == "whisper-large-v3-turbo"
    assert len(res.segments) == 1
    assert res.segments[0].text == "Interested in automatic SUV"
    assert [w.word for w in res.segments[0].words] == ["Interested", "SUV"]


def test_http_whisper_error_mapping_never_leaks_api_key() -> None:
    """HTTP 401/429/500 and timeout raise TranscriptionError without exposing STT_API_KEY."""
    secret_key = "sk-stt-do-not-expose-123"

    def make_transcriber(status_code: int) -> HttpWhisperTranscriber:
        def _handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(status_code, text=f"upstream denied {secret_key}")

        return HttpWhisperTranscriber(
            api_url="https://api.example-stt.test/v1/audio/transcriptions",
            api_key=secret_key,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.Client(transport=httpx.MockTransport(_handler)),
        )

    with pytest.raises(TranscriptionError) as exc401:
        make_transcriber(401).transcribe(b"RIFF")
    assert secret_key not in str(exc401.value)

    with pytest.raises(TranscriptionError, match="429"):
        make_transcriber(429).transcribe(b"RIFF")

    with pytest.raises(TranscriptionError, match="503"):
        make_transcriber(503).transcribe(b"RIFF")

    def _timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    t_timeout = HttpWhisperTranscriber(
        api_url="https://api.example-stt.test/v1/audio/transcriptions",
        api_key=secret_key,
        allow_cloud_inference=True,
        resolve_dns=False,
        client=httpx.Client(transport=httpx.MockTransport(_timeout_handler)),
    )
    with pytest.raises(TranscriptionError, match="timed out"):
        t_timeout.transcribe(b"RIFF")


def test_faster_whisper_is_lazy_loaded_and_inspect_stt_health_is_honest() -> None:
    """FasterWhisperTranscriber loads zero weights on init; inspect_stt_health reports honestly."""
    fw = FasterWhisperTranscriber(device="cpu", compute_type="int8")
    assert fw._models == {}

    stub_health = inspect_stt_health(Settings(stt_backend="stub"))
    assert stub_health.backend == "stub"
    assert stub_health.is_stub is True
    assert stub_health.ready is True
    assert "placeholder" in stub_health.detail.lower()

    gated_health = inspect_stt_health(
        Settings(stt_backend="http_whisper", allow_cloud_inference=False)
    )
    assert gated_health.backend == "http_whisper"
    assert gated_health.is_stub is False
    assert gated_health.ready is False
    assert "ALLOW_CLOUD_INFERENCE=false" in gated_health.detail

    ready_http_health = inspect_stt_health(
        Settings(
            _env_file=None,
            stt_backend="http_whisper",
            allow_cloud_inference=True,
            stt_api_url="https://api.groq.com/openai/v1/audio/transcriptions",
            stt_api_key=SecretStr("test-valid-key"),
        )
    )
    assert ready_http_health.backend == "http_whisper"
    assert ready_http_health.is_stub is False
    assert ready_http_health.ready is True

    ssrf_http_health = inspect_stt_health(
        Settings(
            _env_file=None,
            stt_backend="http_whisper",
            allow_cloud_inference=True,
            stt_api_url="https://169.254.169.254/latest/meta-data",
            stt_api_key=SecretStr("test-valid-key"),
        )
    )
    assert ssrf_http_health.backend == "http_whisper"
    assert ssrf_http_health.ready is False
    assert "public routable IP" in ssrf_http_health.detail


def _make_valid_wav_bytes(duration_ms: int = 250) -> bytes:
    buf = io.BytesIO()
    sample_rate = 16000
    num_frames = int(sample_rate * duration_ms / 1000)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_frames)
    return buf.getvalue()


def test_http_whisper_plain_text_null_probability_top_words_redirects_and_25mb_cap() -> None:
    """Covers plain-text fallback, top-level words, null probability, 302, malformed JSON, 25MB."""
    seen_bodies: list[bytes] = []

    def top_words_handler(request: httpx.Request) -> httpx.Response:
        seen_bodies.append(request.content)
        return httpx.Response(
            200,
            json={
                "language": "en",
                "duration": "nan",
                "text": "Hello world 4532-0151-1283-0366",
                "words": [
                    {"word": "Hello", "start": 0.0, "end": 0.5, "probability": None},
                    {"word": "world", "start": 0.5, "end": 1.0, "probability": "inf"},
                    # Exact boundary word at 1.0s must belong ONLY to segment 1 (not duplicated!)
                    {"word": "secret", "start": 1.0, "end": 1.5, "probability": "bad"},
                ],
                "segments": [
                    {"start": 0.0, "end": 1.0, "text": "Hello world"},
                    {"start": 1.0, "end": 2.0, "text": "secret"},
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(top_words_handler)) as c1:
        t1 = HttpWhisperTranscriber(
            api_url="https://api.example-stt.test/v1/audio/transcriptions",
            api_key="test-key-one",
            model="whisper-large-v3-turbo",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=c1,
        )
        r1 = t1.transcribe(b"RIFF....WAVE", language="en")
    assert r1.duration_seconds == 0.0
    assert len(r1.segments) == 2
    assert [w.word for w in r1.segments[0].words] == ["Hello", "world"]
    assert [w.word for w in r1.segments[1].words] == ["secret"]
    assert r1.segments[0].words[0].probability == 0.9
    assert r1.segments[0].words[1].probability == 0.9
    assert b"verbose_json" in seen_bodies[0]
    assert b"timestamp_granularities[]" in seen_bodies[0]
    assert b"audio/wav" in seen_bodies[0]

    # Plain-text fallback when `segments` key is absent
    def plain_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"language": "en", "duration": 2.0, "text": "Plain text"})

    with httpx.Client(transport=httpx.MockTransport(plain_handler)) as c2:
        t2 = HttpWhisperTranscriber(
            api_url="https://api.example-stt.test/v1/audio/transcriptions",
            api_key="test-key-two",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=c2,
        )
        r2 = t2.transcribe(b"RIFF....WAVE")
    assert len(r2.segments) == 1
    assert r2.segments[0].text == "Plain text"
    assert r2.segments[0].end_ms == 2000

    # HTTP 302 redirect, 403 forbidden, malformed JSON, non-dict JSON, and >25 MB WAV cap
    for status_code, body, match_str in (
        (302, "redirect", "HTTP 302"),
        (403, "denied", "authentication"),
        (200, "not-json", "invalid JSON"),
        (200, "[1, 2, 3]", "JSON object"),
    ):
        def _err_handler(
            _req: httpx.Request,
            sc: int = status_code,
            b: str = body,
        ) -> httpx.Response:
            return httpx.Response(sc, text=b)

        with httpx.Client(transport=httpx.MockTransport(_err_handler)) as cerr:
            terr = HttpWhisperTranscriber(
                api_url="https://api.example-stt.test/v1/audio/transcriptions",
                api_key="test-key-err",
                allow_cloud_inference=True,
                resolve_dns=False,
                client=cerr,
            )
            with pytest.raises(TranscriptionError, match=match_str):
                terr.transcribe(b"RIFF")

    oversized = b"\x00" * (25 * 1024 * 1024 + 1)
    t_cap = HttpWhisperTranscriber(
        api_url="https://api.example-stt.test/v1/audio/transcriptions",
        api_key="test-key-cap",
        allow_cloud_inference=True,
        resolve_dns=False,
    )
    with pytest.raises(TranscriptionError, match="25 MB"):
        t_cap.transcribe(oversized)


def test_speech_health_route_and_http_whisper_pipeline_security(
    auth_harness: AuthTestHarness,
) -> None:
    """Verifies /speech/health authz, 503 on misconfig, consent/MIME gates, PII mask & no retry."""
    anon = auth_harness.new_client()
    assert anon.get("/api/v1/speech/health").status_code == 401

    client, csrf, _uid, org_id = _register_and_login(
        auth_harness, email="stt-route@example.com", org_name="Speech Hardening Org"
    )
    headers = _csrf(csrf)
    app = client.app
    assert isinstance(app, FastAPI)

    # 1. GET /api/v1/speech/health reports stub honestly under test defaults
    h_resp = client.get("/api/v1/speech/health")
    assert h_resp.status_code == 200, h_resp.text
    assert h_resp.json()["backend"] == "stub"
    assert h_resp.json()["is_stub"] is True

    # 2. Misconfigured http_whisper returns clean 503 (never unhandled 500)
    conv_resp = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "upload", "title": "Whisper E2E"},
    )
    assert conv_resp.status_code == 201, conv_resp.text
    conv_id = conv_resp.json()["id"]

    bad_stt_cfg = Settings(_env_file=None, stt_backend="http_whisper", allow_cloud_inference=False)
    app.state.speech_transcriber = None
    prev_settings_override = app.dependency_overrides.get(get_app_settings)
    app.dependency_overrides[get_app_settings] = lambda: bad_stt_cfg
    try:
        h_bad = client.get("/api/v1/speech/health")
        assert h_bad.status_code == 200
        assert h_bad.json()["ready"] is False

        up_503 = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("clip.wav", _make_valid_wav_bytes(), "audio/wav")},
        )
        assert up_503.status_code == 503, up_503.text
    finally:
        if prev_settings_override is not None:
            app.dependency_overrides[get_app_settings] = prev_settings_override
        else:
            app.dependency_overrides.pop(get_app_settings, None)

    # 3. Consent (409) and invalid MIME/magic-byte (415) block BEFORE any outbound Whisper call
    outbound_calls = 0

    def _counting_429(_req: httpx.Request) -> httpx.Response:
        nonlocal outbound_calls
        outbound_calls += 1
        return httpx.Response(429, text="rate limited")

    t_429 = HttpWhisperTranscriber(
        api_url="https://api.example-stt.test/v1/audio/transcriptions",
        api_key="test-key-429",
        allow_cloud_inference=True,
        resolve_dns=False,
        client=httpx.Client(transport=httpx.MockTransport(_counting_429)),
    )
    app.state.speech_transcriber = t_429
    try:
        # Missing consent -> 409, zero outbound calls
        r_409 = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("clip.wav", _make_valid_wav_bytes(), "audio/wav")},
        )
        assert r_409.status_code == 409
        assert outbound_calls == 0

        # Grant required recording + transcription consent
        for kind in ("recording", "transcription"):
            c_res = client.post(
                f"/api/v1/conversations/{conv_id}/consent",
                headers=headers,
                json={
                    "consent_type": kind,
                    "granted": True,
                    "lawful_basis": "uploader_attestation",
                },
            )
            assert c_res.status_code == 201, c_res.text

        # Polyglot/bad magic bytes -> 415, zero outbound calls
        r_415 = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("fake.wav", b"<html><script>alert(1)</script></html>", "audio/wav")},
        )
        assert r_415.status_code == 415
        assert outbound_calls == 0

        # Valid WAV against 429 -> fires EXACTLY ONE outbound call (no duplicate retry!)
        r_fail = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("clip.wav", _make_valid_wav_bytes(), "audio/wav")},
        )
        assert r_fail.status_code == 202, r_fail.text
        assert r_fail.json()["job"]["state"] == "failed"
        assert "429" in (r_fail.json()["job"]["last_error"] or "")
        assert r_fail.json()["segments"] == []
        assert outbound_calls == 1

        # Successful Whisper response masks card PII (including contiguous boundary words) & cleans
        def _ok_pii(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "language": "en",
                    "duration": 2.0,
                    "words": [
                        {"word": "Hello", "start": 0.0, "end": 0.5},
                        {"word": "4532-0151-1283-0366", "start": 1.0, "end": 1.8},
                    ],
                    "segments": [
                        {"start": 0.0, "end": 1.0, "text": "Hello there"},
                        {"start": 1.0, "end": 2.0, "text": "My card is 4532-0151-1283-0366 thanks"},
                    ],
                },
            )

        app.state.speech_transcriber = HttpWhisperTranscriber(
            api_url="https://api.example-stt.test/v1/audio/transcriptions",
            api_key="test-key-ok",
            allow_cloud_inference=True,
            resolve_dns=False,
            client=httpx.Client(transport=httpx.MockTransport(_ok_pii)),
        )
        r_ok = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("clip.wav", _make_valid_wav_bytes(), "audio/wav")},
        )
        assert r_ok.status_code == 202, r_ok.text
        segs: list[dict[str, Any]] = r_ok.json()["segments"]
        assert len(segs) == 2
        # Boundary sensitive token must NOT bleed into segment 0 and MUST be masked in segment 1
        assert [w["word"] for w in segs[0]["words"]] == ["Hello"]
        assert "4532" not in segs[1]["text"]
        assert "[MASKED" in segs[1]["text"] or "****" in segs[1]["text"]
        assert segs[1]["words"][0]["word"] == "[MASKED]"
        # Temp audio file object must be deleted when audio_retention_enabled=False
        remaining_files = [
            f for f in auth_harness.repo.file_objects.values() if f.org_id == org_id
        ]
        # Only the failed-job file may remain; the succeeded upload's file was purged
        assert len(remaining_files) <= 1
    finally:
        app.state.speech_transcriber = None


@pytest.mark.anyio
async def test_phase6_security_guards_db_echo_email_ssrf_pdf_bomb_and_whisper_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies DB_ECHO block, email SSRF/DNS/302, PDF LimitReachedError, and sanitized Whisper."""
    with pytest.raises(ValueError, match="DB_ECHO"):
        Settings(_env_file=None, app_env="production", db_echo=True)

    for bad_email_url in (
        "https://localhost/emails",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/emails",
        "https://user:pass@api.resend.com/emails",
        "https://2130706433/emails",
        "https://0x7f000001/emails",
        "https://127.1/emails",
    ):
        with pytest.raises(EmailDeliveryError):
            HttpsEmailSender(
                api_url=bad_email_url,
                api_key="test-email-key",
                from_address="noreply@convora.example",
            )

    def _redirect_302(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})

    sender = HttpsEmailSender(
        api_url="https://api.resend.com/emails",
        api_key="test-email-key",
        from_address="noreply@convora.example",
        transport=httpx.MockTransport(_redirect_302),
    )
    with pytest.raises(EmailDeliveryError, match="302"):
        await sender._post_email(
            to_email="user@example.com",
            subject="Test",
            text_body="Body",
        )

    # DNS rebinding to metadata IP blocked before outbound POST
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _h, _p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))],
    )
    live_sender = HttpsEmailSender(
        api_url="https://rebinding.example.test/emails",
        api_key="test-email-key",
        from_address="noreply@convora.example",
    )
    with pytest.raises(EmailDeliveryError, match="private, loopback, or metadata"):
        await live_sender._post_email(
            to_email="user@example.com",
            subject="Test",
            text_body="Body",
        )

    # PDF LimitReachedError converts to non-retryable DocumentParseError (never swallowed)
    bomb_stream = MagicMock()
    bomb_stream.get_data.side_effect = LimitReachedError("limit reached")
    bomb_page = MagicMock()
    bomb_page.get_contents.return_value = bomb_stream
    with pytest.raises(DocumentParseError, match="decompression"):
        _strip_hidden_pdf_operators(bomb_page)

    # FasterWhisperTranscriber sanitizes model initialization errors
    fake_fw = types.ModuleType("faster_whisper")

    def _boom_model(*_a: object, **_kw: object) -> object:
        raise RuntimeError("/internal/secret/path failed to load")

    fake_fw.WhisperModel = _boom_model  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    fw = FasterWhisperTranscriber(device="cpu", compute_type="int8")
    with pytest.raises(TranscriptionError) as fw_exc:
        fw._get_model("tiny")
    assert "RuntimeError" in str(fw_exc.value)
    assert "/internal/secret/path" not in str(fw_exc.value)


def test_secretstr_config_masking_and_ssrf_numeric_hosts() -> None:
    """Verify SecretStr masks sensitive settings and SSRF rejects non-canonical numeric hosts."""
    from app.ai.adapters.base import LLMUnsafeUrlError, validate_public_https_endpoint
    from app.speech.transcriber import validate_stt_https_url

    secret_val = "sentinel-secret-value-for-repr-masking-check"
    s = Settings(
        _env_file=None,
        app_env="test",
        database_url=f"postgresql+asyncpg://u:{secret_val}@localhost/db",
        database_url_migrations=f"postgresql+asyncpg://admin:{secret_val}@localhost/db",
        secret_key=secret_val,
        email_api_key=secret_val,
        data_encryption_key=secret_val,
        data_encryption_previous_keys=secret_val,
        llm_api_key=secret_val,
        stt_api_key=secret_val,
    )
    rendered = repr(s) + "\n" + str(s)
    assert secret_val not in rendered
    assert s.validated_secret_key == secret_val
    assert s.validated_data_encryption_key == secret_val
    assert s.parsed_previous_data_encryption_keys == (secret_val,)

    # Non-canonical numeric IPv4 SSRF forms blocked even with resolve_dns=False
    for bad_host in ("https://2130706433/v1", "https://0x7f000001/v1", "https://127.1/v1"):
        with pytest.raises(TranscriptionError, match="non-canonical numeric IPv4"):
            validate_stt_https_url(bad_host, resolve_dns=False)
        with pytest.raises(LLMUnsafeUrlError, match="non-canonical numeric IPv4"):
            validate_public_https_endpoint(bad_host, resolve_dns=False)


def test_upload_audio_opportunistically_sweeps_expired_temp_blobs(
    auth_harness: AuthTestHarness,
) -> None:
    """Uploading audio sweeps previously expired temp audio blobs for the active org."""
    from dataclasses import replace as dc_replace
    from datetime import UTC, datetime, timedelta

    client, csrf, _uid, org_id = _register_and_login(
        auth_harness, email="sweep@example.com", org_name="Audio Sweep Org"
    )
    headers = _csrf(csrf)
    conv_id = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "upload", "title": "Sweep Check"},
    ).json()["id"]
    for kind in ("recording", "transcription"):
        assert (
            client.post(
                f"/api/v1/conversations/{conv_id}/consent",
                headers=headers,
                json={
                    "consent_type": kind,
                    "granted": True,
                    "lawful_basis": "uploader_attestation",
                },
            ).status_code
            == 201
        )

    app_ref = client.app
    assert isinstance(app_ref, FastAPI)
    app_ref.state.speech_transcriber = DeterministicStubTranscriber(always_fail=True)
    fail_res = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        headers=headers,
        files={"file": ("fail.wav", _make_valid_wav_bytes(), "audio/wav")},
    )
    assert fail_res.status_code == 202
    assert fail_res.json()["job"]["state"] == "failed"
    assert len(auth_harness.repo.file_objects) == 1
    stale_fid = next(iter(auth_harness.repo.file_objects))
    auth_harness.repo.file_objects[stale_fid] = dc_replace(
        auth_harness.repo.file_objects[stale_fid],
        expires_at=datetime.now(UTC) - timedelta(hours=1),
    )

    # Next upload under stub transcriber succeeds and opportunistically sweeps expired blob
    app_ref.state.speech_transcriber = DeterministicStubTranscriber()
    ok_res = client.post(
        f"/api/v1/conversations/{conv_id}/audio",
        headers=headers,
        files={"file": ("ok.wav", _make_valid_wav_bytes(), "audio/wav")},
    )
    assert ok_res.status_code == 202
    assert stale_fid not in auth_harness.repo.file_objects
    assert org_id is not None


def test_http_whisper_health_and_normalized_25mb_pipeline_failure(
    auth_harness: AuthTestHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/speech/health exposes 25 MB limit and oversized WAV fails without HTTP post."""
    client, csrf, _uid, _org_id = _register_and_login(
        auth_harness, email="stt-25mb@example.com", org_name="Groq Sizing Org"
    )
    headers = _csrf(csrf)
    app_ref = client.app
    assert isinstance(app_ref, FastAPI)

    import secrets

    fake_key = f"test-{secrets.token_hex(8)}"
    cloud_settings = Settings(
        _env_file=None,
        stt_backend="http_whisper",
        allow_cloud_inference=True,
        stt_api_url="https://api.groq.com/openai/v1/audio/transcriptions",
        stt_api_key=SecretStr(fake_key),
    )
    app_ref.dependency_overrides[get_app_settings] = lambda: cloud_settings
    health = client.get("/api/v1/speech/health")
    assert health.status_code == 200, health.text
    h_json = health.json()
    assert h_json["backend"] == "http_whisper"
    assert h_json["max_cloud_audio_bytes"] == 25 * 1024 * 1024
    assert "25 MB normalized" in h_json["detail"]

    conv_id = client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "upload", "title": "25 MB Limit Call"},
    ).json()["id"]
    for kind in ("recording", "transcription"):
        assert (
            client.post(
                f"/api/v1/conversations/{conv_id}/consent",
                headers=headers,
                json={
                    "consent_type": kind,
                    "granted": True,
                    "lawful_basis": "uploader_attestation",
                },
            ).status_code
            == 201
        )

    called_upstream = False

    def _fail_if_called(_req: httpx.Request) -> httpx.Response:
        nonlocal called_upstream
        called_upstream = True
        return httpx.Response(500)

    # Simulate ffmpeg normalizing an MP3/M4A clip into >25 MB 16 kHz mono WAV (~14 min clip)
    from app.speech import service as speech_service_mod
    from app.speech.normalizer import NormalizedAudio

    monkeypatch.setattr(
        speech_service_mod,
        "normalize_audio_to_16k_mono_wav",
        lambda *_a, **_kw: NormalizedAudio(
            wav_bytes=b"\x00" * (25 * 1024 * 1024 + 64),
            duration_seconds=840.0,
            used_ffmpeg=True,
        ),
    )

    with httpx.Client(transport=httpx.MockTransport(_fail_if_called)) as http_client:
        app_ref.state.speech_transcriber = HttpWhisperTranscriber(
            api_url="https://api.groq.com/openai/v1/audio/transcriptions",
            api_key=fake_key,
            model=cloud_settings.stt_api_model,
            allow_cloud_inference=True,
            resolve_dns=False,
            client=http_client,
        )
        res = client.post(
            f"/api/v1/conversations/{conv_id}/audio",
            headers=headers,
            files={"file": ("long.wav", _make_valid_wav_bytes(), "audio/wav")},
        )
    assert res.status_code == 202, res.text
    payload = res.json()
    assert payload["job"]["state"] == "failed"
    assert "25 MB" in (payload["job"]["last_error"] or "")
    assert payload["segments"] == []
    assert called_upstream is False
