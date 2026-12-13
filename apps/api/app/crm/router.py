"""Authenticated CRM API routes for customers, leads, follow-up tasks, timeline, and tags."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, status

from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.service import resolve_effective_snapshot
from app.config import Settings
from app.consent.repository import ConsentRepository, get_consent_repository
from app.core.audit import AuditRepository, AuditService, get_audit_repository
from app.core.permissions import can, require_permission
from app.crm.repository import (
    CrmCustomerRecord,
    CrmInteractionRecord,
    CrmLeadRecord,
    CrmRepository,
    CrmTagRecord,
    CrmTaskRecord,
    DuplicateCustomerError,
    get_crm_repository,
)
from app.crm.schemas import (
    CustomerDetailOut,
    CustomerIn,
    CustomerOut,
    CustomerPatch,
    InteractionOut,
    LeadIn,
    LeadOut,
    LeadPatch,
    TagAttachIn,
    TagIn,
    TagOut,
    TaskIn,
    TaskOut,
    TaskPatch,
)
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.orgs.repository import OrgRepository
from app.orgs.router import get_org_repository
from app.support.repository import SupportRepository, get_support_repository
from app.workflows.repository import WorkflowRepository, get_workflow_repository
from app.workflows.service import TriggerEventContext, WorkflowEngineService

crm_router = APIRouter(tags=["crm"])


async def _validate_org_member(
    org_repo: OrgRepository, *, org_id: uuid.UUID, user_id: uuid.UUID | None, field: str
) -> None:
    if user_id is None:
        return
    member = await org_repo.get_member_by_user(org_id=org_id, user_id=user_id)
    if member is None or member.status != "active":
        raise ProblemError(
            status=422,
            title="Invalid user reference",
            detail=f"Referenced {field} is not an active member of this organization.",
            problem_type="validation-error",
        )

DEFAULT_PIPELINE_STAGES: tuple[str, ...] = (
    "new",
    "qualified",
    "proposal",
    "negotiation",
    "won",
    "lost",
)


def _require_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    return auth.active_org_id


def _tag_out(tag: CrmTagRecord) -> TagOut:
    return TagOut(
        id=tag.id,
        org_id=tag.org_id,
        name=tag.name,
        color=tag.color,
        created_at=tag.created_at,
    )


def _customer_out(
    rec: CrmCustomerRecord,
    tags: list[CrmTagRecord] | None = None,
) -> CustomerOut:
    return CustomerOut(
        id=rec.id,
        org_id=rec.org_id,
        full_name=rec.full_name,
        email=rec.email,
        phone=rec.phone,
        source=rec.source,
        owner_user_id=rec.owner_user_id,
        preferences=rec.preferences,
        tags=[_tag_out(t) for t in (tags or [])],
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _interaction_out(rec: CrmInteractionRecord) -> InteractionOut:
    return InteractionOut(
        id=rec.id,
        org_id=rec.org_id,
        customer_id=rec.customer_id,
        lead_id=rec.lead_id,
        conversation_id=rec.conversation_id,
        ticket_id=rec.ticket_id,
        task_id=rec.task_id,
        interaction_type=rec.interaction_type,
        summary=rec.summary,
        actor_user_id=rec.actor_user_id,
        created_at=rec.created_at,
    )


def _lead_out(
    rec: CrmLeadRecord,
    *,
    customer_name: str | None = None,
    tags: list[CrmTagRecord] | None = None,
) -> LeadOut:
    return LeadOut(
        id=rec.id,
        org_id=rec.org_id,
        customer_id=rec.customer_id,
        customer_name=customer_name,
        title=rec.title,
        stage=rec.stage,
        score=rec.score,
        source=rec.source,
        assigned_to=rec.assigned_to,
        interested_product_ids=rec.interested_product_ids,
        created_from_conversation=rec.created_from_conversation,
        idempotency_key=rec.idempotency_key,
        notes=rec.notes,
        tags=[_tag_out(t) for t in (tags or [])],
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _task_out(rec: CrmTaskRecord) -> TaskOut:
    status_val: Any = rec.status
    return TaskOut(
        id=rec.id,
        org_id=rec.org_id,
        title=rec.title,
        description=rec.description,
        status=status_val,
        due_at=rec.due_at,
        assigned_to=rec.assigned_to,
        customer_id=rec.customer_id,
        lead_id=rec.lead_id,
        ticket_id=rec.ticket_id,
        created_by=rec.created_by,
        completed_at=rec.completed_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


async def _resolve_org_pipeline_stages(
    org_id: uuid.UUID,
    template_repo: TemplateRepository,
) -> list[str]:
    org_settings = await template_repo.get_org_settings(org_id=org_id)
    if org_settings is None:
        return list(DEFAULT_PIPELINE_STAGES)
    effective, _ = resolve_effective_snapshot(
        template_snapshot=org_settings.template_snapshot,
        custom_overrides=org_settings.custom_overrides,
    )
    raw_stages = effective.get("pipeline_stages") or []
    stages: list[str] = []
    for item in raw_stages:
        if isinstance(item, str) and item.strip():
            stages.append(item.strip())
        elif isinstance(item, dict):
            name = item.get("key") or item.get("id") or item.get("name")
            if isinstance(name, str) and name.strip():
                stages.append(name.strip())
    return stages or list(DEFAULT_PIPELINE_STAGES)


def _match_stage(stage: str, allowed_stages: list[str]) -> str:
    lowered = stage.strip().lower()
    for candidate in allowed_stages:
        if candidate.lower() == lowered:
            return candidate
    raise ProblemError(
        status=422,
        title="Invalid lead stage",
        detail=(
            f"Stage '{stage}' is not valid for this organization. "
            f"Allowed: {', '.join(allowed_stages)}"
        ),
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
    target_type: str,
    target_id: uuid.UUID,
    diff: dict[str, Any] | None = None,
) -> None:
    svc = AuditService(settings=settings)
    await svc.record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        result="success",
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
        diff_summary=diff,
    )


@crm_router.get("/crm/stages", response_model=list[str])
async def get_crm_stages(
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    template_repo: TemplateRepository = Depends(get_template_repository),
) -> list[str]:
    """Return the effective pipeline stages for the active organization."""
    return await _resolve_org_pipeline_stages(_require_org_id(auth), template_repo)


@crm_router.get("/customers", response_model=list[CustomerOut])
async def list_customers(
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    repo: CrmRepository = Depends(get_crm_repository),
) -> list[CustomerOut]:
    """List customers for the active organization."""
    org_id = _require_org_id(auth)
    owner_filter = auth.user.id if auth.role == "sales" else None
    rows = await repo.list_customers(
        org_id=org_id,
        q=q,
        owner_user_id=owner_filter,
        limit=limit,
        offset=offset,
    )
    tags_map = await repo.list_entity_tags(
        org_id=org_id,
        entity_type="customer",
        entity_ids=[r.id for r in rows],
    )
    return [_customer_out(r, tags_map.get(r.id)) for r in rows]


@crm_router.post(
    "/customers",
    response_model=CustomerOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    payload: CustomerIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> CustomerOut:
    """Create a customer with duplicate contact detection."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    owner_id = payload.owner_user_id or auth.user.id
    if auth.role == "sales" and owner_id != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only own their own customer records.",
            problem_type="forbidden",
        )
    if payload.owner_user_id is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=payload.owner_user_id, field="owner_user_id"
        )
    try:
        created = await repo.create_customer(
            org_id=org_id,
            full_name=payload.full_name,
            email=payload.email,
            phone=payload.phone,
            source=payload.source,
            owner_user_id=owner_id,
            preferences=payload.preferences,
        )
    except DuplicateCustomerError as exc:
        raise ProblemError(
            status=409,
            title="Duplicate customer",
            detail=f"A customer with this email or phone already exists (id={exc.existing.id}).",
            problem_type="conflict",
        ) from exc

    await repo.append_interaction(
        org_id=org_id,
        customer_id=created.id,
        interaction_type="customer_created",
        summary=f"Customer '{created.full_name}' created ({created.source}).",
        actor_user_id=auth.user.id,
    )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.customer.created",
        target_type="customer",
        target_id=created.id,
        diff={"source": created.source},
    )
    await repo.commit()
    return _customer_out(created)


@crm_router.get("/customers/{customer_id}", response_model=CustomerDetailOut)
async def get_customer_detail(
    customer_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    repo: CrmRepository = Depends(get_crm_repository),
) -> CustomerDetailOut:
    """Retrieve a customer profile, activity timeline, leads, and follow-up tasks."""
    org_id = _require_org_id(auth)
    customer = await repo.get_customer(org_id=org_id, customer_id=customer_id)
    if customer is None:
        raise ProblemError(
            status=404,
            title="Customer not found",
            detail="Customer does not exist in this organization.",
            problem_type="not-found",
        )
    assigned_filter = auth.user.id if auth.role == "sales" else None
    leads = await repo.list_leads(
        org_id=org_id,
        assigned_to=assigned_filter,
        customer_id=customer_id,
        limit=100,
    )
    tasks = await repo.list_tasks(
        org_id=org_id,
        assigned_to=assigned_filter,
        customer_id=customer_id,
        limit=100,
    )
    if (
        auth.role == "sales"
        and customer.owner_user_id != auth.user.id
        and not leads
        and not tasks
    ):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only view customers owned by or assigned to them.",
            problem_type="forbidden",
        )
    timeline = await repo.list_interactions(
        org_id=org_id,
        customer_id=customer_id,
        limit=100,
    )
    if auth.role == "sales" and customer.owner_user_id != auth.user.id:
        lead_ids = {lead.id for lead in leads}
        task_ids = {t.id for t in tasks}
        timeline = [
            item
            for item in timeline
            if item.actor_user_id == auth.user.id
            or (item.lead_id is not None and item.lead_id in lead_ids)
            or (item.task_id is not None and item.task_id in task_ids)
        ]
    tags_map = await repo.list_entity_tags(
        org_id=org_id,
        entity_type="customer",
        entity_ids=[customer.id],
    )
    return CustomerDetailOut(
        customer=_customer_out(customer, tags_map.get(customer.id)),
        timeline=[_interaction_out(i) for i in timeline],
        leads=[_lead_out(lead, customer_name=customer.full_name) for lead in leads],
        tasks=[_task_out(t) for t in tasks],
    )


@crm_router.patch("/customers/{customer_id}", response_model=CustomerOut)
async def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerPatch,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> CustomerOut:
    """Update a customer profile with duplicate contact protection."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    existing = await repo.get_customer(org_id=org_id, customer_id=customer_id)
    if existing is None:
        raise ProblemError(
            status=404,
            title="Customer not found",
            detail="Customer does not exist in this organization.",
            problem_type="not-found",
        )
    if auth.role == "sales" and existing.owner_user_id != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only update their own customer records.",
            problem_type="forbidden",
        )
    fields = payload.model_dump(exclude_unset=True)
    if (
        "owner_user_id" in fields
        and auth.role == "sales"
        and fields["owner_user_id"] != auth.user.id
    ):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives cannot reassign customer ownership.",
            problem_type="forbidden",
        )
    if "owner_user_id" in fields and fields["owner_user_id"] is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=fields["owner_user_id"], field="owner_user_id"
        )
    if not fields:
        return _customer_out(existing)
    try:
        updated = await repo.update_customer(
            org_id=org_id,
            customer_id=customer_id,
            fields=fields,
        )
    except DuplicateCustomerError as exc:
        raise ProblemError(
            status=409,
            title="Duplicate customer",
            detail=(
                f"Another customer with this email or phone already exists (id={exc.existing.id})."
            ),
            problem_type="conflict",
        ) from exc
    if updated is None:
        raise ProblemError(
            status=404,
            title="Customer not found",
            detail="Customer does not exist in this organization.",
            problem_type="not-found",
        )
    await repo.append_interaction(
        org_id=org_id,
        customer_id=updated.id,
        interaction_type="customer_updated",
        summary=f"Customer profile updated ({', '.join(sorted(fields.keys()))}).",
        actor_user_id=auth.user.id,
    )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.customer.updated",
        target_type="customer",
        target_id=updated.id,
        diff={"fields": sorted(fields.keys())},
    )
    await repo.commit()
    return _customer_out(updated)


@crm_router.get("/leads", response_model=list[LeadOut])
async def list_leads(
    stage: str | None = Query(default=None, max_length=64),
    customer_id: uuid.UUID | None = Query(default=None),
    assigned_to: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    repo: CrmRepository = Depends(get_crm_repository),
) -> list[LeadOut]:
    """List leads; Sales representatives only see leads assigned to themselves."""
    org_id = _require_org_id(auth)
    effective_assigned = auth.user.id if auth.role == "sales" else assigned_to
    rows = await repo.list_leads(
        org_id=org_id,
        stage=stage,
        assigned_to=effective_assigned,
        customer_id=customer_id,
        limit=limit,
        offset=offset,
    )
    customers_map = await repo.get_customers_by_ids(
        org_id=org_id,
        customer_ids=[r.customer_id for r in rows],
    )
    customer_names = {cid: c.full_name for cid, c in customers_map.items()}
    tags_map = await repo.list_entity_tags(
        org_id=org_id,
        entity_type="lead",
        entity_ids=[r.id for r in rows],
    )
    return [
        _lead_out(r, customer_name=customer_names.get(r.customer_id), tags=tags_map.get(r.id))
        for r in rows
    ]


@crm_router.post(
    "/leads",
    response_model=LeadOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_lead(
    payload: LeadIn,
    request: Request,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    wf_repo: WorkflowRepository = Depends(get_workflow_repository),
) -> LeadOut:
    """Create a lead with template stage validation, idempotency, and AI confirmation gate."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)

    if (
        idempotency_key_header
        and payload.idempotency_key
        and idempotency_key_header.strip() != payload.idempotency_key.strip()
    ):
        raise ProblemError(
            status=422,
            title="Idempotency key mismatch",
            detail="Header Idempotency-Key does not match body idempotency_key.",
            problem_type="validation-error",
        )
    effective_idem_key = (
        idempotency_key_header.strip()
        if idempotency_key_header and idempotency_key_header.strip()
        else (payload.idempotency_key.strip() if payload.idempotency_key else None)
    )

    if effective_idem_key:
        existing_idem = await repo.get_lead_by_idempotency_key(
            org_id=org_id,
            idempotency_key=effective_idem_key,
        )
        if existing_idem is not None:
            if auth.role == "sales" and existing_idem.assigned_to != auth.user.id:
                raise ProblemError(
                    status=403,
                    title="Forbidden",
                    detail="Lead belongs to another assignee.",
                    problem_type="forbidden",
                )
            cust = await repo.get_customer(org_id=org_id, customer_id=existing_idem.customer_id)
            return _lead_out(existing_idem, customer_name=cust.full_name if cust else None)

    is_ai_sourced = payload.source.lower().startswith("ai") or payload.source.lower() == "copilot"
    if is_ai_sourced and not payload.confirmed:
        raise ProblemError(
            status=422,
            title="Confirmation required",
            detail="AI-sourced lead creation requires explicit user confirmation (confirmed=true).",
            problem_type="validation-error",
        )

    customer = await repo.get_customer(org_id=org_id, customer_id=payload.customer_id)
    if customer is None:
        raise ProblemError(
            status=404,
            title="Customer not found",
            detail="Referenced customer does not exist in this organization.",
            problem_type="not-found",
        )

    allowed_stages = await _resolve_org_pipeline_stages(org_id, template_repo)
    resolved_stage = (
        _match_stage(payload.stage, allowed_stages) if payload.stage else allowed_stages[0]
    )

    assigned_to = payload.assigned_to
    if auth.role == "sales":
        if assigned_to is not None and assigned_to != auth.user.id:
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Sales representatives cannot assign leads to other team members.",
                problem_type="forbidden",
            )
        assigned_to = auth.user.id
    elif assigned_to is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=assigned_to, field="assigned_to"
        )
    if payload.created_from_conversation is not None:
        conv = await consent_repo.get_conversation(org_id, payload.created_from_conversation)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Referenced conversation does not exist in this organization.",
                problem_type="not-found",
            )

    created = await repo.create_lead(
        org_id=org_id,
        customer_id=payload.customer_id,
        title=payload.title,
        stage=resolved_stage,
        score=payload.score,
        source=payload.source,
        assigned_to=assigned_to,
        interested_product_ids=payload.interested_product_ids,
        created_from_conversation=payload.created_from_conversation,
        idempotency_key=effective_idem_key,
        notes=payload.notes,
    )
    await repo.append_interaction(
        org_id=org_id,
        customer_id=customer.id,
        lead_id=created.id,
        conversation_id=created.created_from_conversation,
        interaction_type="lead_created",
        summary=f"Lead '{created.title}' created in stage '{created.stage}'.",
        actor_user_id=auth.user.id,
    )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.lead.created",
        target_type="lead",
        target_id=created.id,
        diff={"stage": created.stage, "source": created.source},
    )
    await WorkflowEngineService(wf_repo=wf_repo, crm_repo=repo).dispatch_event(
        TriggerEventContext(
            org_id=org_id,
            trigger_event="lead.created",
            idempotency_key=f"lead.created:{created.id}",
            resource_type="lead",
            resource_id=created.id,
            actor_user_id=auth.user.id,
            customer_id=created.customer_id,
            assigned_to=created.assigned_to,
            title=created.title,
            score=created.score,
            stage=created.stage,
        )
    )
    await repo.commit()
    return _lead_out(created, customer_name=customer.full_name)


@crm_router.patch("/leads/{lead_id}", response_model=LeadOut)
async def update_lead(
    lead_id: uuid.UUID,
    payload: LeadPatch,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    wf_repo: WorkflowRepository = Depends(get_workflow_repository),
) -> LeadOut:
    """Update lead stage, score, assignment, or notes."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    existing = await repo.get_lead(org_id=org_id, lead_id=lead_id)
    if existing is None:
        raise ProblemError(
            status=404,
            title="Lead not found",
            detail="Lead does not exist in this organization.",
            problem_type="not-found",
        )
    if auth.role == "sales" and existing.assigned_to != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only update leads assigned to them.",
            problem_type="forbidden",
        )

    fields = payload.model_dump(exclude_unset=True)
    if "assigned_to" in fields and auth.role == "sales" and fields["assigned_to"] != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives cannot reassign leads to other team members.",
            problem_type="forbidden",
        )
    if "assigned_to" in fields and fields["assigned_to"] is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=fields["assigned_to"], field="assigned_to"
        )
    if "stage" in fields and fields["stage"] is not None:
        allowed_stages = await _resolve_org_pipeline_stages(org_id, template_repo)
        fields["stage"] = _match_stage(fields["stage"], allowed_stages)

    updated = await repo.update_lead(org_id=org_id, lead_id=lead_id, fields=fields)
    if updated is None:
        raise ProblemError(
            status=404,
            title="Lead not found",
            detail="Lead does not exist in this organization.",
            problem_type="not-found",
        )
    customer = await repo.get_customer(org_id=org_id, customer_id=updated.customer_id)
    if "stage" in fields and fields["stage"] != existing.stage:
        await repo.append_interaction(
            org_id=org_id,
            customer_id=updated.customer_id,
            lead_id=updated.id,
            interaction_type="lead_stage_changed",
            summary=f"Lead '{updated.title}' moved from '{existing.stage}' to '{updated.stage}'.",
            actor_user_id=auth.user.id,
        )
    elif fields:
        await repo.append_interaction(
            org_id=org_id,
            customer_id=updated.customer_id,
            lead_id=updated.id,
            interaction_type="lead_updated",
            summary=f"Lead '{updated.title}' updated ({', '.join(sorted(fields.keys()))}).",
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.lead.updated",
        target_type="lead",
        target_id=updated.id,
        diff={"fields": sorted(fields.keys())},
    )
    await repo.commit()
    return _lead_out(updated, customer_name=customer.full_name if customer else None)


@crm_router.get("/tasks", response_model=list[TaskOut])
async def list_tasks(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    customer_id: uuid.UUID | None = Query(default=None),
    lead_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    repo: CrmRepository = Depends(get_crm_repository),
) -> list[TaskOut]:
    """List follow-up tasks; Sales representatives only see their assigned tasks."""
    org_id = _require_org_id(auth)
    assigned_filter = auth.user.id if auth.role == "sales" else None
    rows = await repo.list_tasks(
        org_id=org_id,
        status=status_filter,
        assigned_to=assigned_filter,
        customer_id=customer_id,
        lead_id=lead_id,
        limit=limit,
        offset=offset,
    )
    return [_task_out(r) for r in rows]


@crm_router.post(
    "/tasks",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_task(
    payload: TaskIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    support_repo: SupportRepository = Depends(get_support_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> TaskOut:
    """Create a follow-up task linked to a customer or lead."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    assigned_to = payload.assigned_to or auth.user.id
    if auth.role == "sales" and assigned_to != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only assign follow-up tasks to themselves.",
            problem_type="forbidden",
        )
    if payload.assigned_to is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=payload.assigned_to, field="assigned_to"
        )
    customer_id = payload.customer_id
    if payload.lead_id is not None:
        lead = await repo.get_lead(org_id=org_id, lead_id=payload.lead_id)
        if lead is None:
            raise ProblemError(
                status=404,
                title="Lead not found",
                detail="Referenced lead does not exist in this organization.",
                problem_type="not-found",
            )
        if auth.role == "sales" and lead.assigned_to != auth.user.id:
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Sales representatives may only create tasks on leads assigned to them.",
                problem_type="forbidden",
            )
        if customer_id is None:
            customer_id = lead.customer_id
    if customer_id is not None:
        customer = await repo.get_customer(org_id=org_id, customer_id=customer_id)
        if customer is None:
            raise ProblemError(
                status=404,
                title="Customer not found",
                detail="Referenced customer does not exist in this organization.",
                problem_type="not-found",
            )
        if (
            auth.role == "sales"
            and payload.lead_id is None
            and customer.owner_user_id != auth.user.id
        ):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Sales representatives may only create tasks for their own customers.",
                problem_type="forbidden",
            )
    if payload.ticket_id is not None:
        ticket = await support_repo.get_ticket(org_id=org_id, ticket_id=payload.ticket_id)
        if ticket is None:
            raise ProblemError(
                status=404,
                title="Ticket not found",
                detail="Referenced ticket does not exist in this organization.",
                problem_type="not-found",
            )

    created = await repo.create_task(
        org_id=org_id,
        title=payload.title,
        description=payload.description,
        due_at=payload.due_at,
        assigned_to=assigned_to,
        customer_id=customer_id,
        lead_id=payload.lead_id,
        ticket_id=payload.ticket_id,
        created_by=auth.user.id,
    )
    if customer_id is not None:
        await repo.append_interaction(
            org_id=org_id,
            customer_id=customer_id,
            lead_id=payload.lead_id,
            task_id=created.id,
            interaction_type="task_created",
            summary=f"Follow-up task '{created.title}' scheduled.",
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.task.created",
        target_type="task",
        target_id=created.id,
    )
    await repo.commit()
    return _task_out(created)


@crm_router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskPatch,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    org_repo: OrgRepository = Depends(get_org_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> TaskOut:
    """Update follow-up task status, due date, or assignment."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    existing = await repo.get_task(org_id=org_id, task_id=task_id)
    if existing is None:
        raise ProblemError(
            status=404,
            title="Task not found",
            detail="Follow-up task does not exist in this organization.",
            problem_type="not-found",
        )
    if auth.role == "sales" and existing.assigned_to != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives may only update their own follow-up tasks.",
            problem_type="forbidden",
        )
    fields = payload.model_dump(exclude_unset=True)
    if "assigned_to" in fields and auth.role == "sales" and fields["assigned_to"] != auth.user.id:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Sales representatives cannot reassign tasks to other users.",
            problem_type="forbidden",
        )
    if "assigned_to" in fields and fields["assigned_to"] is not None:
        await _validate_org_member(
            org_repo, org_id=org_id, user_id=fields["assigned_to"], field="assigned_to"
        )
    updated = await repo.update_task(org_id=org_id, task_id=task_id, fields=fields)
    if updated is None:
        raise ProblemError(
            status=404,
            title="Task not found",
            detail="Follow-up task does not exist in this organization.",
            problem_type="not-found",
        )
    if updated.customer_id is not None and fields.get("status") == "completed":
        await repo.append_interaction(
            org_id=org_id,
            customer_id=updated.customer_id,
            lead_id=updated.lead_id,
            task_id=updated.id,
            interaction_type="task_completed",
            summary=f"Follow-up task '{updated.title}' completed.",
            actor_user_id=auth.user.id,
        )
    await _write_audit(
        audit_repo,
        settings=settings,
        request=request,
        auth=auth,
        org_id=org_id,
        action="crm.task.updated",
        target_type="task",
        target_id=updated.id,
        diff={"fields": sorted(fields.keys())},
    )
    await repo.commit()
    return _task_out(updated)


@crm_router.get("/tags", response_model=list[TagOut])
async def list_tags(
    auth: AuthenticatedSession = Depends(require_permission("crm:read")),
    repo: CrmRepository = Depends(get_crm_repository),
) -> list[TagOut]:
    """List tags defined in the active organization."""
    return [_tag_out(t) for t in await repo.list_tags(org_id=_require_org_id(auth))]


@crm_router.post(
    "/tags",
    response_model=TagOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_tag(
    payload: TagIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
) -> TagOut:
    """Create or return an existing organization tag."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    created_tag = await repo.create_tag(
        org_id=_require_org_id(auth), name=payload.name, color=payload.color
    )
    await repo.commit()
    return _tag_out(created_tag)


@crm_router.post("/tags/attach", status_code=status.HTTP_204_NO_CONTENT)
async def attach_tag(
    payload: TagAttachIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("crm:write")),
    settings: Settings = Depends(get_app_settings),
    repo: CrmRepository = Depends(get_crm_repository),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
) -> None:
    """Attach a tag to a customer, lead, or conversation."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_org_id(auth)
    org_tags = await repo.list_tags(org_id=org_id)
    if not any(t.id == payload.tag_id for t in org_tags):
        raise ProblemError(
            status=404,
            title="Tag not found",
            detail="Referenced tag does not exist in this organization.",
            problem_type="not-found",
        )
    if payload.entity_type == "customer":
        cust = await repo.get_customer(org_id=org_id, customer_id=payload.entity_id)
        if cust is None:
            raise ProblemError(
                status=404,
                title="Customer not found",
                detail="Referenced customer does not exist in this organization.",
                problem_type="not-found",
            )
        if auth.role == "sales" and cust.owner_user_id != auth.user.id:
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Sales representatives may only tag their own customers.",
                problem_type="forbidden",
            )
    elif payload.entity_type == "lead":
        lead = await repo.get_lead(org_id=org_id, lead_id=payload.entity_id)
        if lead is None:
            raise ProblemError(
                status=404,
                title="Lead not found",
                detail="Referenced lead does not exist in this organization.",
                problem_type="not-found",
            )
        if auth.role == "sales" and lead.assigned_to != auth.user.id:
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Sales representatives may only tag their own leads.",
                problem_type="forbidden",
            )
    elif payload.entity_type == "conversation":
        conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=payload.entity_id)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Referenced conversation does not exist in this organization.",
                problem_type="not-found",
            )
        if not can(auth, "conv:read_all") and not can(auth, "conv:write", conv):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Missing resource permission to tag this conversation.",
                problem_type="forbidden",
            )
    await repo.attach_tag(
        org_id=org_id,
        tag_id=payload.tag_id,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
    )
    await repo.commit()
