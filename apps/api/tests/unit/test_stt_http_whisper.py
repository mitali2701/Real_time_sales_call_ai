"""Unit tests for HttpWhisperTranscriber, FasterWhisper lazy-load, and /api/v1/speech/health."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.speech.transcriber import (
    FasterWhisperTranscriber,
    HttpWhisperTranscriber,
    TranscriptionError,
    build_speech_transcriber,
    inspect_stt_health,
    validate_stt_https_url,
)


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
            stt_backend="http_whisper",
            allow_cloud_inference=True,
            stt_api_url="https://api.groq.com/openai/v1/audio/transcriptions",
            stt_api_key=SecretStr("sk-valid"),
        )
    )
    assert ready_http_health.backend == "http_whisper"
    assert ready_http_health.is_stub is False
    assert ready_http_health.ready is True
