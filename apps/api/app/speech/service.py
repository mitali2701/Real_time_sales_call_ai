"""Consent-gated speech validation, normalization, transcription, & TTL cleanup service."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError

from app.ai.guards.security import mask_sensitive_text
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.service import ConsentService
from app.core.jobs import JobQueueRepository, JobRecord
from app.errors import ProblemError
from app.knowledge.storage import FileStorageBackend, FileStorageError
from app.speech.normalizer import AudioNormalizationError, normalize_audio_to_16k_mono_wav
from app.speech.repository import ConversationSegmentRecord, SpeechRepository
from app.speech.transcriber import (
    SpeechTranscriber,
    TranscribedSegment,
    TranscriptionError,
    WordTimestamp,
    build_speech_transcriber,
)
from app.speech.validator import AudioFormat, validate_audio_upload

logger = logging.getLogger(__name__)

SPEECH_TRANSCRIBE_JOB_TYPE = "speech.transcribe"


class SpeechPipelineService:
    """Orchestrates consent-checked audio uploads, transcription jobs, and TTL sweeping."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: FileStorageBackend,
        transcriber: SpeechTranscriber | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._transcriber = transcriber or build_speech_transcriber(settings)
        self._consent = ConsentService(settings=settings, storage=storage)

    async def upload_audio(
        self,
        *,
        consent_repo: ConsentRepository,
        speech_repo: SpeechRepository,
        jobs: JobQueueRepository,
        auth: AuthenticatedSession,
        conversation_id: uuid.UUID,
        audio_bytes: bytes,
        language: str | None = None,
        is_chunk: bool = False,
        chunk_index: int = 0,
    ) -> tuple[JobRecord, list[ConversationSegmentRecord]]:
        """Validate consent & binary audio, persist temp blob with TTL, and enqueue STT job."""
        conv = await self._consent.get_authorized_conversation(
            repo=consent_repo,
            auth=auth,
            conversation_id=conversation_id,
            required_permission="conv:write",
        )
        org_id = conv.org_id

        # Mandatory consent gate BEFORE storing any audio bytes (AC-15 / FR-CONV-01)
        await self._consent.require_consent(
            repo=consent_repo,
            org_id=org_id,
            conversation_id=conv.id,
            required_types=("recording", "transcription"),
        )

        if chunk_index < 0 or (not is_chunk and chunk_index != 0):
            raise ProblemError(
                status=422,
                title="Invalid chunk metadata",
                detail="chunk_index must be >= 0, and must be 0 when is_chunk is false.",
                problem_type="speech/invalid-chunk",
            )

        # Validate content magic bytes, polyglot markers, size & duration (R-02, S-04)
        validated = validate_audio_upload(
            audio_bytes,
            max_bytes=self._settings.max_audio_bytes,
            max_minutes=self._settings.max_audio_minutes,
        )

        now = datetime.now(UTC)
        ttl_expires = now + timedelta(seconds=self._settings.audio_temp_ttl_seconds)

        # Store strictly under opaque server-generated key (never use client filename!)
        blob = self._storage.put_bytes(
            org_id=org_id,
            extension=validated.audio_format,
            data=audio_bytes,
        )
        try:
            file_rec = await speech_repo.create_temp_audio_file(
                org_id=org_id,
                storage_key=blob.storage_key,
                content_type=validated.content_type,
                size_bytes=blob.size_bytes,
                sha256=blob.sha256,
                created_by=auth.user.id,
                expires_at=ttl_expires,
                now=now,
            )
            await consent_repo.update_conversation_audio(
                org_id=org_id,
                conversation_id=conv.id,
                audio_file_object_id=file_rec.id,
                duration_seconds=(
                    int(round(validated.duration_seconds))
                    if validated.duration_seconds is not None
                    else None
                ),
                status="processing",
                now=now,
            )

            job = await jobs.enqueue_job(
                org_id=org_id,
                job_type=SPEECH_TRANSCRIBE_JOB_TYPE,
                resource_type="conversation",
                resource_id=conv.id,
                payload={
                    "conversation_id": str(conv.id),
                    "file_object_id": str(file_rec.id),
                    "audio_format": validated.audio_format,
                    "language": (language or conv.language or "en").strip()[:16],
                    "is_chunk": bool(is_chunk),
                    "chunk_index": max(0, int(chunk_index)),
                },
                max_attempts=2,
                now=now,
            )
            await speech_repo.commit()
        except BaseException:
            # Never leave an orphan audio blob on disk if DB persistence fails or cancels
            with contextlib.suppress(FileStorageError):
                self._storage.delete_object(org_id=org_id, storage_key=blob.storage_key)
            raise

        segments: list[ConversationSegmentRecord] = []
        if self._settings.speech_process_inline:
            job, segments = await self.process_transcription_job(
                consent_repo=consent_repo,
                speech_repo=speech_repo,
                jobs=jobs,
                job=job,
            )
        # Opportunistically purge expired temporary audio blobs for this tenant under RLS
        with contextlib.suppress(SQLAlchemyError, FileStorageError, ProblemError):
            await self.sweep_expired_temp_audio(
                speech_repo=speech_repo,
                org_id=org_id,
                now=now,
            )
        return job, segments

    async def process_transcription_job(
        self,
        *,
        consent_repo: ConsentRepository,
        speech_repo: SpeechRepository,
        jobs: JobQueueRepository,
        job: JobRecord,
    ) -> tuple[JobRecord, list[ConversationSegmentRecord]]:
        """Normalize audio, run faster-whisper (with smaller-model retry), mask PII & cleanup."""
        now = datetime.now(UTC)
        org_id = job.org_id
        conv_id = uuid.UUID(str(job.payload["conversation_id"]))
        file_object_id = uuid.UUID(str(job.payload["file_object_id"]))
        audio_format: AudioFormat = job.payload.get("audio_format", "wav")
        language = str(job.payload.get("language") or "en")
        is_chunk = bool(job.payload.get("is_chunk", False))

        try:
            # Re-verify consent inside worker before processing audio
            await self._consent.require_consent(
                repo=consent_repo,
                org_id=org_id,
                conversation_id=conv_id,
                required_types=("recording", "transcription"),
            )

            file_rec = await speech_repo.get_file_object(org_id, file_object_id)
            if file_rec is None:
                raise TranscriptionError("Temporary audio file is missing or expired.")

            raw_bytes = self._storage.read_bytes(org_id=org_id, storage_key=file_rec.storage_key)
            normalized = await asyncio.to_thread(
                normalize_audio_to_16k_mono_wav,
                raw_bytes,
                source_format=audio_format,
                max_minutes=self._settings.max_audio_minutes,
                timeout_seconds=self._settings.ffmpeg_timeout_seconds,
            )

            try:
                stt_result = await asyncio.to_thread(
                    self._transcriber.transcribe,
                    normalized.wav_bytes,
                    language=language,
                    model_size=self._settings.whisper_model_size,
                )
            except TranscriptionError:
                supports_downgrade = bool(
                    getattr(self._transcriber, "supports_model_size_fallback", True)
                )
                if (
                    not supports_downgrade
                    or self._settings.whisper_fallback_model_size
                    == self._settings.whisper_model_size
                ):
                    raise
                # Blueprint Section 8.1: retry once with smaller local model size before failing
                stt_result = await asyncio.to_thread(
                    self._transcriber.transcribe,
                    normalized.wav_bytes,
                    language=language,
                    model_size=self._settings.whisper_fallback_model_size,
                )

            # Mask sensitive card/ID digits in both segment text and word-level timestamps
            sanitized_segments: list[TranscribedSegment] = []
            for seg in stt_result.segments:
                masked_text, redactions = mask_sensitive_text(seg.text)
                if seg.words:
                    masked_words: list[WordTimestamp] = []
                    for w in seg.words:
                        mw, w_red = mask_sensitive_text(w.word)
                        has_sensitive_digits = (
                            redactions > 0 and sum(ch.isdigit() for ch in w.word) >= 4
                        )
                        if w_red > 0 or has_sensitive_digits:
                            mw = "[MASKED]"
                        masked_words.append(
                            WordTimestamp(
                                word=mw,
                                start_ms=w.start_ms,
                                end_ms=w.end_ms,
                                probability=w.probability,
                            )
                        )
                    safe_words = tuple(masked_words)
                else:
                    safe_words = seg.words
                sanitized_segments.append(
                    TranscribedSegment(
                        segment_index=seg.segment_index,
                        start_ms=seg.start_ms,
                        end_ms=seg.end_ms,
                        text=masked_text,
                        confidence=seg.confidence,
                        words=safe_words,
                        speaker_label=seg.speaker_label,
                        speaker_role=seg.speaker_role,
                    )
                )

            persisted = await speech_repo.replace_segments(
                org_id=org_id,
                conversation_id=conv_id,
                segments=sanitized_segments,
                append=is_chunk,
                now=now,
            )

            bounds = await consent_repo.get_retention_bounds(org_id)
            delete_temp_audio = not bounds.audio_retention_enabled
            next_file_id: uuid.UUID | None = None if delete_temp_audio else file_object_id
            removed_key: str | None = None

            # Update conversation audio reference BEFORE deleting file_objects so
            # PostgreSQL's composite FK (org_id, audio_file_object_id) never fires
            # ON DELETE SET NULL on conversations.org_id.
            await consent_repo.update_conversation_audio(
                org_id=org_id,
                conversation_id=conv_id,
                audio_file_object_id=next_file_id,
                duration_seconds=int(round(normalized.duration_seconds)),
                status="transcribed",
                now=now,
            )
            if delete_temp_audio:
                # FR-PRIV-01: Delete temp audio DB reference now; remove disk blob after commit
                removed_key = await speech_repo.delete_file_object(org_id, file_object_id)
            finished_job = (
                await jobs.mark_succeeded(org_id=org_id, job_id=job.id, now=now) or job
            )
            await speech_repo.commit()
            if removed_key is not None:
                with contextlib.suppress(FileStorageError):
                    self._storage.delete_object(org_id=org_id, storage_key=removed_key)
            logger.info(
                "speech.transcribe.succeeded org_id=%s conv_id=%s segments=%d model=%s",
                org_id,
                conv_id,
                len(persisted),
                stt_result.model_size,
            )
            return finished_job, persisted
        except (
            AudioNormalizationError,
            TranscriptionError,
            FileStorageError,
            ProblemError,
        ) as exc:
            # Never log transcript text or audio content; leave temp blob until TTL sweeper
            await consent_repo.update_conversation_audio(
                org_id=org_id,
                conversation_id=conv_id,
                audio_file_object_id=file_object_id,
                duration_seconds=None,
                status="failed",
                now=now,
            )
            failed_job = (
                await jobs.mark_failed_or_retry(
                    org_id=org_id,
                    job_id=job.id,
                    error_message=str(exc),
                    retryable=False,
                    now=now,
                )
                or job
            )
            await speech_repo.commit()
            logger.warning(
                "speech.transcribe.failed org_id=%s conv_id=%s err_type=%s",
                org_id,
                conv_id,
                type(exc).__name__,
            )
            return failed_job, []

    async def sweep_expired_temp_audio(
        self,
        *,
        speech_repo: SpeechRepository,
        org_id: uuid.UUID,
        now: datetime | None = None,
    ) -> int:
        """Delete expired temporary audio blobs & FileObjects after failed/crashed jobs."""
        ts = now or datetime.now(UTC)
        expired = await speech_repo.list_expired_temp_audio_files(org_id=org_id, now=ts)
        keys_to_delete: list[str] = []
        for rec in expired:
            key = await speech_repo.delete_file_object(org_id, rec.id)
            if key is not None:
                keys_to_delete.append(key)
        if keys_to_delete:
            await speech_repo.commit()
            for key in keys_to_delete:
                with contextlib.suppress(FileStorageError):
                    self._storage.delete_object(org_id=org_id, storage_key=key)
        return len(keys_to_delete)
