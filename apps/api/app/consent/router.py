"""Authenticated API endpoints for conversations, consent capture/gates, and privacy deletes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import (
    ConsentRecordItem,
    ConsentRepository,
    ConsentType,
    ConversationChannel,
    ConversationRecord,
    LawfulBasis,
)
from app.consent.repository import (
    get_consent_repository as get_consent_repository,
)
from app.consent.service import ConsentService
from app.core.permissions import can, require_permission
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.knowledge.router import get_file_storage_backend
from app.knowledge.storage import FileStorageBackend
from app.orgs.setup import SetupRepository, get_setup_repository
from app.speech.repository import SpeechRepository, get_speech_repository

consent_router = APIRouter(tags=["conversations-consent"])


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationCreateIn(_StrictModel):
    """Create conversation payload scoped cleanly to session active_org_id."""

    customer_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    channel: ConversationChannel = "upload"
    title: str = Field(default="", max_length=200)
    language: str = Field(default="en", min_length=2, max_length=16)


class ConversationOut(_StrictModel):
    """Public conversation summary projection."""

    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    owner_user_id: uuid.UUID | None
    channel: str
    title: str
    language: str
    duration_seconds: int | None
    status: str
    handoff_required: bool
    handoff_reason: str = ""
    started_at: datetime
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ConsentDecisionIn(_StrictModel):
    """Append-only consent grant or withdrawal decision payload."""

    consent_type: ConsentType
    granted: bool
    lawful_basis: LawfulBasis = "uploader_attestation"
    notice_version: str = Field(default="v1", min_length=1, max_length=32)
    delete_derived_data: bool = False


class ConsentOut(_StrictModel):
    """Recorded consent event + immediate cascade deletion flag."""

    id: uuid.UUID
    org_id: uuid.UUID
    conversation_id: uuid.UUID
    customer_id: uuid.UUID | None
    consent_type: str
    granted: bool
    notice_version: str
    notice_text: str
    lawful_basis: str
    captured_by: uuid.UUID | None
    captured_at: datetime
    withdrawn_at: datetime | None
    derived_data_deleted: bool = False


class ConsentStateOut(_StrictModel):
    """Effective latest consent per category + full append-only history."""

    conversation_id: uuid.UUID
    effective: dict[str, bool]
    history: list[ConsentOut]


class HandoffIn(_StrictModel):
    """Explicit human handoff escalation request for a conversation."""

    reason: str = Field(min_length=2, max_length=500)


class LiveGateOut(_StrictModel):
    """Live capture consent gate verification response."""

    conversation_id: uuid.UUID
    allowed: bool
    effective: dict[str, bool]


class PrivacyDeleteIn(_StrictModel):
    """Customer data-subject cascading deletion request."""

    customer_id: uuid.UUID


class PrivacyDeleteOut(_StrictModel):
    """Metadata-only privacy cascade completion summary."""

    customer_id: uuid.UUID
    conversations_deleted: int
    audio_blobs_removed: int


class RetentionPurgeOut(_StrictModel):
    """Metadata-only summary of manually triggered organization retention purge."""

    conversations_deleted: int
    audio_blobs_removed: int


class PrivacyExportSegmentOut(_StrictModel):
    """Redacted transcript segment inside a GDPR customer export."""

    id: uuid.UUID
    segment_index: int
    speaker_label: str
    speaker_role: str
    start_ms: int
    end_ms: int
    text: str


class PrivacyExportConversationOut(_StrictModel):
    """Conversation, consent audit trail, and transcript segments inside customer export."""

    conversation: ConversationOut
    consent_history: list[ConsentOut]
    segments: list[PrivacyExportSegmentOut]


class PrivacyExportCustomerOut(_StrictModel):
    """Customer profile included in GDPR subject access export."""

    id: uuid.UUID
    org_id: uuid.UUID
    full_name: str
    email: str
    phone: str
    source: str
    created_at: datetime
    updated_at: datetime


class PrivacyExportOut(_StrictModel):
    """Owner-only GDPR data-subject export bundle."""

    exported_at: datetime
    customer: PrivacyExportCustomerOut
    conversations: list[PrivacyExportConversationOut]


# get_consent_repository is imported from app.consent.repository and re-exported here.


def _to_conv_out(rec: ConversationRecord) -> ConversationOut:
    return ConversationOut(
        id=rec.id,
        org_id=rec.org_id,
        customer_id=rec.customer_id,
        branch_id=rec.branch_id,
        owner_user_id=rec.owner_user_id,
        channel=rec.channel,
        title=rec.title,
        language=rec.language,
        duration_seconds=rec.duration_seconds,
        status=rec.status,
        handoff_required=rec.handoff_required,
        handoff_reason=rec.handoff_reason,
        started_at=rec.started_at,
        expires_at=rec.expires_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _to_consent_out(
    rec: ConsentRecordItem, *, derived_data_deleted: bool = False
) -> ConsentOut:
    return ConsentOut(
        id=rec.id,
        org_id=rec.org_id,
        conversation_id=rec.conversation_id,
        customer_id=rec.customer_id,
        consent_type=rec.consent_type,
        granted=rec.granted,
        notice_version=rec.notice_version,
        notice_text=rec.notice_text,
        lawful_basis=rec.lawful_basis,
        captured_by=rec.captured_by,
        captured_at=rec.captured_at,
        withdrawn_at=rec.withdrawn_at,
        derived_data_deleted=derived_data_deleted,
    )


@consent_router.post(
    "/conversations",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    payload: ConversationCreateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    repo: ConsentRepository = Depends(get_consent_repository),
    setup_repo: SetupRepository = Depends(get_setup_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> ConversationOut:
    """Create a new tenant-scoped conversation ready for consent capture."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if payload.branch_id is not None and auth.active_org_id is not None:
        branches = await setup_repo.list_branches(auth.active_org_id)
        if not any(b.id == payload.branch_id for b in branches):
            raise ProblemError(
                status=422,
                title="Invalid branch",
                detail="Referenced branch does not exist in active organization.",
                problem_type="validation",
            )
    svc = ConsentService(settings=settings, storage=storage)
    conv = await svc.create_conversation(
        repo=repo,
        auth=auth,
        customer_id=payload.customer_id,
        branch_id=payload.branch_id,
        channel=payload.channel,
        title=payload.title,
        language=payload.language,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return _to_conv_out(conv)


@consent_router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    repo: ConsentRepository = Depends(get_consent_repository),
) -> list[ConversationOut]:
    """List conversations scoped to active org (and own resources for sales/support)."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    owner_filter = None if can(auth, "conv:read_all") else auth.user.id
    rows = await repo.list_conversations(
        org_id=auth.active_org_id,
        owner_user_id=owner_filter,
        status_filter=status_filter,
        search=q,
        limit=limit,
        offset=offset,
    )
    return [_to_conv_out(r) for r in rows]


@consent_router.post(
    "/conversations/{conversation_id}/handoff",
    response_model=ConversationOut,
)
async def flag_conversation_handoff(
    conversation_id: uuid.UUID,
    payload: HandoffIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> ConversationOut:
    """Flag an authorized conversation for human handoff."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    svc = ConsentService(settings=settings, storage=storage)
    updated = await svc.flag_handoff(
        repo=repo,
        auth=auth,
        conversation_id=conversation_id,
        reason=payload.reason,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return _to_conv_out(updated)


@consent_router.post(
    "/conversations/{conversation_id}/consent",
    response_model=ConsentOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_conversation_consent(
    conversation_id: uuid.UUID,
    payload: ConsentDecisionIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> ConsentOut:
    """Append consent grant or withdrawal record (with optional immediate derived deletion)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    svc = ConsentService(settings=settings, storage=storage)
    rec, deleted = await svc.record_consent_decision(
        repo=repo,
        auth=auth,
        conversation_id=conversation_id,
        consent_type=payload.consent_type,
        granted=payload.granted,
        lawful_basis=payload.lawful_basis,
        notice_version=payload.notice_version,
        delete_derived_data=payload.delete_derived_data,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return _to_consent_out(rec, derived_data_deleted=deleted)


@consent_router.get("/conversations/{conversation_id}/consent", response_model=ConsentStateOut)
async def get_conversation_consent(
    conversation_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> ConsentStateOut:
    """Return effective consent state plus chronological append-only history."""
    svc = ConsentService(settings=settings, storage=storage)
    conv = await svc.get_authorized_conversation(
        repo=repo,
        auth=auth,
        conversation_id=conversation_id,
        required_permission="conv:read",
    )
    history = await repo.list_consent_history(conv.org_id, conv.id)
    effective: dict[str, bool] = {}
    for item in history:
        effective[item.consent_type] = item.granted
    return ConsentStateOut(
        conversation_id=conv.id,
        effective=effective,
        history=[_to_consent_out(h) for h in history],
    )


@consent_router.post(
    "/conversations/{conversation_id}/live-gate",
    response_model=LiveGateOut,
)
async def check_live_capture_consent_gate(
    conversation_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> LiveGateOut:
    """Block live recording/capture start with HTTP 409 unless valid consent exists (AC-15)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    svc = ConsentService(settings=settings, storage=storage)
    conv = await svc.get_authorized_conversation(
        repo=repo,
        auth=auth,
        conversation_id=conversation_id,
        required_permission="conv:write",
    )
    effective = await svc.require_consent(
        repo=repo,
        org_id=conv.org_id,
        conversation_id=conv.id,
        required_types=("recording", "transcription"),
    )
    return LiveGateOut(conversation_id=conv.id, allowed=True, effective=effective)


@consent_router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:delete")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Delete conversation, derived transcripts/analysis, & audio blobs with metadata audit."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    svc = ConsentService(settings=settings, storage=storage)
    await svc.delete_conversation(
        repo=repo,
        auth=auth,
        conversation_id=conversation_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@consent_router.post("/privacy/delete", response_model=PrivacyDeleteOut)
async def privacy_delete_customer(
    payload: PrivacyDeleteIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("privacy:manage")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> PrivacyDeleteOut:
    """Owner-only customer cascade deletion removing all conversations & audio (B-18)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    svc = ConsentService(settings=settings, storage=storage)
    conv_cnt, blob_cnt = await svc.delete_customer_cascade(
        repo=repo,
        auth=auth,
        customer_id=payload.customer_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return PrivacyDeleteOut(
        customer_id=payload.customer_id,
        conversations_deleted=conv_cnt,
        audio_blobs_removed=blob_cnt,
    )


@consent_router.get("/privacy/export", response_model=PrivacyExportOut)
async def privacy_export_customer(
    request: Request,
    customer_id: uuid.UUID = Query(...),
    auth: AuthenticatedSession = Depends(require_permission("privacy:manage")),
    repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> PrivacyExportOut:
    """Owner-only audited customer data export including consent history and segments."""
    svc = ConsentService(settings=settings, storage=storage)
    customer, conv_items = await svc.export_customer_data(
        repo=repo,
        auth=auth,
        customer_id=customer_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    exported_conversations: list[PrivacyExportConversationOut] = []
    for conv, history in conv_items:
        segments = await speech_repo.list_segments(conv.org_id, conv.id)
        exported_conversations.append(
            PrivacyExportConversationOut(
                conversation=_to_conv_out(conv),
                consent_history=[_to_consent_out(h) for h in history],
                segments=[
                    PrivacyExportSegmentOut(
                        id=s.id,
                        segment_index=s.segment_index,
                        speaker_label=s.speaker_label,
                        speaker_role=s.speaker_role,
                        start_ms=s.start_ms,
                        end_ms=s.end_ms,
                        text=s.text,
                    )
                    for s in segments
                ],
            )
        )
    return PrivacyExportOut(
        exported_at=datetime.now(UTC),
        customer=PrivacyExportCustomerOut(
            id=customer.id,
            org_id=customer.org_id,
            full_name=customer.full_name,
            email=customer.email,
            phone=customer.phone,
            source=customer.source,
            created_at=customer.created_at,
            updated_at=customer.updated_at,
        ),
        conversations=exported_conversations,
    )


@consent_router.post(
    "/org/retention/purge",
    response_model=RetentionPurgeOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden (requires privacy:manage) or CSRF failed"},
    },
)
async def purge_org_retention(
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("privacy:manage")),
    repo: ConsentRepository = Depends(get_consent_repository),
    storage: FileStorageBackend = Depends(get_file_storage_backend),
    settings: Settings = Depends(get_app_settings),
) -> RetentionPurgeOut:
    """Owner-only immediate trigger for retention cleanup within active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Active organization is required.",
            problem_type="auth/org-required",
        )
    summary = await ConsentService(settings=settings, storage=storage).run_retention_purge_for_org(
        repo=repo,
        org_id=auth.active_org_id,
        actor_user_id=auth.user.id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    await repo.commit()
    return RetentionPurgeOut(
        conversations_deleted=summary.deleted_conversations,
        audio_blobs_removed=summary.deleted_audio_files,
    )
