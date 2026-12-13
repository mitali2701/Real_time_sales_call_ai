"""Automatic speaker diarization engine, word-speaker alignment & role assignment (CNV-030)."""

from __future__ import annotations

import array
import importlib
import logging
import uuid
import wave
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.router import get_consent_repository
from app.core.db import set_tenant_context
from app.core.models import ConversationParticipant, ConversationSegment
from app.core.permissions import can, require_permission
from app.deps import get_app_settings, get_db_session
from app.errors import ProblemError
from app.orgs.repository import OrgRepository
from app.orgs.router import get_org_repository
from app.speech.repository import ConversationSegmentRecord, SpeechRepository
from app.speech.router import get_speech_repository
from app.speech.transcriber import TranscribedSegment

logger = logging.getLogger(__name__)

diarization_router = APIRouter(tags=["speech"])

SpeakerRole = Literal["salesperson", "customer", "unknown"]


class DiarizationUnavailableError(Exception):
    """Raised when gated pyannote diarization cannot run (missing package or HF_TOKEN)."""


@dataclass(frozen=True, slots=True)
class DiarizationTurn:
    """Time-bounded speaker turn detected by a diarization engine."""

    speaker_label: str
    start_ms: int
    end_ms: int
    confidence: float = 0.9


@dataclass(frozen=True, slots=True)
class ParticipantRecord:
    """Domain projection of a persisted `conversation_participants` row."""

    id: uuid.UUID
    org_id: uuid.UUID
    conversation_id: uuid.UUID
    speaker_label: str
    role: SpeakerRole
    confidence: float | None
    is_user_confirmed: bool
    mapped_user_id: uuid.UUID | None
    mapped_customer_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class DiarizationEngine(Protocol):
    """Protocol for pluggable speaker diarization engines (pyannote or single-speaker fallback)."""

    engine_name: str

    def diarize(
        self,
        wav_path: Path,
        *,
        min_speakers: int = 1,
        max_speakers: int = 4,
    ) -> list[DiarizationTurn]:
        """Identify speaker turns in a normalized 16 kHz mono WAV file."""


class SingleSpeakerFallbackDiarizationAdapter:
    """Deterministic single-speaker fallback when pyannote is unavailable."""

    engine_name = "single_speaker_fallback"

    def diarize(
        self,
        wav_path: Path,
        *,
        min_speakers: int = 1,
        max_speakers: int = 4,
    ) -> list[DiarizationTurn]:
        del wav_path, min_speakers, max_speakers
        return [
            DiarizationTurn(
                speaker_label="SPEAKER_00", start_ms=0, end_ms=3_600_000, confidence=1.0
            )
        ]


class PyannoteDiarizationAdapter:
    """Lazy pyannote.audio adapter reading HF_TOKEN only at runtime without logging it."""

    engine_name = "pyannote"

    def __init__(self, *, settings: Settings) -> None:
        self._model_id = settings.diarization_model
        self._hf_token = settings.hf_token

    def diarize(
        self,
        wav_path: Path,
        *,
        min_speakers: int = 1,
        max_speakers: int = 4,
    ) -> list[DiarizationTurn]:
        if self._hf_token is None or not self._hf_token.get_secret_value().strip():
            logger.info("speech.diarization.pyannote_skipped reason=missing_hf_token")
            raise DiarizationUnavailableError(
                "HF_TOKEN is not configured for gated pyannote diarization."
            )
        try:
            pyannote_audio = importlib.import_module("pyannote.audio")
        except ImportError as exc:
            logger.info("speech.diarization.pyannote_skipped reason=package_not_installed")
            raise DiarizationUnavailableError("pyannote.audio is not installed.") from exc

        pipeline_cls = getattr(pyannote_audio, "Pipeline", None)
        if pipeline_cls is None:
            raise DiarizationUnavailableError("pyannote.audio.Pipeline unavailable.")

        token = self._hf_token.get_secret_value().strip()
        audio_input = _build_pyannote_audio_input(wav_path)
        try:
            pipeline = pipeline_cls.from_pretrained(self._model_id, token=token)
            diarization = pipeline(
                audio_input,
                min_speakers=min_speakers,
                max_speakers=max_speakers,
            )
        except Exception as exc:
            # Never include token or raw exception credentials in logs or errors
            logger.warning(
                "speech.diarization.pyannote_failed error_type=%s", type(exc).__name__
            )
            raise DiarizationUnavailableError(
                f"pyannote diarization failed ({type(exc).__name__})."
            ) from exc

        annotation = getattr(diarization, "speaker_diarization", diarization)
        turns: list[DiarizationTurn] = []
        raw_labels: dict[str, str] = {}
        for segment, _track, speaker in annotation.itertracks(yield_label=True):
            raw_key = str(speaker)
            if raw_key not in raw_labels:
                raw_labels[raw_key] = f"SPEAKER_{len(raw_labels):02d}"
            turns.append(
                DiarizationTurn(
                    speaker_label=raw_labels[raw_key],
                    start_ms=max(0, int(round(segment.start * 1000))),
                    end_ms=max(1, int(round(segment.end * 1000))),
                    confidence=0.9,
                )
            )
        return turns


def _build_pyannote_audio_input(wav_path: Path) -> dict[str, object] | str:
    """Decode 16-bit PCM WAV into in-memory torch waveform to avoid torchcodec DLL issues."""
    if wav_path.suffix.lower() != ".wav":
        return str(wav_path)
    try:
        torch = importlib.import_module("torch")
        with wave.open(str(wav_path), "rb") as wf:
            if wf.getsampwidth() != 2 or wf.getcomptype() != "NONE":
                return str(wav_path)
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            raw_frames = wf.readframes(wf.getnframes())
    except (ImportError, wave.Error, OSError, EOFError):
        return str(wav_path)

    samples = array.array("h")
    samples.frombytes(raw_frames)
    if not samples:
        return str(wav_path)
    tensor = torch.tensor(samples, dtype=torch.float32).div(32768.0)
    waveform = tensor.view(-1, channels).t().contiguous()
    return {"waveform": waveform, "sample_rate": sample_rate}


def build_diarization_engine(settings: Settings) -> DiarizationEngine:
    """Select pyannote when configured with HF_TOKEN, otherwise safe single-speaker fallback."""
    if settings.diarization_backend.strip().lower() == "pyannote":
        return PyannoteDiarizationAdapter(settings=settings)
    return SingleSpeakerFallbackDiarizationAdapter()


def diarize_with_fallback(
    *,
    wav_path: Path,
    engine: DiarizationEngine,
    min_speakers: int = 1,
    max_speakers: int = 4,
) -> tuple[list[DiarizationTurn], str]:
    """Run diarization engine and degrade cleanly to single-speaker fallback on error (R-06)."""
    try:
        turns = engine.diarize(wav_path, min_speakers=min_speakers, max_speakers=max_speakers)
        if turns:
            return turns, engine.engine_name
    except DiarizationUnavailableError:
        pass
    fallback = SingleSpeakerFallbackDiarizationAdapter()
    return fallback.diarize(wav_path, min_speakers=1, max_speakers=1), fallback.engine_name


def _overlap_ms(a_start: int, a_end: int, b_start: int, b_end: int) -> int:
    return max(0, min(a_end, b_end) - max(a_start, b_start))


def align_words_to_speakers(
    segments: list[TranscribedSegment],
    turns: list[DiarizationTurn],
) -> list[TranscribedSegment]:
    """Assign stable SPEAKER_XX labels to transcript segments by maximum time overlap (R-05)."""
    if not turns:
        return [replace(seg, speaker_label="SPEAKER_00") for seg in segments]

    label_map: dict[str, str] = {}
    normalized_turns: list[DiarizationTurn] = []
    for turn in sorted(turns, key=lambda t: (t.start_ms, t.end_ms)):
        if turn.speaker_label not in label_map:
            label_map[turn.speaker_label] = f"SPEAKER_{len(label_map):02d}"
        normalized_turns.append(replace(turn, speaker_label=label_map[turn.speaker_label]))

    aligned: list[TranscribedSegment] = []
    for seg in segments:
        best_label = "SPEAKER_00"
        best_overlap = -1
        totals: dict[str, int] = {}
        for turn in normalized_turns:
            ov = _overlap_ms(seg.start_ms, seg.end_ms, turn.start_ms, turn.end_ms)
            if ov > 0:
                totals[turn.speaker_label] = totals.get(turn.speaker_label, 0) + ov
        if totals:
            best_label = max(totals.items(), key=lambda item: item[1])[0]
        else:
            # Nearest turn midpoint fallback
            seg_mid = (seg.start_ms + seg.end_ms) // 2
            nearest = min(
                normalized_turns,
                key=lambda t: abs(((t.start_ms + t.end_ms) // 2) - seg_mid),
            )
            best_label = nearest.speaker_label
            best_overlap = 0
        del best_overlap
        aligned.append(replace(seg, speaker_label=best_label))
    return aligned


def suggest_speaker_roles(
    segments: list[TranscribedSegment],
    *,
    existing_participants: list[ParticipantRecord] | None = None,
    two_channel: bool = False,
) -> dict[str, SpeakerRole]:
    """Assign speaker roles in priority order: two-channel -> user-confirmed -> first-speaker."""
    labels_in_order: list[str] = []
    for seg in segments:
        if seg.speaker_label not in labels_in_order:
            labels_in_order.append(seg.speaker_label)

    roles: dict[str, SpeakerRole] = {}
    if two_channel:
        for idx, label in enumerate(labels_in_order):
            roles[label] = "salesperson" if idx == 0 else "customer"
    else:
        for idx, label in enumerate(labels_in_order):
            if idx == 0:
                roles[label] = "salesperson"
            elif idx == 1:
                roles[label] = "customer"
            else:
                roles[label] = "unknown"

    # User-confirmed overrides take precedence over heuristic suggestions
    if existing_participants:
        for part in existing_participants:
            if part.is_user_confirmed:
                roles[part.speaker_label] = part.role

    return roles


def extract_customer_dialogue(segments: list[ConversationSegmentRecord]) -> list[str]:
    """Extract customer-attributed utterance texts in chronological order (R-07)."""
    ordered = sorted(segments, key=lambda s: (s.start_ms, s.segment_index))
    return [seg.text for seg in ordered if seg.speaker_role == "customer"]


class ParticipantRepository(Protocol):
    """Tenant-scoped persistence for diarization participants & segment role updates."""

    async def list_participants(
        self, *, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ParticipantRecord]:
        """List speaker participant mappings for a conversation within org_id."""

    async def upsert_participant_roles(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        updates: list[tuple[str, SpeakerRole, bool, uuid.UUID | None, uuid.UUID | None]],
        now: datetime,
    ) -> list[ParticipantRecord]:
        """Upsert participant speaker roles and propagate role changes to conversation_segments."""

    async def commit(self) -> None:
        """Commit pending participant & segment role updates."""


def _to_participant_record(row: ConversationParticipant) -> ParticipantRecord:
    return ParticipantRecord(
        id=row.id,
        org_id=row.org_id,
        conversation_id=row.conversation_id,
        speaker_label=row.speaker_label,
        role=row.role,  # type: ignore[arg-type]
        confidence=float(row.confidence) if row.confidence is not None else None,
        is_user_confirmed=bool(row.is_user_confirmed),
        mapped_user_id=row.mapped_user_id,
        mapped_customer_id=row.mapped_customer_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlParticipantRepository:
    """PostgreSQL RLS-enforced repository for `conversation_participants`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_participants(
        self, *, org_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[ParticipantRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = (
            select(ConversationParticipant)
            .where(
                ConversationParticipant.org_id == org_id,
                ConversationParticipant.conversation_id == conversation_id,
            )
            .order_by(ConversationParticipant.speaker_label.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_participant_record(r) for r in rows]

    async def upsert_participant_roles(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        updates: list[tuple[str, SpeakerRole, bool, uuid.UUID | None, uuid.UUID | None]],
        now: datetime,
    ) -> list[ParticipantRecord]:
        await set_tenant_context(self._session, org_id)
        for speaker_label, role, is_confirmed, user_id, customer_id in updates:
            confidence = Decimal("1.000") if is_confirmed else Decimal("0.850")
            upsert_stmt = (
                pg_insert(ConversationParticipant)
                .values(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    conversation_id=conversation_id,
                    speaker_label=speaker_label,
                    role=role,
                    confidence=confidence,
                    is_user_confirmed=is_confirmed,
                    mapped_user_id=user_id,
                    mapped_customer_id=customer_id,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[
                        ConversationParticipant.org_id,
                        ConversationParticipant.conversation_id,
                        ConversationParticipant.speaker_label,
                    ],
                    set_={
                        "role": role,
                        "confidence": confidence,
                        "is_user_confirmed": is_confirmed,
                        "mapped_user_id": user_id,
                        "mapped_customer_id": customer_id,
                        "updated_at": now,
                    },
                )
            )
            await self._session.execute(upsert_stmt)

            await self._session.execute(
                update(ConversationSegment)
                .where(
                    ConversationSegment.org_id == org_id,
                    ConversationSegment.conversation_id == conversation_id,
                    ConversationSegment.speaker_label == speaker_label,
                )
                .values(speaker_role=role)
            )

        await self._session.flush()
        return await self.list_participants(org_id=org_id, conversation_id=conversation_id)

    async def commit(self) -> None:
        """Commit active transaction for HTTP request durability."""
        await self._session.commit()


def get_participant_repository(
    session: AsyncSession = Depends(get_db_session),
) -> ParticipantRepository:
    """Provide SQL-backed ParticipantRepository scoped to active DB session."""
    return SqlParticipantRepository(session)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpeakerAssignmentIn(_StrictModel):
    """Single speaker label to role reassignment entry."""

    speaker_label: str = Field(min_length=1, max_length=64)
    role: SpeakerRole
    mapped_user_id: uuid.UUID | None = None
    mapped_customer_id: uuid.UUID | None = None


class SpeakersUpdateIn(_StrictModel):
    """Batch speaker role confirmation/reassignment payload."""

    speakers: list[SpeakerAssignmentIn] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _reject_duplicate_labels(self) -> SpeakersUpdateIn:
        seen: set[str] = set()
        for item in self.speakers:
            if item.speaker_label in seen:
                raise ValueError(f"Duplicate speaker_label in batch: {item.speaker_label}")
            seen.add(item.speaker_label)
        return self


class ParticipantOut(_StrictModel):
    """Public speaker participant role mapping."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    speaker_label: str
    role: SpeakerRole
    confidence: float | None
    is_user_confirmed: bool
    mapped_user_id: uuid.UUID | None
    mapped_customer_id: uuid.UUID | None
    updated_at: datetime


class SpeakersResponseOut(_StrictModel):
    """Conversation speaker role mappings and extracted customer dialogue preview."""

    conversation_id: uuid.UUID
    participants: list[ParticipantOut]
    customer_utterance_count: int


def _to_participant_out(rec: ParticipantRecord) -> ParticipantOut:
    return ParticipantOut(
        id=rec.id,
        conversation_id=rec.conversation_id,
        speaker_label=rec.speaker_label,
        role=rec.role,
        confidence=rec.confidence,
        is_user_confirmed=rec.is_user_confirmed,
        mapped_user_id=rec.mapped_user_id,
        mapped_customer_id=rec.mapped_customer_id,
        updated_at=rec.updated_at,
    )


def _require_org(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Select an active organization before managing conversation speakers.",
            problem_type="tenancy/active-org-required",
        )
    return auth.active_org_id


def _assert_speaker_access(
    auth: AuthenticatedSession, conv: object, required_permission: str
) -> None:
    """Enforce resource-level ownership unless caller holds org-wide `conv:read_all`."""
    if not can(auth, "conv:read_all") and not can(auth, required_permission, conv):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail=f"Missing resource permission: {required_permission}.",
            problem_type="auth/forbidden",
        )


@diarization_router.get(
    "/conversations/{conversation_id}/speakers",
    response_model=SpeakersResponseOut,
)
async def list_conversation_speakers(
    conversation_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    participant_repo: ParticipantRepository = Depends(get_participant_repository),
) -> SpeakersResponseOut:
    """List diarized speaker labels and roles for a tenant-scoped conversation."""
    org_id = _require_org(auth)
    conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
    if conv is None:
        raise ProblemError(
            status=404,
            title="Conversation not found",
            detail="Conversation does not exist in the active organization.",
            problem_type="conversations/not-found",
        )
    _assert_speaker_access(auth, conv, "conv:read")
    participants = await participant_repo.list_participants(
        org_id=org_id, conversation_id=conversation_id
    )
    segments = await speech_repo.list_segments(org_id=org_id, conversation_id=conversation_id)
    customer_lines = extract_customer_dialogue(segments)
    return SpeakersResponseOut(
        conversation_id=conversation_id,
        participants=[_to_participant_out(p) for p in participants],
        customer_utterance_count=len(customer_lines),
    )


@diarization_router.patch(
    "/conversations/{conversation_id}/speakers",
    response_model=SpeakersResponseOut,
)
async def update_conversation_speakers(
    conversation_id: uuid.UUID,
    payload: SpeakersUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    participant_repo: ParticipantRepository = Depends(get_participant_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    settings: Settings = Depends(get_app_settings),
) -> SpeakersResponseOut:
    """Confirm or reassign speaker roles (e.g. salesperson/customer) and sync segments (R-05)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org(auth)
    conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
    if conv is None:
        raise ProblemError(
            status=404,
            title="Conversation not found",
            detail="Conversation does not exist in the active organization.",
            problem_type="conversations/not-found",
        )
    _assert_speaker_access(auth, conv, "conv:write")

    for item in payload.speakers:
        if item.mapped_user_id is not None:
            member = await org_repo.get_member_by_user(
                org_id=org_id, user_id=item.mapped_user_id
            )
            if member is None or member.status != "active":
                raise ProblemError(
                    status=422,
                    title="Invalid speaker user mapping",
                    detail="mapped_user_id must belong to an active member of this organization.",
                    problem_type="validation-error",
                )
        if item.mapped_customer_id is not None:
            cust = await consent_repo.get_customer(org_id, item.mapped_customer_id)
            if cust is None:
                raise ProblemError(
                    status=422,
                    title="Invalid speaker customer mapping",
                    detail="mapped_customer_id does not exist in this organization.",
                    problem_type="validation-error",
                )

    now = datetime.now(UTC)
    updates: list[tuple[str, SpeakerRole, bool, uuid.UUID | None, uuid.UUID | None]] = [
        (item.speaker_label, item.role, True, item.mapped_user_id, item.mapped_customer_id)
        for item in payload.speakers
    ]
    participants = await participant_repo.upsert_participant_roles(
        org_id=org_id,
        conversation_id=conversation_id,
        updates=updates,
        now=now,
    )
    await participant_repo.commit()
    segments = await speech_repo.list_segments(org_id=org_id, conversation_id=conversation_id)
    customer_lines = extract_customer_dialogue(segments)
    return SpeakersResponseOut(
        conversation_id=conversation_id,
        participants=[_to_participant_out(p) for p in participants],
        customer_utterance_count=len(customer_lines),
    )
