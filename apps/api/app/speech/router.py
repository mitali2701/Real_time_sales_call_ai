"""Authenticated HTTP routes for consent-gated audio uploads and transcript segments."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from pydantic import BaseModel, ConfigDict

from app.auth.csrf import verify_csrf_and_origin
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.router import get_consent_repository
from app.consent.service import ConsentService
from app.core.jobs import JobOut, JobQueueRepository, get_job_repository, job_to_out
from app.core.permissions import require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings
from app.errors import ProblemError
from app.knowledge.router import get_file_storage_backend
from app.knowledge.storage import FileStorageBackend
from app.speech.repository import (
    ConversationSegmentRecord,
    SpeechRepository,
)
from app.speech.repository import (
    get_speech_repository as get_speech_repository,
)
from app.speech.service import SpeechPipelineService
from app.speech.transcriber import (
    SpeechTranscriber,
    TranscriptionError,
    build_speech_transcriber,
    inspect_stt_health,
)

speech_router = APIRouter(tags=["speech"])


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TranscriptSegmentOut(_StrictModel):
    """Public timestamped transcript segment projection."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    segment_index: int
    speaker_label: str
    speaker_role: str
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None
    words: list[dict[str, Any]]
    created_at: datetime


class AudioUploadOut(_StrictModel):
    """HTTP 202 response for accepted audio upload / chunk transcription job."""

    conversation_id: uuid.UUID
    job: JobOut
    segments: list[TranscriptSegmentOut]


class SttHealthOut(_StrictModel):
    """Honest speech-to-text backend readiness & mode disclosure."""

    backend: str
    is_stub: bool
    ready: bool
    model: str
    max_audio_bytes: int
    max_audio_minutes: int
    ffmpeg_available: bool = True
    max_cloud_audio_bytes: int | None = None
    detail: str


# get_speech_repository is imported from app.speech.repository and re-exported here.


def get_speech_transcriber(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> SpeechTranscriber:
    """Resolve SpeechTranscriber from app state override or settings (fail closed as 503)."""
    cached = getattr(request.app.state, "speech_transcriber", None)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    try:
        return build_speech_transcriber(settings)
    except TranscriptionError as exc:
        raise ProblemError(
            status=503,
            title="Speech transcription unavailable",
            detail=str(exc),
            problem_type="speech/not-configured",
        ) from exc


def _to_segment_out(rec: ConversationSegmentRecord) -> TranscriptSegmentOut:
    return TranscriptSegmentOut(
        id=rec.id,
        conversation_id=rec.conversation_id,
        segment_index=rec.segment_index,
        speaker_label=rec.speaker_label,
        speaker_role=rec.speaker_role,
        start_ms=rec.start_ms,
        end_ms=rec.end_ms,
        text=rec.text,
        confidence=rec.confidence,
        words=rec.words,
        created_at=rec.created_at,
    )


@speech_router.post(
    "/conversations/{conversation_id}/audio",
    response_model=AudioUploadOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_conversation_audio(
    conversation_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    is_chunk: bool = Form(default=False),
    chunk_index: int = Form(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("upload", scope="org_or_ip")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    jobs: JobQueueRepository = Depends(get_job_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    transcriber: SpeechTranscriber = Depends(get_speech_transcriber),
    settings: Settings = Depends(get_app_settings),
) -> AudioUploadOut:
    """Upload full audio file or live recording chunk gated by consent & magic-byte checks."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )

    # Read bounded size + 1 byte so oversized payloads never exhaust RAM
    max_read = settings.max_audio_bytes + 1
    data = await file.read(max_read)

    svc = SpeechPipelineService(
        settings=settings,
        storage=storage,
        transcriber=transcriber,
    )
    job, segments = await svc.upload_audio(
        consent_repo=consent_repo,
        speech_repo=speech_repo,
        jobs=jobs,
        auth=auth,
        conversation_id=conversation_id,
        audio_bytes=data,
        language=language,
        is_chunk=is_chunk,
        chunk_index=chunk_index,
    )
    return AudioUploadOut(
        conversation_id=conversation_id,
        job=job_to_out(job),
        segments=[_to_segment_out(s) for s in segments],
    )


@speech_router.get(
    "/conversations/{conversation_id}/segments",
    response_model=list[TranscriptSegmentOut],
)
async def list_conversation_segments(
    conversation_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> list[TranscriptSegmentOut]:
    """Return ordered timestamped transcript segments for an authorized conversation."""
    consent_svc = ConsentService(settings=settings, storage=storage)
    conv = await consent_svc.get_authorized_conversation(
        repo=consent_repo,
        auth=auth,
        conversation_id=conversation_id,
        required_permission="conv:read",
    )
    segments = await speech_repo.list_segments(conv.org_id, conv.id)
    return [_to_segment_out(s) for s in segments]


@speech_router.get(
    "/speech/health",
    response_model=SttHealthOut,
    responses={401: {"description": "Authentication required"}, 403: {"description": "Forbidden"}},
)
async def speech_health(
    _auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    settings: Settings = Depends(get_app_settings),
) -> SttHealthOut:
    """Return configured STT backend status without loading Whisper model weights."""
    st = inspect_stt_health(settings)
    return SttHealthOut(
        backend=st.backend,
        is_stub=st.is_stub,
        ready=st.ready,
        model=st.model,
        max_audio_bytes=settings.max_audio_bytes,
        max_audio_minutes=settings.max_audio_minutes,
        ffmpeg_available=st.ffmpeg_available,
        max_cloud_audio_bytes=st.max_cloud_audio_bytes,
        detail=st.detail,
    )
