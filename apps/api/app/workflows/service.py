"""Automation workflow execution engine with replay idempotency, retries & human approvals."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.crm.repository import CrmRepository
from app.errors import ProblemError
from app.workflows.repository import (
    ApprovalRecord,
    WorkflowExecutionRecord,
    WorkflowRecord,
    WorkflowRepository,
)


@dataclass(frozen=True, slots=True)
class TriggerEventContext:
    org_id: uuid.UUID
    trigger_event: str
    idempotency_key: str
    resource_type: str
    resource_id: uuid.UUID
    actor_user_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    title: str = ""
    score: int = 50
    stage: str = "new"
    priority: str = "normal"


def _matches_conditions(wf: WorkflowRecord, event: TriggerEventContext) -> bool:
    cond = wf.condition_json or {}
    min_score = cond.get("min_score")
    if isinstance(min_score, int) and event.score < min_score:
        return False
    stages = cond.get("stages")
    if isinstance(stages, list) and stages:
        allowed_stages = {str(s).strip().lower() for s in stages if str(s).strip()}
        if event.stage.strip().lower() not in allowed_stages:
            return False
    priorities = cond.get("priorities")
    if isinstance(priorities, list) and priorities:
        allowed_pri = {str(p).strip().lower() for p in priorities if str(p).strip()}
        if event.priority.strip().lower() not in allowed_pri:
            return False
    return True


class WorkflowEngineService:
    """Executes declarative workflows with replay idempotency, retries & approval gating."""

    def __init__(
        self,
        *,
        wf_repo: WorkflowRepository,
        crm_repo: CrmRepository,
        pre_action_hook: Callable[[WorkflowRecord, int], Awaitable[None]] | None = None,
    ) -> None:
        self._wf = wf_repo
        self._crm = crm_repo
        self._pre_action_hook = pre_action_hook

    async def dispatch_event(
        self, event: TriggerEventContext
    ) -> tuple[list[WorkflowExecutionRecord], int, int]:
        """Evaluate matching enabled workflows, executing at most once per idempotency key."""
        workflows = await self._wf.list_workflows(
            org_id=event.org_id,
            trigger_event=event.trigger_event,
            enabled_only=True,
        )
        now = datetime.now(UTC)
        results: list[WorkflowExecutionRecord] = []
        replayed = 0
        executed = 0

        for wf in workflows:
            if not _matches_conditions(wf, event):
                continue

            exec_rec, is_new = await self._wf.claim_or_get_execution(
                org_id=event.org_id,
                workflow_id=wf.id,
                trigger_event=event.trigger_event,
                idempotency_key=event.idempotency_key,
                max_attempts=wf.retry_max,
                context_json={
                    "resource_type": event.resource_type,
                    "resource_id": str(event.resource_id),
                    "stage": event.stage,
                    "score": event.score,
                    "priority": event.priority,
                },
                now=now,
            )
            max_attempts = max(1, wf.retry_max)
            if not is_new and (
                exec_rec.status in {"succeeded", "awaiting_approval"}
                or (exec_rec.status == "failed" and exec_rec.attempts >= max_attempts)
            ):
                results.append(exec_rec)
                replayed += 1
                continue

            final_rec = await self._run_with_retries(wf=wf, exec_rec=exec_rec, event=event)
            results.append(final_rec)
            executed += 1

        return results, replayed, executed

    async def _run_with_retries(
        self,
        *,
        wf: WorkflowRecord,
        exec_rec: WorkflowExecutionRecord,
        event: TriggerEventContext,
    ) -> WorkflowExecutionRecord:
        attempts = exec_rec.attempts
        last_err = exec_rec.last_error
        max_attempts = max(1, wf.retry_max)
        while attempts < max_attempts:
            attempts += 1
            try:
                async with self._wf.attempt_savepoint():
                    if self._pre_action_hook is not None:
                        await self._pre_action_hook(wf, attempts)
                    awaiting_approval, outcomes = await self._execute_actions(
                        wf=wf, exec_rec=exec_rec, event=event
                    )
                status = "awaiting_approval" if awaiting_approval else "succeeded"
                updated = await self._wf.finish_execution(
                    org_id=event.org_id,
                    execution_id=exec_rec.id,
                    status=status,
                    attempts=attempts,
                    last_error="",
                    result_json={"actions": outcomes},
                    now=datetime.now(UTC),
                )
                return updated or exec_rec
            except Exception as exc:
                last_err = str(exc) or exc.__class__.__name__

        failed = await self._wf.finish_execution(
            org_id=event.org_id,
            execution_id=exec_rec.id,
            status="failed",
            attempts=attempts,
            last_error=last_err,
            result_json={"error": last_err[:240]},
            now=datetime.now(UTC),
        )
        return failed or exec_rec

    async def _execute_actions(
        self,
        *,
        wf: WorkflowRecord,
        exec_rec: WorkflowExecutionRecord,
        event: TriggerEventContext,
    ) -> tuple[bool, list[dict[str, Any]]]:
        awaiting_approval = False
        outcomes: list[dict[str, Any]] = []
        now = datetime.now(UTC)

        for action in wf.actions_json:
            action_type = str(action.get("type") or "")
            if action_type == "create_follow_up_task":
                due_hours = int(action.get("due_in_hours") or 24)
                title_tpl = str(action.get("title_template") or "").strip()
                title = (
                    title_tpl.replace("{title}", event.title or "Item")
                    if title_tpl
                    else f"Follow up: {event.title or event.resource_id}"
                )[:200]
                desc = str(
                    action.get("description_template") or f"Created by workflow '{wf.name}'."
                )
                task = await self._crm.create_task(
                    org_id=event.org_id,
                    title=title,
                    description=desc,
                    due_at=now + timedelta(hours=max(1, min(due_hours, 720))),
                    assigned_to=event.assigned_to or event.actor_user_id,
                    customer_id=event.customer_id,
                    lead_id=event.resource_id if event.resource_type == "lead" else None,
                    ticket_id=event.resource_id if event.resource_type == "ticket" else None,
                    created_by=event.actor_user_id,
                )
                outcomes.append({"type": action_type, "task_id": str(task.id)})
            elif action_type == "notify_assignee":
                title_tpl = str(action.get("title_template") or "").strip()
                notif_title = (
                    title_tpl.replace("{title}", event.title or "Event")
                    if title_tpl
                    else f"[{event.trigger_event}] {event.title or event.resource_id}"
                )[:200]
                notif = await self._wf.create_notification(
                    org_id=event.org_id,
                    user_id=event.assigned_to or event.actor_user_id,
                    title=notif_title,
                    body=str(
                        action.get("description_template")
                        or f"Workflow '{wf.name}' triggered on {event.resource_type}."
                    ),
                    kind="workflow",
                    resource_type=event.resource_type,
                    resource_id=event.resource_id,
                    now=now,
                )
                outcomes.append({"type": action_type, "notification_id": str(notif.id)})
            elif action_type == "request_status_approval":
                target_stage = str(action.get("target_stage") or "won")
                approval_action = str(action.get("approval_action") or "lead_status_change")
                approval = await self._wf.create_approval(
                    org_id=event.org_id,
                    execution_id=exec_rec.id,
                    action_type=approval_action,
                    target_type=event.resource_type,
                    target_id=event.resource_id,
                    requested_by="workflow",
                    requested_by_user_id=event.actor_user_id,
                    payload_json={
                        "workflow_id": str(wf.id),
                        "workflow_name": wf.name,
                        "target_stage": target_stage,
                        "title": event.title,
                    },
                    now=now,
                )
                awaiting_approval = True
                outcomes.append({"type": action_type, "approval_id": str(approval.id)})
            else:
                raise ValueError(f"Unsupported workflow action '{action_type}'.")

        return awaiting_approval, outcomes

    async def decide_approval(
        self,
        *,
        org_id: uuid.UUID,
        approval_id: uuid.UUID,
        decision: str,
        reason: str,
        actor_user_id: uuid.UUID,
        is_ai_caller: bool = False,
        allowed_lead_stages: list[str] | None = None,
    ) -> ApprovalRecord:
        """Apply human approve/reject decision cleanly; AI callers are strictly forbidden."""
        if is_ai_caller:
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="Automated or AI actors cannot approve sensitive actions.",
                problem_type="auth/forbidden",
            )
        existing = await self._wf.get_approval(org_id=org_id, approval_id=approval_id)
        if existing is None:
            raise ProblemError(
                status=404,
                title="Approval not found",
                detail="Approval request not found in active organization.",
                problem_type="not-found",
            )
        if existing.status != "pending":
            raise ProblemError(
                status=409,
                title="Already decided",
                detail=f"Approval request has already been marked '{existing.status}'.",
                problem_type="conflict",
            )

        new_status = "approved" if decision == "approve" else "rejected"
        now = datetime.now(UTC)
        decided = await self._wf.decide_approval(
            org_id=org_id,
            approval_id=approval_id,
            status=new_status,
            decided_by=actor_user_id,
            reason=reason,
            now=now,
        )
        if decided is None:
            raise ProblemError(
                status=409,
                title="Already decided",
                detail="Approval decision conflict.",
                problem_type="conflict",
            )

        if new_status == "approved":
            if (
                decided.action_type == "lead_status_change"
                and decided.target_type == "lead"
                and decided.target_id is not None
            ):
                target_stage = str(decided.payload_json.get("target_stage") or "").strip()
                if target_stage:
                    if allowed_lead_stages:
                        matched = next(
                            (s for s in allowed_lead_stages if s.lower() == target_stage.lower()),
                            None,
                        )
                        if matched is None:
                            raise ProblemError(
                                status=422,
                                title="Invalid target stage",
                                detail=(
                                    f"Target stage '{target_stage}' is not valid for this "
                                    f"organization ({', '.join(allowed_lead_stages)})."
                                ),
                                problem_type="validation-error",
                            )
                        target_stage = matched
                    await self._crm.update_lead(
                        org_id=org_id,
                        lead_id=decided.target_id,
                        fields={"stage": target_stage},
                    )
            if decided.execution_id is not None:
                await self._wf.finish_execution(
                    org_id=org_id,
                    execution_id=decided.execution_id,
                    status="succeeded",
                    attempts=1,
                    last_error="",
                    result_json={"approved_by": str(actor_user_id), "approval_id": str(decided.id)},
                    now=now,
                )
        elif decided.execution_id is not None:
            await self._wf.finish_execution(
                org_id=org_id,
                execution_id=decided.execution_id,
                status="failed",
                attempts=1,
                last_error="Rejected by human reviewer",
                result_json={"rejected_by": str(actor_user_id), "approval_id": str(decided.id)},
                now=now,
            )

        return decided
