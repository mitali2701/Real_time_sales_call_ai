"""Speech validation, ffmpeg normalization, faster-whisper transcription & TTL cleanup."""

from app.speech.normalizer import (
    AudioNormalizationError,
    NormalizedAudio,
    normalize_audio_to_16k_mono_wav,
)
from app.speech.repository import (
    ConversationSegmentRecord,
    SpeechRepository,
    SqlSpeechRepository,
)
from app.speech.router import (
    AudioUploadOut,
    TranscriptSegmentOut,
    get_speech_repository,
    get_speech_transcriber,
    speech_router,
)
from app.speech.service import SPEECH_TRANSCRIBE_JOB_TYPE, SpeechPipelineService
from app.speech.transcriber import (
    DeterministicStubTranscriber,
    FasterWhisperTranscriber,
    SpeechTranscriber,
    TranscribedSegment,
    TranscriptionError,
    TranscriptionResult,
    WordTimestamp,
    build_speech_transcriber,
    compute_wer,
)
from app.speech.validator import (
    AudioDurationError,
    AudioFormat,
    AudioTooLargeError,
    UnsupportedAudioError,
    ValidatedAudioUpload,
    inspect_wav_duration_seconds,
    sniff_audio_format,
    validate_audio_upload,
)

__all__ = [
    "AudioDurationError",
    "AudioFormat",
    "AudioNormalizationError",
    "AudioTooLargeError",
    "AudioUploadOut",
    "ConversationSegmentRecord",
    "DeterministicStubTranscriber",
    "FasterWhisperTranscriber",
    "NormalizedAudio",
    "SPEECH_TRANSCRIBE_JOB_TYPE",
    "SpeechPipelineService",
    "SpeechRepository",
    "SpeechTranscriber",
    "SqlSpeechRepository",
    "TranscribedSegment",
    "TranscriptSegmentOut",
    "TranscriptionError",
    "TranscriptionResult",
    "UnsupportedAudioError",
    "ValidatedAudioUpload",
    "WordTimestamp",
    "build_speech_transcriber",
    "compute_wer",
    "get_speech_repository",
    "get_speech_transcriber",
    "inspect_wav_duration_seconds",
    "normalize_audio_to_16k_mono_wav",
    "sniff_audio_format",
    "speech_router",
    "validate_audio_upload",
]
