"""Authenticated API routes for support tickets, escalation, and human handoff (CNV-036)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.consent.repository import ConsentRepository, get_consent_repository
from app.core.audit import AuditRepository, AuditService, get_audit_repository
from app.core.permissions import can, require_permission
from app.crm.repository import CrmRepository, get_crm_repository
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.orgs.repository import OrgRepository
from app.orgs.router import get_org_repository
from app.support.repository import SupportRepository, TicketRecord, get_support_repository
from app.support.schemas import (
    TicketConfirmIn,
    TicketIn,
    TicketOut,
    TicketPatch,
    TicketPriority,
    TicketSource,
    TicketStatus,
)
from app.workflows.repository import WorkflowRepository, get_workflow_repository
from app.workflows.service import TriggerEventContext, WorkflowEngineService

support_router = APIRouter(tags=["support"])


def _require_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    return auth.active_org_id


def _ticket_out(rec: TicketRecord) -> TicketOut:
    status_val: TicketStatus = rec.status  # type: ignore[assignment]
    priority_val: TicketPriority = rec.priority  # type: ignore[assignment]
    source_val: TicketSource = rec.source  # type: ignore[assignment]
    return TicketOut(
        id=rec.id,
        org_id=rec.org_id,
        subject=rec.subject,
        description=rec.description,
        status=status_val,
        priority=priority_val,
        escalation_reason=rec.escalation_reason,
        source=source_val,
        assigned_to=rec.assigned_to,
        customer_id=rec.customer_id,
        conversation_id=rec.conversation_id,
        created_by=rec.created_by,
        confirmed_by=rec.confirmed_by,
        confirmed_at=rec.confirmed_at,
        resolved_at=rec.resolved_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


async def _validate_assignee(
    org_repo: OrgRepository, *, org_id: uuid.UUID, user_id: uuid.UUID | None
) -> None:
    if user_id is None:
        return
    member = await org_repo.get_member_by_user(org_id=org_id, user_id=user_id)
    if member is None or member.status != "active":
        raise ProblemError(
            status=422,
            title="Invalid assignee",
            detail="Assignee must be an active member of this organization.",
            problem_type="validation-error",
        )


async def _write_audit(
    audit_repo: AuditRepository,
    *,
    settings: Settings,
    request: Request,
    auth: AuthenticatedSession,
    org_id: uuid.UUID,
    action: str,
    target_id: uuid.UUID,
    diff: dict[str, Any] | None = None,
) -> None:
    svc = AuditService(settings=settings)
    await svc.record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action=action,
        target_type="support_ticket",
        target_id=str(target_id),
        result="success",
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
        diff_summary=diff,
    )


@support_router.get("/tickets", response_model=list[TicketOut])
async def list_tickets(
    status_filter: TicketStatus | None = Query(default=None, alias="status"),
    assigned_to: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("support:read")),
    repo: SupportRepository = Depends(get_support_repository),
) -> list[TicketOut]:
    """List support tickets and escalation drafts for the active organization."""
    org_id = _require_org_id(auth)
    rows = await repo.list_tickets(
        org_id=org_id,
        status=status_filter,
        assigned_to=assigned_to,
        limit=limit,
        offset=offset,
    )
    return [_ticket_out(r) for r in rows]


@support_router.get("/tickets/{ticket_id}", response_model=TicketOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("support:read")),
    repo: SupportRepository = Depends(get_support_repository),
) -> TicketOut:
    """Retrieve a single support ticket within the active organization."""
    org_id = _require_org_id(auth)
    row = await repo.get_ticket(org_id=org_id, ticket_id=ticket_id)
    if row is None:
        raise ProblemError(
            status=404,
            title="Ticket not found",
            detail="Support ticket does not exist in this organization.",
            problem_type="not-found",
        )
    return _ticket_out(row)


@support_router.post(
    "/tickets",
    response_model=TicketOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_ticket(
    payload: TicketIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("support:write")),
    settings: Settings = Depends(get_app_settings),
    repo: SupportRepository = Depends(get_support_repository),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    crm_repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    wf_repo: WorkflowRepository = Depends(get_workflow_repository),
) -> TicketOut:
    """Create a support ticket or an assistant escalation draft requiring human confirmation."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)

    await _validate_assignee(org_repo, org_id=org_id, user_id=payload.assigned_to)

    customer_id = payload.customer_id
    if payload.conversation_id is not None:
        conv = await consent_repo.get_conversation(org_id, payload.conversation_id)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Referenced conversation does not exist in this organization.",
                problem_type="not-found",
            )
        if not can(auth, "conv:read_all") and conv.owner_user_id not in (None, auth.user.id):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="You do not have access to escalate this conversation.",
                problem_type="forbidden",
            )
        if customer_id is None:
            customer_id = conv.customer_id
        if payload.source == "conversation_handoff":
            await consent_repo.flag_handoff(
                org_id=org_id,
                conversation_id=conv.id,
                reason=f"[{payload.escalation_reason}] {payload.subject}",
                now=datetime.now(UTC),
            )

    if customer_id is not None:
        cust = await crm_repo.get_customer(org_id=org_id, customer_id=customer_id)
        if cust is None:
            raise ProblemError(
                status=404,
                title="Customer not found",
                detail="Referenced customer does not exist in this organization.",
                problem_type="not-found",
            )

    # Assistant escalations always create a draft requiring explicit human confirmation.
    initial_status = "draft" if payload.source == "assistant" else "open"

    created = await repo.create_ticket(
        org_id=org_id,
        subject=payload.subject,
        description=payload.description,
        status=initial_status,
        priority=payload.priority,
        escalation_reason=payload.escalation_reason,
        source=payload.source,
        assigned_to=payload.assigned_to,
        customer_id=customer_id,
        conversation_id=payload.conversation_id,
        created_by=auth.user.id,
    )
    if customer_id is not None and initial_status == "open":
        await crm_repo.append_interaction(
            org_id=org_id,
            customer_id=customer_id,
            conversation_id=payload.conversation_id,
            ticket_id=created.id,
            interaction_type="ticket_created",
            summary=(
                f"Support ticket created ({payload.escalation_reason}): {payload.subject[:120]}"
            ),
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="support.ticket.created",
        target_id=created.id,
        diff={
            "status": created.status,
            "priority": created.priority,
            "source": created.source,
            "escalation_reason": created.escalation_reason,
        },
    )
    if initial_status == "open" and (
        payload.priority in {"high", "urgent"} or payload.source != "manual"
    ):
        await WorkflowEngineService(wf_repo=wf_repo, crm_repo=crm_repo).dispatch_event(
            TriggerEventContext(
                org_id=org_id,
                trigger_event="ticket.escalated",
                idempotency_key=f"ticket.escalated:{created.id}",
                resource_type="ticket",
                resource_id=created.id,
                actor_user_id=auth.user.id,
                customer_id=created.customer_id,
                assigned_to=created.assigned_to,
                title=created.subject,
                priority=created.priority,
            )
        )
    await repo.commit()
    return _ticket_out(created)


@support_router.post("/tickets/{ticket_id}/confirm", response_model=TicketOut)
async def confirm_ticket_draft(
    ticket_id: uuid.UUID,
    payload: TicketConfirmIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("support:write")),
    settings: Settings = Depends(get_app_settings),
    repo: SupportRepository = Depends(get_support_repository),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    crm_repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    wf_repo: WorkflowRepository = Depends(get_workflow_repository),
) -> TicketOut:
    """Confirm an assistant escalation draft and open it in the support queue."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    existing = await repo.get_ticket(org_id=org_id, ticket_id=ticket_id)
    if existing is None:
        raise ProblemError(
            status=404,
            title="Ticket not found",
            detail="Support ticket does not exist in this organization.",
            problem_type="not-found",
        )
    if existing.status != "draft":
        raise ProblemError(
            status=409,
            title="Already confirmed",
            detail="Only draft escalation tickets can be confirmed.",
            problem_type="conflict",
        )
    fields = payload.model_dump(exclude_unset=True)
    if "assigned_to" in fields:
        await _validate_assignee(org_repo, org_id=org_id, user_id=fields["assigned_to"])

    now = datetime.now(UTC)
    fields["status"] = "open"
    fields["confirmed_by"] = auth.user.id
    fields["confirmed_at"] = now

    updated = await repo.update_ticket(
        org_id=org_id,
        ticket_id=ticket_id,
        fields=fields,
        expected_status="draft",
    )
    if updated is None:
        raise ProblemError(
            status=409,
            title="Already confirmed",
            detail="Only draft escalation tickets can be confirmed.",
            problem_type="conflict",
        )
    if updated.conversation_id is not None:
        await consent_repo.flag_handoff(
            org_id=org_id,
            conversation_id=updated.conversation_id,
            reason=f"[{updated.escalation_reason}] {updated.subject}",
            now=now,
        )
    if updated.customer_id is not None:
        await crm_repo.append_interaction(
            org_id=org_id,
            customer_id=updated.customer_id,
            conversation_id=updated.conversation_id,
            ticket_id=updated.id,
            interaction_type="ticket_confirmed",
            summary=f"Escalated support ticket confirmed: {updated.subject[:120]}",
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="support.ticket.confirmed",
        target_id=updated.id,
        diff={"priority": updated.priority, "assigned_to": str(updated.assigned_to or "")},
    )
    await WorkflowEngineService(wf_repo=wf_repo, crm_repo=crm_repo).dispatch_event(
        TriggerEventContext(
            org_id=org_id,
            trigger_event="ticket.escalated",
            idempotency_key=f"ticket.escalated:{updated.id}",
            resource_type="ticket",
            resource_id=updated.id,
            actor_user_id=auth.user.id,
            customer_id=updated.customer_id,
            assigned_to=updated.assigned_to,
            title=updated.subject,
            priority=updated.priority,
        )
    )
    await repo.commit()
    return _ticket_out(updated)


@support_router.patch("/tickets/{ticket_id}", response_model=TicketOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketPatch,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("support:write")),
    settings: Settings = Depends(get_app_settings),
    repo: SupportRepository = Depends(get_support_repository),
    crm_repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> TicketOut:
    """Update ticket assignment, priority, reason, or lifecycle status."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    existing = await repo.get_ticket(org_id=org_id, ticket_id=ticket_id)
    if existing is None:
        raise ProblemError(
            status=404,
            title="Ticket not found",
            detail="Support ticket does not exist in this organization.",
            problem_type="not-found",
        )
    fields = payload.model_dump(exclude_unset=True)
    if existing.status == "draft" and "status" in fields:
        raise ProblemError(
            status=422,
            title="Confirmation required",
            detail="Draft tickets must be confirmed via POST /tickets/{id}/confirm before opening.",
            problem_type="validation-error",
        )
    if "assigned_to" in fields:
        await _validate_assignee(org_repo, org_id=org_id, user_id=fields["assigned_to"])
    if not fields:
        return _ticket_out(existing)

    updated = await repo.update_ticket(org_id=org_id, ticket_id=ticket_id, fields=fields)
    if updated is None:
        raise ProblemError(
            status=404,
            title="Ticket not found",
            detail="Support ticket does not exist in this organization.",
            problem_type="not-found",
        )
    if (
        updated.customer_id is not None
        and "status" in fields
        and fields["status"] != existing.status
    ):
        await crm_repo.append_interaction(
            org_id=org_id,
            customer_id=updated.customer_id,
            conversation_id=updated.conversation_id,
            ticket_id=updated.id,
            interaction_type="ticket_updated",
            summary=f"Support ticket status moved to '{updated.status}'.",
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="support.ticket.updated",
        target_id=updated.id,
        diff={"fields": sorted(fields.keys())},
    )
    await repo.commit()
    return _ticket_out(updated)
