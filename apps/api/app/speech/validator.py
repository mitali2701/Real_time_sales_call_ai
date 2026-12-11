"""Audio magic-byte sniffing, polyglot rejection, size & duration caps (CNV-026, S-04, R-02)."""

from __future__ import annotations

import io
import wave
from dataclasses import dataclass
from typing import Literal

from app.errors import ProblemError

AudioFormat = Literal["wav", "mp3", "m4a", "webm"]

_FORMAT_TO_MIME: dict[AudioFormat, str] = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
}

_FORBIDDEN_SIGNATURES: tuple[bytes, ...] = (
    b"%PDF-",
    b"PK\x03\x04",
    b"<!DOCTYPE",
    b"<html",
    b"<script",
    b"<?xml",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF8",
    b"\x7fELF",
    b"MZ",
)


class UnsupportedAudioError(ProblemError):
    """HTTP 415 raised when uploaded bytes are not a permitted audio format (R-02, S-04)."""

    def __init__(self, detail: str = "Unsupported or invalid audio media content.") -> None:
        super().__init__(
            status=415,
            title="Unsupported media type",
            detail=detail,
            problem_type="speech/unsupported-media-type",
        )


class AudioTooLargeError(ProblemError):
    """HTTP 413 raised when audio upload exceeds configured byte limit."""

    def __init__(self, max_bytes: int) -> None:
        super().__init__(
            status=413,
            title="Audio file too large",
            detail=f"Audio upload exceeds maximum allowed size of {max_bytes} bytes.",
            problem_type="speech/payload-too-large",
        )


class AudioDurationError(ProblemError):
    """HTTP 422 raised when audio duration exceeds configured limit or header is corrupt."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            status=422,
            title="Invalid audio duration",
            detail=detail,
            problem_type="speech/invalid-duration",
        )


@dataclass(frozen=True, slots=True)
class ValidatedAudioUpload:
    """Sniffed & bounds-checked audio upload metadata (client filename excluded from disk)."""

    audio_format: AudioFormat
    content_type: str
    size_bytes: int
    duration_seconds: float | None


def _contains_polyglot_marker(head: bytes) -> bool:
    lowered = head[:512].lower()
    if b"<script" in lowered or b"<!doctype html" in lowered or b"%pdf-" in lowered:
        return True
    return any(head.startswith(sig) for sig in _FORBIDDEN_SIGNATURES)


def sniff_audio_format(data: bytes) -> AudioFormat:
    """Identify WAV, MP3, M4A, or WebM strictly by binary content signatures, never extension."""
    if not data or len(data) < 12:
        raise UnsupportedAudioError("Uploaded audio file is empty or truncated.")
    if _contains_polyglot_marker(data):
        raise UnsupportedAudioError("Uploaded content failed audio signature inspection.")

    # WAV: RIFF....WAVE
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    # WebM / Matroska EBML header
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    # M4A / MP4 ISO Base Media File Format ('ftyp' box at bytes 4..8)
    if data[4:8] == b"ftyp" and data[8:12] in {
        b"M4A ",
        b"M4B ",
        b"isom",
        b"iso2",
        b"mp41",
        b"mp42",
        b"qt  ",
    }:
        return "m4a"
    # MP3: ID3v2 tag or MPEG frame sync word (0xFF followed by 0xE0..0xFF mask, valid layer)
    if data[:3] == b"ID3":
        return "mp3"
    if data[0] == 0xFF and (data[1] & 0xE0) == 0xE0 and (data[1] & 0x06) != 0:
        return "mp3"

    raise UnsupportedAudioError(
        "File content is not a supported audio format (allowed: WAV, MP3, M4A, WebM)."
    )


def inspect_wav_duration_seconds(data: bytes) -> float:
    """Decode WAV header cleanly via stdlib wave module to verify integrity & exact duration."""
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            frame_rate = wf.getframerate()
            frames = wf.getnframes()
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
    except (wave.Error, EOFError, ValueError) as exc:
        raise UnsupportedAudioError("Corrupt or unreadable WAV audio header.") from exc

    if frame_rate <= 0 or channels <= 0 or sample_width <= 0:
        raise UnsupportedAudioError("Invalid WAV audio parameters.")
    return float(frames) / float(frame_rate)


def validate_audio_upload(
    data: bytes,
    *,
    max_bytes: int,
    max_minutes: int,
) -> ValidatedAudioUpload:
    """Validate audio upload size, binary content signature, and duration caps cleanly."""
    if not data:
        raise UnsupportedAudioError("Uploaded audio file is empty.")
    if len(data) > max_bytes:
        raise AudioTooLargeError(max_bytes)

    fmt = sniff_audio_format(data)
    duration_seconds: float | None = None
    if fmt == "wav":
        duration_seconds = inspect_wav_duration_seconds(data)
        if duration_seconds > float(max_minutes * 60):
            raise AudioDurationError(
                f"Audio duration ({duration_seconds:.1f}s) exceeds maximum "
                f"of {max_minutes} minutes."
            )

    return ValidatedAudioUpload(
        audio_format=fmt,
        content_type=_FORMAT_TO_MIME[fmt],
        size_bytes=len(data),
        duration_seconds=duration_seconds,
    )
