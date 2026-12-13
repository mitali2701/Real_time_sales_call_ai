"""Tenant-scoped SQL and in-memory repositories for automation workflows & approvals (CNV-042)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.models import ApprovalRequest, Notification, Workflow, WorkflowExecution
from app.core.tenancy import TenantScopedRepository
from app.deps import get_db_session


@dataclass(frozen=True, slots=True)
class WorkflowRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    trigger_event: str
    condition_json: dict[str, Any]
    actions_json: list[dict[str, Any]]
    is_enabled: bool
    retry_max: int
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class WorkflowExecutionRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    workflow_id: uuid.UUID
    trigger_event: str
    idempotency_key: str
    status: str
    attempts: int
    max_attempts: int
    last_error: str
    context_json: dict[str, Any]
    result_json: dict[str, Any]
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    execution_id: uuid.UUID | None
    action_type: str
    target_type: str
    target_id: uuid.UUID | None
    requested_by: str
    requested_by_user_id: uuid.UUID | None
    payload_json: dict[str, Any]
    status: str
    decided_by: uuid.UUID | None
    decision_reason: str
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NotificationRecord:
    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID | None
    title: str
    body: str
    kind: str
    resource_type: str
    resource_id: uuid.UUID | None
    is_read: bool
    created_at: datetime


def _to_wf(row: Workflow) -> WorkflowRecord:
    return WorkflowRecord(
        id=row.id,
        org_id=row.org_id,
        name=row.name,
        trigger_event=row.trigger_event,
        condition_json=dict(row.condition_json or {}),
        actions_json=[dict(a) for a in (row.actions_json or [])],
        is_enabled=row.is_enabled,
        retry_max=row.retry_max,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_exec(row: WorkflowExecution) -> WorkflowExecutionRecord:
    return WorkflowExecutionRecord(
        id=row.id,
        org_id=row.org_id,
        workflow_id=row.workflow_id,
        trigger_event=row.trigger_event,
        idempotency_key=row.idempotency_key,
        status=row.status,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        last_error=row.last_error,
        context_json=dict(row.context_json or {}),
        result_json=dict(row.result_json or {}),
        finished_at=row.finished_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_approval(row: ApprovalRequest) -> ApprovalRecord:
    return ApprovalRecord(
        id=row.id,
        org_id=row.org_id,
        execution_id=row.execution_id,
        action_type=row.action_type,
        target_type=row.target_type,
        target_id=row.target_id,
        requested_by=row.requested_by,
        requested_by_user_id=row.requested_by_user_id,
        payload_json=dict(row.payload_json or {}),
        status=row.status,
        decided_by=row.decided_by,
        decision_reason=row.decision_reason,
        decided_at=row.decided_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_notif(row: Notification) -> NotificationRecord:
    return NotificationRecord(
        id=row.id,
        org_id=row.org_id,
        user_id=row.user_id,
        title=row.title,
        body=row.body,
        kind=row.kind,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        is_read=row.is_read,
        created_at=row.created_at,
    )


class WorkflowRepository(Protocol):
    """Contract for tenant-scoped workflows, idempotent executions, approvals & notifications."""

    async def list_workflows(
        self,
        *,
        org_id: uuid.UUID,
        trigger_event: str | None = None,
        enabled_only: bool = False,
    ) -> list[WorkflowRecord]: ...

    async def get_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID
    ) -> WorkflowRecord | None: ...

    async def create_workflow(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        trigger_event: str,
        condition_json: dict[str, Any],
        actions_json: list[dict[str, Any]],
        is_enabled: bool,
        retry_max: int,
        created_by: uuid.UUID | None,
        now: datetime,
    ) -> WorkflowRecord: ...

    async def update_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, fields: dict[str, Any], now: datetime
    ) -> WorkflowRecord | None: ...

    async def claim_or_get_execution(
        self,
        *,
        org_id: uuid.UUID,
        workflow_id: uuid.UUID,
        trigger_event: str,
        idempotency_key: str,
        max_attempts: int,
        context_json: dict[str, Any],
        now: datetime,
    ) -> tuple[WorkflowExecutionRecord, bool]: ...

    async def finish_execution(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID,
        status: str,
        attempts: int,
        last_error: str,
        result_json: dict[str, Any],
        now: datetime,
    ) -> WorkflowExecutionRecord | None: ...

    async def list_executions(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, limit: int = 50, offset: int = 0
    ) -> list[WorkflowExecutionRecord]: ...

    async def create_approval(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID | None,
        action_type: str,
        target_type: str,
        target_id: uuid.UUID | None,
        requested_by: str,
        requested_by_user_id: uuid.UUID | None,
        payload_json: dict[str, Any],
        now: datetime,
    ) -> ApprovalRecord: ...

    async def get_approval(
        self, *, org_id: uuid.UUID, approval_id: uuid.UUID
    ) -> ApprovalRecord | None: ...

    async def list_approvals(
        self, *, org_id: uuid.UUID, status_filter: str | None = None, limit: int = 50
    ) -> list[ApprovalRecord]: ...

    async def decide_approval(
        self,
        *,
        org_id: uuid.UUID,
        approval_id: uuid.UUID,
        status: str,
        decided_by: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ApprovalRecord | None: ...

    async def create_notification(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        title: str,
        body: str,
        kind: str,
        resource_type: str,
        resource_id: uuid.UUID | None,
        now: datetime,
    ) -> NotificationRecord: ...

    async def list_notifications(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID, limit: int = 50
    ) -> list[NotificationRecord]: ...

    async def mark_notification_read(
        self, *, org_id: uuid.UUID, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationRecord | None: ...

    async def commit(self) -> None: ...

    def attempt_savepoint(self) -> Any: ...


class SqlWorkflowRepository:
    """PostgreSQL RLS-enforced repository for workflows, executions, approvals & notifications."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        await self._session.commit()

    @asynccontextmanager
    async def attempt_savepoint(self) -> AsyncIterator[None]:
        async with self._session.begin_nested():
            yield

    async def list_workflows(
        self,
        *,
        org_id: uuid.UUID,
        trigger_event: str | None = None,
        enabled_only: bool = False,
    ) -> list[WorkflowRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = select(Workflow).where(Workflow.org_id == org_id)
        if trigger_event is not None:
            stmt = stmt.where(Workflow.trigger_event == trigger_event)
        if enabled_only:
            stmt = stmt.where(Workflow.is_enabled.is_(True))
        stmt = stmt.order_by(Workflow.created_at.desc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_wf(r) for r in rows]

    async def get_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID
    ) -> WorkflowRecord | None:
        scoped = TenantScopedRepository[Workflow](self._session, org_id)
        row = await scoped.get_scoped_by_id(Workflow, workflow_id)
        return _to_wf(row) if row is not None else None

    async def create_workflow(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        trigger_event: str,
        condition_json: dict[str, Any],
        actions_json: list[dict[str, Any]],
        is_enabled: bool,
        retry_max: int,
        created_by: uuid.UUID | None,
        now: datetime,
    ) -> WorkflowRecord:
        scoped = TenantScopedRepository[Workflow](self._session, org_id)
        row = Workflow(
            org_id=org_id,
            name=name,
            trigger_event=trigger_event,
            condition_json=condition_json,
            actions_json=actions_json,
            is_enabled=is_enabled,
            retry_max=retry_max,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_wf(row)

    async def update_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, fields: dict[str, Any], now: datetime
    ) -> WorkflowRecord | None:
        scoped = TenantScopedRepository[Workflow](self._session, org_id)
        row = await scoped.get_scoped_by_id(Workflow, workflow_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = now
        await self._session.flush()
        return _to_wf(row)

    async def claim_or_get_execution(
        self,
        *,
        org_id: uuid.UUID,
        workflow_id: uuid.UUID,
        trigger_event: str,
        idempotency_key: str,
        max_attempts: int,
        context_json: dict[str, Any],
        now: datetime,
    ) -> tuple[WorkflowExecutionRecord, bool]:
        await set_tenant_context(self._session, org_id)
        existing = (
            await self._session.execute(
                select(WorkflowExecution).where(
                    WorkflowExecution.org_id == org_id,
                    WorkflowExecution.workflow_id == workflow_id,
                    WorkflowExecution.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _to_exec(existing), False

        row = WorkflowExecution(
            org_id=org_id,
            workflow_id=workflow_id,
            trigger_event=trigger_event,
            idempotency_key=idempotency_key,
            status="pending",
            attempts=0,
            max_attempts=max_attempts,
            last_error="",
            context_json=context_json,
            result_json={},
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
            return _to_exec(row), True
        except IntegrityError:
            winner = (
                await self._session.execute(
                    select(WorkflowExecution).where(
                        WorkflowExecution.org_id == org_id,
                        WorkflowExecution.workflow_id == workflow_id,
                        WorkflowExecution.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one()
            return _to_exec(winner), False

    async def finish_execution(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID,
        status: str,
        attempts: int,
        last_error: str,
        result_json: dict[str, Any],
        now: datetime,
    ) -> WorkflowExecutionRecord | None:
        scoped = TenantScopedRepository[WorkflowExecution](self._session, org_id)
        row = await scoped.get_scoped_by_id(WorkflowExecution, execution_id)
        if row is None:
            return None
        row.status = status
        row.attempts = attempts
        row.last_error = last_error[:1000]
        row.result_json = result_json
        row.updated_at = now
        if status in {"succeeded", "failed", "awaiting_approval"}:
            row.finished_at = now
        await self._session.flush()
        return _to_exec(row)

    async def list_executions(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, limit: int = 50, offset: int = 0
    ) -> list[WorkflowExecutionRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = (
            select(WorkflowExecution)
            .where(
                WorkflowExecution.org_id == org_id,
                WorkflowExecution.workflow_id == workflow_id,
            )
            .order_by(WorkflowExecution.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_exec(r) for r in rows]

    async def create_approval(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID | None,
        action_type: str,
        target_type: str,
        target_id: uuid.UUID | None,
        requested_by: str,
        requested_by_user_id: uuid.UUID | None,
        payload_json: dict[str, Any],
        now: datetime,
    ) -> ApprovalRecord:
        scoped = TenantScopedRepository[ApprovalRequest](self._session, org_id)
        row = ApprovalRequest(
            org_id=org_id,
            execution_id=execution_id,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            requested_by=requested_by,
            requested_by_user_id=requested_by_user_id,
            payload_json=payload_json,
            status="pending",
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_approval(row)

    async def get_approval(
        self, *, org_id: uuid.UUID, approval_id: uuid.UUID
    ) -> ApprovalRecord | None:
        scoped = TenantScopedRepository[ApprovalRequest](self._session, org_id)
        row = await scoped.get_scoped_by_id(ApprovalRequest, approval_id)
        return _to_approval(row) if row is not None else None

    async def list_approvals(
        self, *, org_id: uuid.UUID, status_filter: str | None = None, limit: int = 50
    ) -> list[ApprovalRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = select(ApprovalRequest).where(ApprovalRequest.org_id == org_id)
        if status_filter is not None:
            stmt = stmt.where(ApprovalRequest.status == status_filter)
        stmt = stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_approval(r) for r in rows]

    async def decide_approval(
        self,
        *,
        org_id: uuid.UUID,
        approval_id: uuid.UUID,
        status: str,
        decided_by: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ApprovalRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.org_id == org_id,
                    ApprovalRequest.id == approval_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status != "pending":
            return None
        row.status = status
        row.decided_by = decided_by
        row.decision_reason = reason[:500]
        row.decided_at = now
        row.updated_at = now
        await self._session.flush()
        return _to_approval(row)

    async def create_notification(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        title: str,
        body: str,
        kind: str,
        resource_type: str,
        resource_id: uuid.UUID | None,
        now: datetime,
    ) -> NotificationRecord:
        scoped = TenantScopedRepository[Notification](self._session, org_id)
        row = Notification(
            org_id=org_id,
            user_id=user_id,
            title=title[:200],
            body=body,
            kind=kind[:48],
            resource_type=resource_type[:64],
            resource_id=resource_id,
            is_read=False,
            created_at=now,
        )
        await scoped.add_scoped(row)
        return _to_notif(row)

    async def list_notifications(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID, limit: int = 50
    ) -> list[NotificationRecord]:
        await set_tenant_context(self._session, org_id)
        stmt = (
            select(Notification)
            .where(
                Notification.org_id == org_id,
                (Notification.user_id == user_id) | (Notification.user_id.is_(None)),
            )
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_notif(r) for r in rows]

    async def mark_notification_read(
        self, *, org_id: uuid.UUID, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(
                select(Notification).where(
                    Notification.org_id == org_id,
                    Notification.id == notification_id,
                    (Notification.user_id == user_id) | (Notification.user_id.is_(None)),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.is_read = True
        await self._session.flush()
        return _to_notif(row)


class InMemoryWorkflowRepository:
    """Thread-safe in-memory double mirroring SqlWorkflowRepository semantics."""

    def __init__(self) -> None:
        self.workflows: dict[uuid.UUID, WorkflowRecord] = {}
        self.executions: dict[uuid.UUID, WorkflowExecutionRecord] = {}
        self.exec_keys: dict[tuple[uuid.UUID, uuid.UUID, str], uuid.UUID] = {}
        self.approvals: dict[uuid.UUID, ApprovalRecord] = {}
        self.notifications: dict[uuid.UUID, NotificationRecord] = {}

    async def commit(self) -> None:
        return None

    @asynccontextmanager
    async def attempt_savepoint(self) -> AsyncIterator[None]:
        yield

    async def list_workflows(
        self,
        *,
        org_id: uuid.UUID,
        trigger_event: str | None = None,
        enabled_only: bool = False,
    ) -> list[WorkflowRecord]:
        items = [
            w
            for w in self.workflows.values()
            if w.org_id == org_id
            and (trigger_event is None or w.trigger_event == trigger_event)
            and (not enabled_only or w.is_enabled)
        ]
        items.sort(key=lambda w: w.created_at, reverse=True)
        return items

    async def get_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID
    ) -> WorkflowRecord | None:
        rec = self.workflows.get(workflow_id)
        return rec if rec is not None and rec.org_id == org_id else None

    async def create_workflow(
        self,
        *,
        org_id: uuid.UUID,
        name: str,
        trigger_event: str,
        condition_json: dict[str, Any],
        actions_json: list[dict[str, Any]],
        is_enabled: bool,
        retry_max: int,
        created_by: uuid.UUID | None,
        now: datetime,
    ) -> WorkflowRecord:
        rec = WorkflowRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            name=name,
            trigger_event=trigger_event,
            condition_json=dict(condition_json),
            actions_json=[dict(a) for a in actions_json],
            is_enabled=is_enabled,
            retry_max=retry_max,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self.workflows[rec.id] = rec
        return rec

    async def update_workflow(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, fields: dict[str, Any], now: datetime
    ) -> WorkflowRecord | None:
        rec = await self.get_workflow(org_id=org_id, workflow_id=workflow_id)
        if rec is None:
            return None
        updated = replace(rec, **fields, updated_at=now)
        self.workflows[workflow_id] = updated
        return updated

    async def claim_or_get_execution(
        self,
        *,
        org_id: uuid.UUID,
        workflow_id: uuid.UUID,
        trigger_event: str,
        idempotency_key: str,
        max_attempts: int,
        context_json: dict[str, Any],
        now: datetime,
    ) -> tuple[WorkflowExecutionRecord, bool]:
        key = (org_id, workflow_id, idempotency_key)
        existing_id = self.exec_keys.get(key)
        if existing_id is not None:
            return self.executions[existing_id], False
        rec = WorkflowExecutionRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            workflow_id=workflow_id,
            trigger_event=trigger_event,
            idempotency_key=idempotency_key,
            status="pending",
            attempts=0,
            max_attempts=max_attempts,
            last_error="",
            context_json=dict(context_json),
            result_json={},
            finished_at=None,
            created_at=now,
            updated_at=now,
        )
        self.executions[rec.id] = rec
        self.exec_keys[key] = rec.id
        return rec, True

    async def finish_execution(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID,
        status: str,
        attempts: int,
        last_error: str,
        result_json: dict[str, Any],
        now: datetime,
    ) -> WorkflowExecutionRecord | None:
        rec = self.executions.get(execution_id)
        if rec is None or rec.org_id != org_id:
            return None
        updated = replace(
            rec,
            status=status,
            attempts=attempts,
            last_error=last_error[:1000],
            result_json=dict(result_json),
            finished_at=now if status in {"succeeded", "failed", "awaiting_approval"} else None,
            updated_at=now,
        )
        self.executions[execution_id] = updated
        return updated

    async def list_executions(
        self, *, org_id: uuid.UUID, workflow_id: uuid.UUID, limit: int = 50, offset: int = 0
    ) -> list[WorkflowExecutionRecord]:
        items = [
            e
            for e in self.executions.values()
            if e.org_id == org_id and e.workflow_id == workflow_id
        ]
        items.sort(key=lambda e: e.created_at, reverse=True)
        return items[offset : offset + limit]

    async def create_approval(
        self,
        *,
        org_id: uuid.UUID,
        execution_id: uuid.UUID | None,
        action_type: str,
        target_type: str,
        target_id: uuid.UUID | None,
        requested_by: str,
        requested_by_user_id: uuid.UUID | None,
        payload_json: dict[str, Any],
        now: datetime,
    ) -> ApprovalRecord:
        rec = ApprovalRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            execution_id=execution_id,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            requested_by=requested_by,
            requested_by_user_id=requested_by_user_id,
            payload_json=dict(payload_json),
            status="pending",
            decided_by=None,
            decision_reason="",
            decided_at=None,
            created_at=now,
            updated_at=now,
        )
        self.approvals[rec.id] = rec
        return rec

    async def get_approval(
        self, *, org_id: uuid.UUID, approval_id: uuid.UUID
    ) -> ApprovalRecord | None:
        rec = self.approvals.get(approval_id)
        return rec if rec is not None and rec.org_id == org_id else None

    async def list_approvals(
        self, *, org_id: uuid.UUID, status_filter: str | None = None, limit: int = 50
    ) -> list[ApprovalRecord]:
        items = [
            a
            for a in self.approvals.values()
            if a.org_id == org_id and (status_filter is None or a.status == status_filter)
        ]
        items.sort(key=lambda a: a.created_at, reverse=True)
        return items[:limit]

    async def decide_approval(
        self,
        *,
        org_id: uuid.UUID,
        approval_id: uuid.UUID,
        status: str,
        decided_by: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> ApprovalRecord | None:
        rec = await self.get_approval(org_id=org_id, approval_id=approval_id)
        if rec is None or rec.status != "pending":
            return None
        updated = replace(
            rec,
            status=status,
            decided_by=decided_by,
            decision_reason=reason[:500],
            decided_at=now,
            updated_at=now,
        )
        self.approvals[approval_id] = updated
        return updated

    async def create_notification(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        title: str,
        body: str,
        kind: str,
        resource_type: str,
        resource_id: uuid.UUID | None,
        now: datetime,
    ) -> NotificationRecord:
        rec = NotificationRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            user_id=user_id,
            title=title[:200],
            body=body,
            kind=kind[:48],
            resource_type=resource_type[:64],
            resource_id=resource_id,
            is_read=False,
            created_at=now,
        )
        self.notifications[rec.id] = rec
        return rec

    async def list_notifications(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID, limit: int = 50
    ) -> list[NotificationRecord]:
        items = [
            n
            for n in self.notifications.values()
            if n.org_id == org_id and (n.user_id is None or n.user_id == user_id)
        ]
        items.sort(key=lambda n: n.created_at, reverse=True)
        return items[:limit]

    async def mark_notification_read(
        self, *, org_id: uuid.UUID, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationRecord | None:
        rec = self.notifications.get(notification_id)
        if rec is None or rec.org_id != org_id:
            return None
        if rec.user_id is not None and rec.user_id != user_id:
            return None
        updated = replace(rec, is_read=True)
        self.notifications[notification_id] = updated
        return updated


def get_workflow_repository(
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowRepository:
    """FastAPI dependency providing SQL-backed WorkflowRepository."""
    return SqlWorkflowRepository(session)
