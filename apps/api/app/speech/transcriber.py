"""Speech-to-text transcriber protocol, faster-whisper adapter, stub & WER evaluation."""

from __future__ import annotations

import importlib
import importlib.util
import io
import ipaddress
import math
import re
import shutil
import socket
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from app.config import Settings

_WER_TOKEN_RE = re.compile(r"[a-z0-9']+")


class TranscriptionError(Exception):
    """Raised when speech transcription fails on both primary and fallback models."""


@dataclass(frozen=True, slots=True)
class WordTimestamp:
    """Word-level timestamp & confidence emitted by Whisper/faster-whisper."""

    word: str
    start_ms: int
    end_ms: int
    probability: float


@dataclass(frozen=True, slots=True)
class TranscribedSegment:
    """Single timestamped transcript segment."""

    segment_index: int
    start_ms: int
    end_ms: int
    text: str
    confidence: float
    words: tuple[WordTimestamp, ...] = ()
    speaker_label: str = "SPEAKER_00"
    speaker_role: str = "unknown"


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    """Normalized transcription output with language, duration, model size & segments."""

    language: str
    duration_seconds: float
    model_size: str
    segments: tuple[TranscribedSegment, ...]


class SpeechTranscriber(Protocol):
    """Swappable STT adapter protocol decoupling pipeline from faster-whisper weights."""

    def transcribe(
        self,
        wav_bytes: bytes,
        *,
        language: str | None = None,
        model_size: str = "small",
    ) -> TranscriptionResult:
        """Transcribe normalized 16 kHz mono WAV bytes into timestamped segments."""


class FasterWhisperTranscriber:
    """Runtime adapter wrapping `faster-whisper` with VAD & word timestamps (lazy import)."""

    def __init__(
        self,
        *,
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self._device = device
        self._compute_type = compute_type
        self._models: dict[str, Any] = {}

    def _get_model(self, model_size: str) -> Any:
        if model_size in self._models:
            return self._models[model_size]
        try:
            fw = importlib.import_module("faster_whisper")
        except ImportError as exc:
            raise TranscriptionError(
                "faster-whisper package is not installed in this runtime environment."
            ) from exc
        try:
            model = fw.WhisperModel(
                model_size,
                device=self._device,
                compute_type=self._compute_type,
            )
        except Exception as exc:
            raise TranscriptionError(
                f"faster-whisper model load failed ({type(exc).__name__})."
            ) from exc
        self._models[model_size] = model
        return model

    def transcribe(
        self,
        wav_bytes: bytes,
        *,
        language: str | None = None,
        model_size: str = "small",
    ) -> TranscriptionResult:
        model = self._get_model(model_size)
        with tempfile.TemporaryDirectory(prefix="convora-stt-") as work_dir:
            wav_path = Path(work_dir) / "audio.wav"
            wav_path.write_bytes(wav_bytes)
            try:
                raw_segments, info = model.transcribe(
                    str(wav_path),
                    language=language,
                    vad_filter=True,
                    word_timestamps=True,
                )
                segments: list[TranscribedSegment] = []
                for idx, seg in enumerate(raw_segments):
                    words_list: list[WordTimestamp] = []
                    for w in getattr(seg, "words", None) or ():
                        words_list.append(
                            WordTimestamp(
                                word=str(w.word).strip(),
                                start_ms=max(0, int(float(w.start) * 1000)),
                                end_ms=max(0, int(float(w.end) * 1000)),
                                probability=round(float(getattr(w, "probability", 0.9)), 3),
                            )
                        )
                    start_ms = max(0, int(float(seg.start) * 1000))
                    end_ms = max(start_ms, int(float(seg.end) * 1000))
                    segments.append(
                        TranscribedSegment(
                            segment_index=idx,
                            start_ms=start_ms,
                            end_ms=end_ms,
                            text=str(seg.text).strip(),
                            confidence=0.9,
                            words=tuple(words_list),
                        )
                    )
            except Exception as exc:
                raise TranscriptionError(
                    f"faster-whisper transcription failed ({type(exc).__name__})."
                ) from exc

        return TranscriptionResult(
            language=str(getattr(info, "language", language or "en")),
            duration_seconds=float(getattr(info, "duration", 0.0)),
            model_size=model_size,
            segments=tuple(segments),
        )


class DeterministicStubTranscriber:
    """Offline deterministic transcriber double for CI & regression testing (R-01, R-04)."""

    def __init__(
        self,
        *,
        transcript_text: str = (
            "Hello I am interested in the automatic SUV under USD 30000 "
            "and would like to schedule a test drive tomorrow."
        ),
        fail_on_models: set[str] | None = None,
        always_fail: bool = False,
    ) -> None:
        self._transcript_text = transcript_text
        self._fail_on_models = set(fail_on_models or set())
        self._always_fail = always_fail
        self.called_models: list[str] = []

    def transcribe(
        self,
        wav_bytes: bytes,
        *,
        language: str | None = None,
        model_size: str = "small",
    ) -> TranscriptionResult:
        self.called_models.append(model_size)
        if self._always_fail or model_size in self._fail_on_models:
            raise TranscriptionError(f"Simulated STT failure on model '{model_size}'.")

        duration_s = 2.0
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                if wf.getframerate() > 0:
                    duration_s = max(0.2, float(wf.getnframes()) / float(wf.getframerate()))
        except (wave.Error, EOFError, ValueError):
            pass

        tokens = self._transcript_text.split()
        total_ms = max(200, int(duration_s * 1000))
        step = max(50, total_ms // max(1, len(tokens)))
        words = tuple(
            WordTimestamp(
                word=tok,
                start_ms=idx * step,
                end_ms=(idx + 1) * step,
                probability=0.97,
            )
            for idx, tok in enumerate(tokens)
        )
        segment = TranscribedSegment(
            segment_index=0,
            start_ms=0,
            end_ms=max(total_ms, len(tokens) * step),
            text=self._transcript_text,
            confidence=0.96,
            words=words,
        )
        return TranscriptionResult(
            language=language or "en",
            duration_seconds=duration_s,
            model_size=model_size,
            segments=(segment,),
        )


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute standard Levenshtein Word Error Rate (WER) between reference and hypothesis."""
    ref = _WER_TOKEN_RE.findall(reference.lower())
    hyp = _WER_TOKEN_RE.findall(hypothesis.lower())
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r_tok in enumerate(ref, start=1):
        curr = [i] + [0] * len(hyp)
        for j, h_tok in enumerate(hyp, start=1):
            cost = 0 if r_tok == h_tok else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return round(prev[-1] / float(len(ref)), 4)


@dataclass(frozen=True, slots=True)
class SttHealthStatus:
    """Non-intrusive speech-to-text readiness & mode snapshot (never loads model weights)."""

    backend: str
    is_stub: bool
    ready: bool
    model: str
    detail: str
    ffmpeg_available: bool = True
    max_cloud_audio_bytes: int | None = None


def _is_non_canonical_numeric_host(host: str) -> bool:
    """Reject decimal/hex/octal/shorthand IPv4 host forms accepted by OS resolvers."""
    labels = host.split(".")
    if not labels:
        return False
    return all(
        re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", lbl) is not None
        for lbl in labels
    )


def _is_public_global_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def validate_stt_https_url(raw_url: str, *, resolve_dns: bool = True) -> str:
    """Validate an external HTTPS OpenAI-compatible transcription URL with SSRF protection."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise TranscriptionError("STT_API_URL must not be empty when STT_BACKEND=http_whisper.")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise TranscriptionError("STT_API_URL must use https://.")
    if parsed.username or parsed.password:
        raise TranscriptionError("STT_API_URL must not embed URL credentials.")
    if parsed.query or parsed.fragment:
        raise TranscriptionError("STT_API_URL must not include query parameters or fragments.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise TranscriptionError("STT_API_URL must specify a valid host.")
    if (
        host in {"localhost", "metadata.google.internal", "metadata.goog", "instance-data"}
        or host.endswith(".local")
        or host.endswith(".internal")
        or host.endswith(".localhost")
    ):
        raise TranscriptionError("STT_API_URL internal or metadata hostnames are forbidden.")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        if not _is_public_global_ip(ip):
            raise TranscriptionError("STT_API_URL must resolve to a public routable IP address.")
        return cleaned

    if _is_non_canonical_numeric_host(host):
        raise TranscriptionError("STT_API_URL must not use non-canonical numeric IPv4 notation.")

    if resolve_dns:
        port = parsed.port or 443
        try:
            infos = socket.getaddrinfo(host, port)
        except socket.gaierror as exc:
            raise TranscriptionError("STT_API_URL host could not be resolved.") from exc
        for info in infos:
            addr_raw = str(info[4][0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError:
                continue
            if not _is_public_global_ip(resolved_ip):
                raise TranscriptionError(
                    "STT_API_URL resolved to a private, loopback, or metadata IP; blocked."
                )
    return cleaned


MAX_CLOUD_AUDIO_BYTES = 25 * 1024 * 1024
_MAX_CLOUD_AUDIO_BYTES = MAX_CLOUD_AUDIO_BYTES


def _safe_float(value: Any, default: float) -> float:
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


class HttpWhisperTranscriber:
    """OpenAI-compatible HTTPS `/audio/transcriptions` adapter behind ALLOW_CLOUD_INFERENCE=true."""

    supports_model_size_fallback = False

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model: str = "whisper-large-v3-turbo",
        allow_cloud_inference: bool = False,
        timeout_seconds: float = 60.0,
        resolve_dns: bool = True,
        client: httpx.Client | None = None,
    ) -> None:
        if not allow_cloud_inference:
            raise TranscriptionError(
                "Cloud STT inference is disabled (ALLOW_CLOUD_INFERENCE=false)."
            )
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise TranscriptionError("STT_API_KEY is required when STT_BACKEND=http_whisper.")
        self._api_url = validate_stt_https_url(api_url, resolve_dns=resolve_dns)
        self._api_key = cleaned_key
        self._model = model.strip() or "whisper-large-v3-turbo"
        self._timeout = max(5.0, float(timeout_seconds))
        self._client = client

    def transcribe(
        self,
        wav_bytes: bytes,
        *,
        language: str | None = None,
        model_size: str = "small",
    ) -> TranscriptionResult:
        del model_size
        if len(wav_bytes) > _MAX_CLOUD_AUDIO_BYTES:
            raise TranscriptionError(
                "Normalized audio exceeds 25 MB cloud Whisper upload limit; "
                "upload a shorter clip or split into chunks."
            )
        form_data: dict[str, Any] = {
            "model": self._model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["segment", "word"],
        }
        if language:
            form_data["language"] = language

        headers = {"Authorization": f"Bearer {self._api_key}"}
        files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
        timeout = httpx.Timeout(connect=10.0, read=self._timeout, write=30.0, pool=10.0)

        try:
            if self._client is not None:
                resp = self._client.post(
                    self._api_url,
                    headers=headers,
                    data=form_data,
                    files=files,
                    timeout=timeout,
                    follow_redirects=False,
                )
            else:
                with httpx.Client() as managed_client:
                    resp = managed_client.post(
                        self._api_url,
                        headers=headers,
                        data=form_data,
                        files=files,
                        timeout=timeout,
                        follow_redirects=False,
                    )
        except httpx.TimeoutException as exc:
            raise TranscriptionError("HTTP Whisper transcription request timed out.") from exc
        except httpx.HTTPError as exc:
            raise TranscriptionError(
                f"HTTP Whisper transport failure ({type(exc).__name__})."
            ) from exc

        if resp.status_code in {401, 403}:
            raise TranscriptionError("HTTP Whisper provider rejected authentication credentials.")
        if resp.status_code == 429:
            raise TranscriptionError("HTTP Whisper provider rate limit exceeded (HTTP 429).")
        if resp.status_code >= 300:
            raise TranscriptionError(f"HTTP Whisper provider returned HTTP {resp.status_code}.")

        try:
            payload = resp.json()
        except ValueError as exc:
            raise TranscriptionError("HTTP Whisper provider returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise TranscriptionError("HTTP Whisper response must be a JSON object.")

        top_level_words: list[WordTimestamp] = []
        raw_top_words = payload.get("words")
        if isinstance(raw_top_words, list):
            for w in raw_top_words:
                if not isinstance(w, dict) or not str(w.get("word") or "").strip():
                    continue
                w_start = max(0, int(_safe_float(w.get("start"), 0.0) * 1000))
                w_end = max(w_start, int(_safe_float(w.get("end"), 0.0) * 1000))
                top_level_words.append(
                    WordTimestamp(
                        word=str(w["word"]).strip(),
                        start_ms=w_start,
                        end_ms=w_end,
                        probability=round(_safe_float(w.get("probability"), 0.9), 3),
                    )
                )

        raw_segments = payload.get("segments")
        segments: list[TranscribedSegment] = []
        if isinstance(raw_segments, list) and raw_segments:
            valid_raw_segs = [
                seg
                for seg in raw_segments
                if isinstance(seg, dict) and str(seg.get("text") or "").strip()
            ]
            assigned_word_indices: set[int] = set()
            last_seg_pos = len(valid_raw_segs) - 1
            for idx, seg in enumerate(valid_raw_segs):
                text_val = str(seg.get("text") or "").strip()
                start_ms = max(0, int(_safe_float(seg.get("start"), 0.0) * 1000))
                end_ms = max(start_ms, int(_safe_float(seg.get("end"), 0.0) * 1000))
                raw_words = seg.get("words") or []
                words: list[WordTimestamp] = []
                if isinstance(raw_words, list) and raw_words:
                    for w in raw_words:
                        if not isinstance(w, dict) or not str(w.get("word") or "").strip():
                            continue
                        w_start = max(0, int(_safe_float(w.get("start"), 0.0) * 1000))
                        w_end = max(w_start, int(_safe_float(w.get("end"), 0.0) * 1000))
                        words.append(
                            WordTimestamp(
                                word=str(w["word"]).strip(),
                                start_ms=w_start,
                                end_ms=w_end,
                                probability=round(_safe_float(w.get("probability"), 0.9), 3),
                            )
                        )
                elif top_level_words:
                    is_last = idx == last_seg_pos
                    for w_idx, w in enumerate(top_level_words):
                        if w_idx in assigned_word_indices:
                            continue
                        in_bounds = (
                            w.start_ms >= start_ms and w.start_ms <= end_ms
                            if is_last
                            else w.start_ms >= start_ms and w.start_ms < end_ms
                        )
                        if in_bounds:
                            assigned_word_indices.add(w_idx)
                            words.append(w)
                segments.append(
                    TranscribedSegment(
                        segment_index=idx,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        text=text_val,
                        confidence=0.9,
                        words=tuple(words),
                    )
                )
        else:
            full_text = str(payload.get("text") or "").strip()
            if full_text:
                duration_s = _safe_float(payload.get("duration"), 1.0)
                segments.append(
                    TranscribedSegment(
                        segment_index=0,
                        start_ms=0,
                        end_ms=max(200, int(duration_s * 1000)),
                        text=full_text,
                        confidence=0.9,
                        words=tuple(top_level_words),
                    )
                )

        return TranscriptionResult(
            language=str(payload.get("language") or language or "en"),
            duration_seconds=_safe_float(payload.get("duration"), 0.0),
            model_size=self._model,
            segments=tuple(segments),
        )


def inspect_stt_health(settings: Settings) -> SttHealthStatus:
    """Return honest STT backend status without importing or loading Whisper model weights."""
    mode = settings.stt_backend.strip().lower()
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    if mode == "http_whisper":
        if not settings.allow_cloud_inference:
            return SttHealthStatus(
                backend="http_whisper",
                is_stub=False,
                ready=False,
                model=settings.stt_api_model,
                detail="Cloud STT inference is disabled (ALLOW_CLOUD_INFERENCE=false).",
                ffmpeg_available=ffmpeg_ok,
                max_cloud_audio_bytes=MAX_CLOUD_AUDIO_BYTES,
            )
        has_key = bool(settings.stt_api_key and settings.stt_api_key.get_secret_value().strip())
        if not settings.stt_api_url.strip() or not has_key:
            return SttHealthStatus(
                backend="http_whisper",
                is_stub=False,
                ready=False,
                model=settings.stt_api_model,
                detail="STT_API_URL and STT_API_KEY must be configured for http_whisper.",
                ffmpeg_available=ffmpeg_ok,
                max_cloud_audio_bytes=MAX_CLOUD_AUDIO_BYTES,
            )
        try:
            validate_stt_https_url(settings.stt_api_url, resolve_dns=False)
        except TranscriptionError as exc:
            return SttHealthStatus(
                backend="http_whisper",
                is_stub=False,
                ready=False,
                model=settings.stt_api_model,
                detail=str(exc),
                ffmpeg_available=ffmpeg_ok,
                max_cloud_audio_bytes=MAX_CLOUD_AUDIO_BYTES,
            )
        return SttHealthStatus(
            backend="http_whisper",
            is_stub=False,
            ready=True,
            model=settings.stt_api_model,
            detail=(
                "Configured for OpenAI-compatible HTTPS Whisper transcription "
                "(max 25 MB normalized 16 kHz mono WAV per clip/chunk, ~13 min)."
            ),
            ffmpeg_available=ffmpeg_ok,
            max_cloud_audio_bytes=MAX_CLOUD_AUDIO_BYTES,
        )

    if mode == "faster_whisper" or (mode == "auto" and not settings.is_local_or_test):
        installed = importlib.util.find_spec("faster_whisper") is not None
        return SttHealthStatus(
            backend="faster_whisper",
            is_stub=False,
            ready=installed,
            model=(
                f"{settings.whisper_model_size} "
                f"({settings.whisper_device}/{settings.whisper_compute_type})"
            ),
            detail=(
                "Local faster-whisper lazy-load ready."
                if installed
                else "faster-whisper package is not installed in this runtime environment."
            ),
            ffmpeg_available=ffmpeg_ok,
        )

    return SttHealthStatus(
        backend="stub",
        is_stub=True,
        ready=True,
        model="deterministic-stub",
        detail=(
            "Stub transcription active (free-tier hosting): audio validation, consent gates, "
            "and PII masking run live, while transcript text is deterministic placeholder output."
        ),
        ffmpeg_available=ffmpeg_ok,
    )


def build_speech_transcriber(settings: Settings) -> SpeechTranscriber:
    """Select configured speech transcriber cleanly without downloading models in unit tests."""
    mode = settings.stt_backend.strip().lower()
    if mode == "http_whisper":
        api_key = settings.stt_api_key.get_secret_value() if settings.stt_api_key else ""
        return HttpWhisperTranscriber(
            api_url=settings.stt_api_url,
            api_key=api_key,
            model=settings.stt_api_model,
            allow_cloud_inference=settings.allow_cloud_inference,
            timeout_seconds=settings.stt_timeout_seconds,
        )
    if mode == "faster_whisper" or (mode == "auto" and not settings.is_local_or_test):
        return FasterWhisperTranscriber(
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )
    return DeterministicStubTranscriber()
