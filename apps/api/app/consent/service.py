"""Consent gates, append-only consent capture/withdrawal, & retention deletion services."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import (
    ConsentRecordItem,
    ConsentRepository,
    ConsentType,
    ConversationRecord,
    CustomerRecord,
    LawfulBasis,
    SqlConsentRepository,
    list_active_organization_ids,
)
from app.core.audit import AuditService, RepositoryAuditAdapter, SqlAuditRepository
from app.core.db import session_scope
from app.core.permissions import can
from app.core.tenancy import tenant_session_scope
from app.errors import ProblemError
from app.knowledge.storage import FileStorageBackend, FileStorageError

logger = logging.getLogger(__name__)


class MissingConsentError(ProblemError):
    """Raised whenever audio upload or live capture lacks active granted consent (AC-15)."""

    def __init__(self, missing_types: Sequence[str]) -> None:
        joined = ", ".join(missing_types)
        super().__init__(
            status=409,
            title="Consent required",
            detail=f"Missing active granted consent for: {joined}.",
            problem_type="consent/missing",
        )


@dataclass(frozen=True, slots=True)
class RetentionPurgeSummary:
    """Metadata-only summary of deleted expired records (never includes transcript/audio)."""

    org_id: uuid.UUID
    deleted_conversations: int
    deleted_audio_files: int


class ConsentService:
    """Business rules for consent capture, gate checks, withdrawal, and cascade deletions."""

    def __init__(self, *, settings: Settings, storage: FileStorageBackend) -> None:
        self._settings = settings
        self._audit = AuditService(settings=settings)
        self._storage = storage

    def _audit_adapter(
        self, repo: ConsentRepository
    ) -> RepositoryAuditAdapter | SqlAuditRepository:
        if isinstance(repo, SqlConsentRepository):
            return SqlAuditRepository(repo._session)
        return RepositoryAuditAdapter(cast(Any, repo))

    def _delete_blobs_best_effort(self, org_id: uuid.UUID, keys: Iterable[str]) -> None:
        for key in keys:
            with contextlib.suppress(FileStorageError):
                self._storage.delete_object(org_id=org_id, storage_key=key)

    async def create_conversation(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        customer_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        channel: str,
        title: str,
        language: str,
        request_id: str,
        client_ip: str,
    ) -> ConversationRecord:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        now = datetime.now(UTC)
        if customer_id is not None:
            cust = await repo.get_customer(org_id, customer_id)
            if cust is None:
                raise ProblemError(
                    status=404,
                    title="Customer not found",
                    detail="Customer not found in active organization.",
                    problem_type="not-found",
                )
        bounds = await repo.get_retention_bounds(org_id)
        expires_at = now + timedelta(days=bounds.transcript_days)
        conv = await repo.create_conversation(
            org_id=org_id,
            customer_id=customer_id,
            branch_id=branch_id,
            owner_user_id=auth.user.id,
            channel=channel,
            title=title.strip()[:200],
            language=language.strip()[:16] or "en",
            expires_at=expires_at,
            now=now,
        )
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=org_id,
            actor_user_id=auth.user.id,
            action="conversation.created",
            target_type="conversation",
            target_id=str(conv.id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"channel": channel},
        )
        await repo.commit()
        return conv

    async def get_authorized_conversation(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        conversation_id: uuid.UUID,
        required_permission: str,
    ) -> ConversationRecord:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        conv = await repo.get_conversation(auth.active_org_id, conversation_id)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Conversation not found in active organization.",
                problem_type="not-found",
            )
        has_all = can(auth, "conv:read_all")
        if not has_all and not can(auth, required_permission, conv):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail=f"Missing resource permission: {required_permission}.",
                problem_type="forbidden",
            )
        return conv

    async def record_consent_decision(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        conversation_id: uuid.UUID,
        consent_type: ConsentType,
        granted: bool,
        lawful_basis: LawfulBasis,
        notice_version: str,
        delete_derived_data: bool,
        request_id: str,
        client_ip: str,
    ) -> tuple[ConsentRecordItem, bool]:
        conv = await self.get_authorized_conversation(
            repo=repo,
            auth=auth,
            conversation_id=conversation_id,
            required_permission="conv:write",
        )
        if auth.active_org_id is None:
            raise AssertionError("active_org_id verified")
        if not granted and delete_derived_data and not can(auth, "conv:delete"):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Deleting derived conversation data requires conv:delete permission.",
                problem_type="forbidden",
            )
        org_id = auth.active_org_id
        now = datetime.now(UTC)
        bounds = await repo.get_retention_bounds(org_id)
        resolved_basis: LawfulBasis = lawful_basis if granted else "withdrawal"
        rec = await repo.append_consent_record(
            org_id=org_id,
            conversation_id=conv.id,
            customer_id=conv.customer_id,
            consent_type=consent_type,
            granted=granted,
            notice_version=notice_version.strip()[:32] or "v1",
            notice_text=bounds.consent_notice,
            lawful_basis=resolved_basis,
            captured_by=auth.user.id,
            now=now,
            withdrawn_at=None if granted else now,
        )
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=org_id,
            actor_user_id=auth.user.id,
            action="consent.granted" if granted else "consent.withdrawn",
            target_type="conversation",
            target_id=str(conv.id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={
                "consent_type": consent_type,
                "granted": granted,
                "notice_version": rec.notice_version,
            },
        )

        derived_deleted = False
        blob_keys_to_remove: list[str] = []
        if not granted and delete_derived_data:
            deleted, blob_keys = await repo.delete_conversation_cascade(org_id, conv.id)
            if deleted:
                blob_keys_to_remove = blob_keys
                derived_deleted = True
                await self._audit.record_security_event(
                    self._audit_adapter(repo),
                    org_id=org_id,
                    actor_user_id=auth.user.id,
                    action="conversation.derived_data_deleted",
                    target_type="conversation",
                    target_id=str(conv.id),
                    result="success",
                    request_id=request_id,
                    client_ip=client_ip,
                    diff_summary={
                        "reason": "consent_withdrawal",
                        "blobs_removed": len(blob_keys),
                    },
                )
        # Commit DB writes & audit events BEFORE irreversible disk blob removal
        await repo.commit()
        if blob_keys_to_remove:
            self._delete_blobs_best_effort(org_id, blob_keys_to_remove)
        return rec, derived_deleted

    async def effective_consent_map(
        self,
        *,
        repo: ConsentRepository,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> dict[str, bool]:
        """Compute effective state per consent_type from append-only history (latest wins)."""
        history = await repo.list_consent_history(org_id, conversation_id)
        effective: dict[str, bool] = {}
        for item in history:
            effective[item.consent_type] = item.granted
        return effective

    async def require_consent(
        self,
        *,
        repo: ConsentRepository,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        required_types: tuple[ConsentType, ...] = ("recording", "transcription"),
    ) -> dict[str, bool]:
        """Enforce AC-15 gate: fail with 409 unless all required consent types are granted."""
        effective = await self.effective_consent_map(
            repo=repo, org_id=org_id, conversation_id=conversation_id
        )
        missing = [ctype for ctype in required_types if not effective.get(ctype, False)]
        if missing:
            raise MissingConsentError(missing)
        return effective

    async def flag_handoff(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        conversation_id: uuid.UUID,
        reason: str,
        request_id: str,
        client_ip: str,
    ) -> ConversationRecord:
        conv = await self.get_authorized_conversation(
            repo=repo,
            auth=auth,
            conversation_id=conversation_id,
            required_permission="conv:write",
        )
        now = datetime.now(UTC)
        updated = await repo.flag_handoff(
            org_id=conv.org_id,
            conversation_id=conv.id,
            reason=reason,
            now=now,
        )
        if updated is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Conversation not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=conv.org_id,
            actor_user_id=auth.user.id,
            action="conversation.handoff_flagged",
            target_type="conversation",
            target_id=str(conv.id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"reason_length": len(reason.strip())},
        )
        await repo.commit()
        return updated

    async def delete_conversation(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        conversation_id: uuid.UUID,
        request_id: str,
        client_ip: str,
    ) -> None:
        conv = await self.get_authorized_conversation(
            repo=repo,
            auth=auth,
            conversation_id=conversation_id,
            required_permission="conv:delete",
        )
        deleted, blob_keys = await repo.delete_conversation_cascade(conv.org_id, conv.id)
        if not deleted:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Conversation not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=conv.org_id,
            actor_user_id=auth.user.id,
            action="conversation.deleted",
            target_type="conversation",
            target_id=str(conv.id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"blobs_removed": len(blob_keys)},
        )
        await repo.commit()
        self._delete_blobs_best_effort(conv.org_id, blob_keys)

    async def delete_customer_cascade(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        customer_id: uuid.UUID,
        request_id: str,
        client_ip: str,
    ) -> tuple[int, int]:
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        deleted, conv_count, blob_keys = await repo.delete_customer_cascade(org_id, customer_id)
        if not deleted:
            raise ProblemError(
                status=404,
                title="Customer not found",
                detail="Customer not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=org_id,
            actor_user_id=auth.user.id,
            action="customer.deleted",
            target_type="customer",
            target_id=str(customer_id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={
                "conversations_deleted": conv_count,
                "blobs_removed": len(blob_keys),
            },
        )
        await repo.commit()
        self._delete_blobs_best_effort(org_id, blob_keys)
        return conv_count, len(blob_keys)

    async def export_customer_data(
        self,
        *,
        repo: ConsentRepository,
        auth: AuthenticatedSession,
        customer_id: uuid.UUID,
        request_id: str,
        client_ip: str,
    ) -> tuple[CustomerRecord, list[tuple[ConversationRecord, list[ConsentRecordItem]]]]:
        """Fetch customer + linked conversations + consent history and audit privacy export."""
        if auth.active_org_id is None:
            raise ProblemError(
                status=403,
                title="Active organization required",
                detail="Active organization is required.",
                problem_type="auth/org-required",
            )
        org_id = auth.active_org_id
        customer = await repo.get_customer(org_id, customer_id)
        if customer is None:
            raise ProblemError(
                status=404,
                title="Customer not found",
                detail="Customer not found in active organization.",
                problem_type="not-found",
            )
        convs = [
            c
            for c in await repo.list_conversations(org_id=org_id, owner_user_id=None, limit=200)
            if c.customer_id == customer_id
        ]
        items: list[tuple[ConversationRecord, list[ConsentRecordItem]]] = []
        for conv in convs:
            history = await repo.list_consent_history(org_id, conv.id)
            items.append((conv, history))
        await self._audit.record_security_event(
            self._audit_adapter(repo),
            org_id=org_id,
            actor_user_id=auth.user.id,
            action="customer.exported",
            target_type="customer",
            target_id=str(customer_id),
            result="success",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"conversations_exported": len(items)},
        )
        await repo.commit()
        return customer, items

    async def run_retention_purge_for_org(
        self,
        *,
        repo: ConsentRepository,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        request_id: str,
        client_ip: str,
        now: datetime | None = None,
        delete_blobs_now: bool = True,
    ) -> RetentionPurgeSummary:
        """Execute B-17 retention cleanup for one tenant and log metadata-only audit event."""
        summary, blob_keys = await self._purge_org_db_only(
            repo=repo,
            org_id=org_id,
            actor_user_id=actor_user_id,
            request_id=request_id,
            client_ip=client_ip,
            now=now,
        )
        if delete_blobs_now and blob_keys:
            self._delete_blobs_best_effort(org_id, blob_keys)
        return summary

    async def _purge_org_db_only(
        self,
        *,
        repo: ConsentRepository,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        request_id: str,
        client_ip: str,
        now: datetime | None = None,
    ) -> tuple[RetentionPurgeSummary, list[str]]:
        ts = now or datetime.now(UTC)
        conv_cnt, audio_cnt, blob_keys = await repo.purge_expired_data(org_id=org_id, now=ts)
        if conv_cnt > 0 or audio_cnt > 0:
            await self._audit.record_security_event(
                self._audit_adapter(repo),
                org_id=org_id,
                actor_user_id=actor_user_id,
                action="retention.purged",
                target_type="organization",
                target_id=str(org_id),
                result="success",
                request_id=request_id,
                client_ip=client_ip,
                diff_summary={
                    "conversations_deleted": conv_cnt,
                    "audio_files_deleted": audio_cnt,
                },
            )
        return (
            RetentionPurgeSummary(
                org_id=org_id,
                deleted_conversations=conv_cnt,
                deleted_audio_files=audio_cnt,
            ),
            blob_keys,
        )


async def run_daily_retention_job(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    storage: FileStorageBackend,
    now: datetime | None = None,
) -> list[RetentionPurgeSummary]:
    """Run scheduled daily retention purge across every active organization with RLS isolation."""
    async with session_scope(session_factory) as s:
        org_ids = await list_active_organization_ids(s)
    svc = ConsentService(settings=settings, storage=storage)
    summaries: list[RetentionPurgeSummary] = []
    for org_id in org_ids:
        try:
            async with tenant_session_scope(session_factory, org_id) as tenant_sess:
                repo = SqlConsentRepository(tenant_sess)
                summary, blob_keys = await svc._purge_org_db_only(
                    repo=repo,
                    org_id=org_id,
                    actor_user_id=None,
                    request_id=f"retention-{org_id}",
                    client_ip="system-worker",
                    now=now,
                )
                # Commit DB deletion & audit event BEFORE removing disk blobs
                await tenant_sess.commit()
            if blob_keys:
                svc._delete_blobs_best_effort(org_id, blob_keys)
            summaries.append(summary)
        except Exception:
            logger.exception("Retention purge failed for org_id=%s; isolating failure.", org_id)
    return summaries


class DailyRetentionScheduler:
    """Periodic asyncio runner triggering run_daily_retention_job cleanly."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        storage: FileStorageBackend,
        interval_seconds: float = 86400.0,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._storage = storage
        self._interval_seconds = max(1.0, interval_seconds)
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await run_daily_retention_job(
                    session_factory=self._session_factory,
                    settings=self._settings,
                    storage=self._storage,
                )
            except Exception:
                logger.exception("Daily retention purge iteration failed cleanly.")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._interval_seconds)

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="convora-daily-retention")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except TimeoutError:
                self._task.cancel()
            finally:
                self._task = None
