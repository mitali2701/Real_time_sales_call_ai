"""Authenticated API routes for workflows, execution logs, approvals inbox & notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Depends, Query, Request, status

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip, get_current_session
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.config import Settings
from app.core.audit import AuditRepository, AuditService, get_audit_repository
from app.core.permissions import require_permission
from app.crm.repository import CrmRepository, get_crm_repository
from app.crm.router import _resolve_org_pipeline_stages
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.orgs.repository import OrgRepository
from app.orgs.router import get_org_repository
from app.workflows.repository import (
    ApprovalRecord,
    NotificationRecord,
    WorkflowExecutionRecord,
    WorkflowRecord,
    WorkflowRepository,
    get_workflow_repository,
)
from app.workflows.schemas import (
    ApprovalDecisionIn,
    ApprovalOut,
    NotificationOut,
    WorkflowDispatchIn,
    WorkflowDispatchOut,
    WorkflowExecutionOut,
    WorkflowIn,
    WorkflowOut,
    WorkflowPatch,
    WorkflowTrigger,
)
from app.workflows.service import TriggerEventContext, WorkflowEngineService

workflows_router = APIRouter(tags=["workflows"])


def _require_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    return auth.active_org_id


def _wf_out(rec: WorkflowRecord) -> WorkflowOut:
    trigger_val = cast(WorkflowTrigger, rec.trigger_event)
    return WorkflowOut(
        id=rec.id,
        org_id=rec.org_id,
        name=rec.name,
        trigger_event=trigger_val,
        conditions=rec.condition_json,
        actions=rec.actions_json,
        is_enabled=rec.is_enabled,
        retry_max=rec.retry_max,
        created_by=rec.created_by,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _exec_out(rec: WorkflowExecutionRecord) -> WorkflowExecutionOut:
    return WorkflowExecutionOut(
        id=rec.id,
        org_id=rec.org_id,
        workflow_id=rec.workflow_id,
        trigger_event=rec.trigger_event,
        idempotency_key=rec.idempotency_key,
        status=rec.status,
        attempts=rec.attempts,
        max_attempts=rec.max_attempts,
        last_error=rec.last_error,
        context_json=rec.context_json,
        result_json=rec.result_json,
        finished_at=rec.finished_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _approval_out(rec: ApprovalRecord) -> ApprovalOut:
    return ApprovalOut(
        id=rec.id,
        org_id=rec.org_id,
        execution_id=rec.execution_id,
        action_type=rec.action_type,
        target_type=rec.target_type,
        target_id=rec.target_id,
        requested_by=rec.requested_by,
        requested_by_user_id=rec.requested_by_user_id,
        payload_json=rec.payload_json,
        status=rec.status,
        decided_by=rec.decided_by,
        decision_reason=rec.decision_reason,
        decided_at=rec.decided_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _notif_out(rec: NotificationRecord) -> NotificationOut:
    return NotificationOut(
        id=rec.id,
        org_id=rec.org_id,
        user_id=rec.user_id,
        title=rec.title,
        body=rec.body,
        kind=rec.kind,
        resource_type=rec.resource_type,
        resource_id=rec.resource_id,
        is_read=rec.is_read,
        created_at=rec.created_at,
    )


@workflows_router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(
    trigger_event: WorkflowTrigger | None = Query(default=None),
    auth: AuthenticatedSession = Depends(require_permission("wf:read")),
    repo: WorkflowRepository = Depends(get_workflow_repository),
) -> list[WorkflowOut]:
    """List automation rules in the active organization."""
    org_id = _require_org_id(auth)
    rows = await repo.list_workflows(org_id=org_id, trigger_event=trigger_event)
    return [_wf_out(r) for r in rows]


@workflows_router.post(
    "/workflows", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED
)
async def create_workflow(
    request: Request,
    payload: WorkflowIn,
    auth: AuthenticatedSession = Depends(require_permission("wf:write")),
    settings: Settings = Depends(get_app_settings),
    repo: WorkflowRepository = Depends(get_workflow_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    request_id: str = Depends(get_request_id),
) -> WorkflowOut:
    """Create a tenant automation rule (declarative actions only)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    now = datetime.now(UTC)
    created = await repo.create_workflow(
        org_id=org_id,
        name=payload.name.strip(),
        trigger_event=payload.trigger_event,
        condition_json=payload.conditions.model_dump(mode="json"),
        actions_json=[a.model_dump(mode="json") for a in payload.actions],
        is_enabled=payload.is_enabled,
        retry_max=payload.retry_max,
        created_by=auth.user.id,
        now=now,
    )
    await AuditService(settings=settings).record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action="workflow.created",
        target_type="workflow",
        target_id=str(created.id),
        result="success",
        request_id=request_id,
        client_ip=_resolved_ip(request, settings),
        diff_summary={"trigger_event": created.trigger_event, "is_enabled": created.is_enabled},
    )
    await repo.commit()
    await audit_repo.commit()
    return _wf_out(created)


@workflows_router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(
    workflow_id: uuid.UUID,
    payload: WorkflowPatch,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("wf:write")),
    settings: Settings = Depends(get_app_settings),
    repo: WorkflowRepository = Depends(get_workflow_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    request_id: str = Depends(get_request_id),
) -> WorkflowOut:
    """Enable/disable or tune retry configuration on an existing workflow."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    updates: dict[str, object] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.is_enabled is not None:
        updates["is_enabled"] = payload.is_enabled
    if payload.retry_max is not None:
        updates["retry_max"] = payload.retry_max
    if payload.conditions is not None:
        updates["condition_json"] = payload.conditions.model_dump(mode="json")
    if payload.actions is not None:
        updates["actions_json"] = [a.model_dump(mode="json") for a in payload.actions]

    updated = await repo.update_workflow(
        org_id=org_id,
        workflow_id=workflow_id,
        fields=updates,
        now=datetime.now(UTC),
    )
    if updated is None:
        raise ProblemError(
            status=404,
            title="Workflow not found",
            detail="Workflow does not exist in active organization.",
            problem_type="not-found",
        )
    await AuditService(settings=settings).record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action="workflow.updated",
        target_type="workflow",
        target_id=str(updated.id),
        result="success",
        request_id=request_id,
        client_ip=_resolved_ip(request, settings),
        diff_summary={"is_enabled": updated.is_enabled, "retry_max": updated.retry_max},
    )
    await repo.commit()
    await audit_repo.commit()
    return _wf_out(updated)


@workflows_router.get(
    "/workflows/{workflow_id}/executions", response_model=list[WorkflowExecutionOut]
)
async def list_workflow_executions(
    workflow_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("wf:read")),
    repo: WorkflowRepository = Depends(get_workflow_repository),
) -> list[WorkflowExecutionOut]:
    """List execution history for a workflow in the active organization."""
    org_id = _require_org_id(auth)
    wf = await repo.get_workflow(org_id=org_id, workflow_id=workflow_id)
    if wf is None:
        raise ProblemError(
            status=404,
            title="Workflow not found",
            detail="Workflow does not exist in active organization.",
            problem_type="not-found",
        )
    rows = await repo.list_executions(
        org_id=org_id, workflow_id=workflow_id, limit=limit, offset=offset
    )
    return [_exec_out(r) for r in rows]


@workflows_router.post("/workflows/events/dispatch", response_model=WorkflowDispatchOut)
async def dispatch_workflow_event(
    request: Request,
    payload: WorkflowDispatchIn,
    auth: AuthenticatedSession = Depends(require_permission("wf:write")),
    settings: Settings = Depends(get_app_settings),
    repo: WorkflowRepository = Depends(get_workflow_repository),
    crm_repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
) -> WorkflowDispatchOut:
    """Dispatch or replay a domain event idempotently through active workflows."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    if payload.assigned_to is not None:
        member = await org_repo.get_member_by_user(org_id=org_id, user_id=payload.assigned_to)
        if member is None or member.status != "active":
            raise ProblemError(
                status=422,
                title="Invalid assignee",
                detail="assigned_to must belong to an active member of this organization.",
                problem_type="validation-error",
            )
    if payload.customer_id is not None:
        cust = await crm_repo.get_customer(org_id=org_id, customer_id=payload.customer_id)
        if cust is None:
            raise ProblemError(
                status=422,
                title="Invalid customer reference",
                detail="customer_id does not exist in this organization.",
                problem_type="validation-error",
            )
    svc = WorkflowEngineService(wf_repo=repo, crm_repo=crm_repo)
    executions, replayed, executed = await svc.dispatch_event(
        TriggerEventContext(
            org_id=org_id,
            trigger_event=payload.trigger_event,
            idempotency_key=payload.idempotency_key,
            resource_type=payload.resource_type,
            resource_id=payload.resource_id,
            actor_user_id=auth.user.id,
            customer_id=payload.customer_id,
            assigned_to=payload.assigned_to,
            title=payload.title,
            score=payload.score,
            stage=payload.stage,
            priority=payload.priority,
        )
    )
    await repo.commit()
    return WorkflowDispatchOut(
        executions=[_exec_out(e) for e in executions],
        replayed_count=replayed,
        executed_count=executed,
    )


@workflows_router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthenticatedSession = Depends(require_permission("approve")),
    repo: WorkflowRepository = Depends(get_workflow_repository),
) -> list[ApprovalOut]:
    """List sensitive-action approval requests for the active organization."""
    org_id = _require_org_id(auth)
    rows = await repo.list_approvals(org_id=org_id, status_filter=status_filter, limit=limit)
    return [_approval_out(r) for r in rows]


@workflows_router.post("/approvals/{approval_id}/decision", response_model=ApprovalOut)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("approve")),
    settings: Settings = Depends(get_app_settings),
    repo: WorkflowRepository = Depends(get_workflow_repository),
    crm_repo: CrmRepository = Depends(get_crm_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    request_id: str = Depends(get_request_id),
) -> ApprovalOut:
    """Approve or reject a sensitive action request (human operators only)."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    allowed_stages = await _resolve_org_pipeline_stages(org_id, template_repo)
    svc = WorkflowEngineService(wf_repo=repo, crm_repo=crm_repo)
    decided = await svc.decide_approval(
        org_id=org_id,
        approval_id=approval_id,
        decision=payload.decision,
        reason=payload.reason.strip(),
        actor_user_id=auth.user.id,
        is_ai_caller=False,
        allowed_lead_stages=allowed_stages,
    )
    await AuditService(settings=settings).record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action="workflow.approval.decided",
        target_type="approval",
        target_id=str(decided.id),
        result="success",
        request_id=request_id,
        client_ip=_resolved_ip(request, settings),
        diff_summary={"decision": decided.status, "action_type": decided.action_type},
    )
    await repo.commit()
    await audit_repo.commit()
    return _approval_out(decided)


@workflows_router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthenticatedSession = Depends(get_current_session),
    repo: WorkflowRepository = Depends(get_workflow_repository),
) -> list[NotificationOut]:
    """List in-app notifications scoped to the active org and authenticated user."""
    org_id = _require_org_id(auth)
    rows = await repo.list_notifications(org_id=org_id, user_id=auth.user.id, limit=limit)
    return [_notif_out(r) for r in rows]


@workflows_router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    settings: Settings = Depends(get_app_settings),
    repo: WorkflowRepository = Depends(get_workflow_repository),
) -> NotificationOut:
    """Mark an in-app notification as read."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    updated = await repo.mark_notification_read(
        org_id=org_id, notification_id=notification_id, user_id=auth.user.id
    )
    if updated is None:
        raise ProblemError(
            status=404,
            title="Notification not found",
            detail="Notification does not exist for the current user in active organization.",
            problem_type="not-found",
        )
    await repo.commit()
    return _notif_out(updated)
