"""Pydantic schemas for CNV-042 automation workflows, executions, approvals & notifications."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

WorkflowTrigger = Literal["lead.created", "ticket.escalated"]
WorkflowActionType = Literal[
    "create_follow_up_task",
    "notify_assignee",
    "request_status_approval",
]
ApprovalActionType = Literal[
    "lead_status_change",
    "ticket_escalate",
    "outbound_message",
    "data_export",
    "record_delete",
]
ExecutionStatus = Literal["pending", "succeeded", "failed", "awaiting_approval"]
ApprovalStatus = Literal["pending", "approved", "rejected"]
ApprovalDecisionChoice = Literal["approve", "reject"]


class _StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkflowActionSpec(_StrictSchema):
    """Single declarative workflow action specification."""

    type: WorkflowActionType
    title_template: str = Field(default="", max_length=160)
    description_template: str = Field(default="", max_length=500)
    due_in_hours: int = Field(default=24, ge=1, le=720)
    target_stage: str = Field(default="won", max_length=64)
    approval_action: ApprovalActionType = "lead_status_change"


class WorkflowConditionSpec(_StrictSchema):
    """Optional trigger filter conditions."""

    min_score: int | None = Field(default=None, ge=0, le=100)
    stages: list[str] = Field(default_factory=list, max_length=20)
    priorities: list[str] = Field(default_factory=list, max_length=10)


class WorkflowIn(_StrictSchema):
    """Create a declarative tenant automation rule (no executable code)."""

    name: str = Field(min_length=2, max_length=200)
    trigger_event: WorkflowTrigger
    conditions: WorkflowConditionSpec = Field(default_factory=WorkflowConditionSpec)
    actions: list[WorkflowActionSpec] = Field(min_length=1, max_length=5)
    is_enabled: bool = True
    retry_max: int = Field(default=3, ge=1, le=10)


class WorkflowPatch(_StrictSchema):
    """Enable/disable or tune retry/actions for an existing workflow."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    is_enabled: bool | None = None
    retry_max: int | None = Field(default=None, ge=1, le=10)
    conditions: WorkflowConditionSpec | None = None
    actions: list[WorkflowActionSpec] | None = Field(default=None, min_length=1, max_length=5)


class WorkflowOut(_StrictSchema):
    """Public workflow rule projection."""

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    trigger_event: WorkflowTrigger
    conditions: dict[str, Any]
    actions: list[dict[str, Any]]
    is_enabled: bool
    retry_max: int
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class WorkflowExecutionOut(_StrictSchema):
    """Workflow execution record with attempts and idempotency key."""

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


class WorkflowDispatchIn(_StrictSchema):
    """Explicit event dispatch / replay payload for automation workflows."""

    trigger_event: WorkflowTrigger
    idempotency_key: str = Field(min_length=4, max_length=160)
    resource_type: Literal["lead", "ticket"] = "lead"
    resource_id: uuid.UUID
    customer_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    title: str = Field(default="", max_length=200)
    score: int = Field(default=50, ge=0, le=100)
    stage: str = Field(default="new", max_length=64)
    priority: str = Field(default="normal", max_length=16)


class WorkflowDispatchOut(_StrictSchema):
    """Result summary after dispatching/replaying an automation trigger event."""

    executions: list[WorkflowExecutionOut]
    replayed_count: int
    executed_count: int


class ApprovalOut(_StrictSchema):
    """Human-in-the-loop approval task."""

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


class ApprovalDecisionIn(_StrictSchema):
    """Human approval/rejection decision payload."""

    decision: ApprovalDecisionChoice
    reason: str = Field(default="", max_length=500)


class NotificationOut(_StrictSchema):
    """In-app notification entry generated for an org user."""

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
