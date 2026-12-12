"""Pydantic schemas for support tickets and escalation (CNV-036)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TicketStatus = Literal["draft", "open", "in_progress", "resolved", "closed"]
TicketPriority = Literal["low", "normal", "high", "urgent"]
TicketSource = Literal["manual", "assistant", "conversation_handoff"]
EscalationReason = Literal[
    "customer_request",
    "low_confidence",
    "policy_question",
    "pricing_question",
    "complaint",
    "technical_issue",
    "other",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TicketIn(_StrictModel):
    """Create a ticket. Assistant-sourced escalations always start as a draft."""

    subject: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=5000)
    priority: TicketPriority = "normal"
    escalation_reason: EscalationReason = "other"
    source: TicketSource = "manual"
    assigned_to: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None


class TicketPatch(_StrictModel):
    """Update ticket status, priority, reason or assignment (drafts must be confirmed first)."""

    subject: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: Literal["open", "in_progress", "resolved", "closed"] | None = None
    priority: TicketPriority | None = None
    escalation_reason: EscalationReason | None = None
    assigned_to: uuid.UUID | None = None


class TicketConfirmIn(_StrictModel):
    """Human confirmation of an assistant-drafted ticket, optionally editing it first."""

    subject: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    priority: TicketPriority | None = None
    assigned_to: uuid.UUID | None = None


class TicketOut(BaseModel):
    """Support ticket projection. Text fields are untrusted and must render as plain text."""

    id: uuid.UUID
    org_id: uuid.UUID
    subject: str
    description: str
    status: TicketStatus
    priority: TicketPriority
    escalation_reason: str
    source: TicketSource
    assigned_to: uuid.UUID | None
    customer_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    created_by: uuid.UUID | None
    confirmed_by: uuid.UUID | None
    confirmed_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
