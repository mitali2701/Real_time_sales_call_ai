"""Speech-to-text transcriber protocol, faster-whisper adapter, stub & WER evaluation."""

from __future__ import annotations

import importlib
import io
import re
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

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
        model = fw.WhisperModel(
            model_size,
            device=self._device,
            compute_type=self._compute_type,
        )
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
                raise TranscriptionError(f"faster-whisper transcription failed: {exc}") from exc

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


def build_speech_transcriber(settings: Settings) -> SpeechTranscriber:
    """Select configured speech transcriber cleanly without downloading models in unit tests."""
    mode = settings.stt_backend.strip().lower()
    if mode == "faster_whisper" or (mode == "auto" and not settings.is_local_or_test):
        return FasterWhisperTranscriber()
    return DeterministicStubTranscriber()
