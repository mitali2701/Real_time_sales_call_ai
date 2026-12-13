"""FFmpeg-based 16 kHz mono WAV normalization with strict subprocess timeout & safety."""

from __future__ import annotations

import io
import shutil
import subprocess  # noqa: S404
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

from app.speech.validator import AudioFormat, inspect_wav_duration_seconds


class AudioNormalizationError(Exception):
    """Raised when ffmpeg or WAV decoding fails on corrupt/oversized audio."""


@dataclass(frozen=True, slots=True)
class NormalizedAudio:
    """Normalized 16 kHz mono 16-bit PCM WAV bytes and verified duration."""

    wav_bytes: bytes
    duration_seconds: float
    used_ffmpeg: bool


def _is_standard_16k_mono_wav(data: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getframerate() == 16000
                and wf.getsampwidth() == 2
                and wf.getcomptype() == "NONE"
            )
    except (wave.Error, EOFError, ValueError):
        return False


def normalize_audio_to_16k_mono_wav(
    data: bytes,
    *,
    source_format: AudioFormat,
    max_minutes: int = 45,
    timeout_seconds: float = 30.0,
) -> NormalizedAudio:
    """Normalize uploaded audio to 16 kHz mono PCM WAV inside a private temporary directory."""
    if source_format == "wav" and _is_standard_16k_mono_wav(data):
        dur = inspect_wav_duration_seconds(data)
        if dur > float(max_minutes * 60):
            raise AudioNormalizationError(
                f"Audio duration ({dur:.1f}s) exceeds {max_minutes} minute limit."
            )
        return NormalizedAudio(wav_bytes=data, duration_seconds=dur, used_ffmpeg=False)

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        if source_format == "wav":
            dur = inspect_wav_duration_seconds(data)
            if dur > float(max_minutes * 60):
                raise AudioNormalizationError(
                    f"Audio duration ({dur:.1f}s) exceeds {max_minutes} minute limit."
                )
            return NormalizedAudio(wav_bytes=data, duration_seconds=dur, used_ffmpeg=False)
        raise AudioNormalizationError(
            "FFmpeg binary is required to decode non-WAV audio formats."
        )

    with tempfile.TemporaryDirectory(prefix="convora-norm-") as work_dir:
        work_path = Path(work_dir)
        in_path = work_path / f"input.{source_format}"
        out_path = work_path / "normalized.wav"
        in_path.write_bytes(data)

        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-protocol_whitelist",
            "file",
            "-i",
            str(in_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-sample_fmt",
            "s16",
            "-t",
            str(max_minutes * 60 + 1),
            "-f",
            "wav",
            str(out_path),
        ]
        try:
            proc = subprocess.run(  # noqa: S603
                cmd,
                capture_output=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AudioNormalizationError("Audio normalization timed out.") from exc

        if proc.returncode != 0 or not out_path.is_file():
            raise AudioNormalizationError("Audio file could not be decoded or normalized.")

        wav_bytes = out_path.read_bytes()
        dur = inspect_wav_duration_seconds(wav_bytes)
        if dur > float(max_minutes * 60):
            raise AudioNormalizationError(
                f"Decoded audio duration ({dur:.1f}s) exceeds {max_minutes} minute limit."
            )
        return NormalizedAudio(wav_bytes=wav_bytes, duration_seconds=dur, used_ffmpeg=True)
