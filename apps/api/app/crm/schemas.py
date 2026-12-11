"""Pydantic request and response schemas for CRM endpoints (CNV-033)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TagOut(BaseModel):
    """Tag representation."""

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    color: str
    created_at: datetime


class TagIn(_StrictModel):
    """Create tag request."""

    name: str = Field(..., min_length=1, max_length=64)
    color: str = Field(default="slate", min_length=1, max_length=24)


class TagAttachIn(_StrictModel):
    """Attach or detach a tag on a CRM or conversation entity."""

    tag_id: uuid.UUID
    entity_type: Literal["customer", "lead", "conversation"]
    entity_id: uuid.UUID


class CustomerIn(_StrictModel):
    """Create customer request with contact normalization."""

    full_name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=64)
    source: str = Field(default="manual", min_length=1, max_length=64)
    owner_user_id: uuid.UUID | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class CustomerPatch(_StrictModel):
    """Update customer profile request."""

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=64)
    source: str | None = Field(default=None, min_length=1, max_length=64)
    owner_user_id: uuid.UUID | None = None
    preferences: dict[str, Any] | None = None

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str | None) -> str | None:
        return value.strip().lower() if value is not None else None


class CustomerOut(BaseModel):
    """Customer summary projection."""

    id: uuid.UUID
    org_id: uuid.UUID
    full_name: str
    email: str
    phone: str
    source: str
    owner_user_id: uuid.UUID | None
    preferences: dict[str, Any]
    tags: list[TagOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class InteractionOut(BaseModel):
    """Customer activity timeline entry."""

    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID
    lead_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    ticket_id: uuid.UUID | None
    task_id: uuid.UUID | None
    interaction_type: str
    summary: str
    actor_user_id: uuid.UUID | None
    created_at: datetime


class LeadOut(BaseModel):
    """CRM lead representation."""

    id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str | None = None
    title: str
    stage: str
    score: int
    source: str
    assigned_to: uuid.UUID | None
    interested_product_ids: list[str]
    created_from_conversation: uuid.UUID | None
    idempotency_key: str | None
    notes: str
    tags: list[TagOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TaskOut(BaseModel):
    """CRM follow-up task representation."""

    id: uuid.UUID
    org_id: uuid.UUID
    title: str
    description: str
    status: Literal["open", "in_progress", "completed", "cancelled"]
    due_at: datetime | None
    assigned_to: uuid.UUID | None
    customer_id: uuid.UUID | None
    lead_id: uuid.UUID | None
    ticket_id: uuid.UUID | None
    created_by: uuid.UUID | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CustomerDetailOut(BaseModel):
    """Full customer profile with timeline, leads, and follow-up tasks."""

    customer: CustomerOut
    timeline: list[InteractionOut]
    leads: list[LeadOut]
    tasks: list[TaskOut]


class LeadIn(_StrictModel):
    """Create lead request (supports idempotency and AI confirmation gate)."""

    customer_id: uuid.UUID
    title: str = Field(..., min_length=1, max_length=200)
    stage: str | None = Field(default=None, min_length=1, max_length=64)
    score: int = Field(default=50, ge=0, le=100)
    source: str = Field(default="manual", min_length=1, max_length=64)
    assigned_to: uuid.UUID | None = None
    interested_product_ids: list[str] = Field(default_factory=list)
    created_from_conversation: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    confirmed: bool = False
    notes: str = Field(default="", max_length=2000)


class LeadPatch(_StrictModel):
    """Update lead stage, score, assignment, or notes."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    stage: str | None = Field(default=None, min_length=1, max_length=64)
    score: int | None = Field(default=None, ge=0, le=100)
    assigned_to: uuid.UUID | None = None
    interested_product_ids: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class TaskIn(_StrictModel):
    """Create follow-up task request."""

    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    due_at: datetime | None = None
    assigned_to: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    ticket_id: uuid.UUID | None = None


class TaskPatch(_StrictModel):
    """Update follow-up task status, due date, or assignee."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: Literal["open", "in_progress", "completed", "cancelled"] | None = None
    due_at: datetime | None = None
    assigned_to: uuid.UUID | None = None
