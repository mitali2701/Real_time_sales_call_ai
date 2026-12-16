"""Pydantic v2 strict request and response schemas for organizations, memberships, and invites."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RoleName = Literal["owner", "admin", "manager", "sales", "support", "analyst", "read_only"]
MemberStatus = Literal["active", "suspended"]
OrgStatus = Literal["active", "suspended"]


class _StrictModel(BaseModel):
    """Base schema rejecting extra fields (Blueprint Section 6.2 & B-15)."""

    model_config = ConfigDict(extra="forbid")


class OrgCreateIn(_StrictModel):
    """Create a new organization owned by the authenticated user."""

    name: str = Field(min_length=2, max_length=200)
    industry: str = Field(default="general", min_length=2, max_length=100)


class OrgUpdateIn(_StrictModel):
    """Update organization profile or status."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    industry: str | None = Field(default=None, min_length=2, max_length=100)
    status: OrgStatus | None = None


class OrgSwitchIn(_StrictModel):
    """Select active organization for the authenticated session."""

    org_id: uuid.UUID


class OrgOut(_StrictModel):
    """Organization details including the caller's role in that organization."""

    id: uuid.UUID
    name: str
    industry: str
    status: str
    plan: str
    role: str | None
    created_at: datetime
    updated_at: datetime


class OrgMembershipSummaryOut(_StrictModel):
    """Organization accessible to the authenticated user."""

    id: uuid.UUID
    name: str
    industry: str
    status: str
    plan: str
    role: str
    membership_status: str
    created_at: datetime
    updated_at: datetime


class MemberOut(_StrictModel):
    """Organization member summary scoped to active organization."""

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    role: str
    status: str
    created_at: datetime
    updated_at: datetime


class MemberUpdateIn(_StrictModel):
    """Role or lifecycle status update for an existing organization member."""

    role: RoleName | None = None
    status: MemberStatus | None = None


class InvitationCreateIn(_StrictModel):
    """Create and optionally email an organization invitation (or return a one-time link)."""

    email: str = Field(min_length=3, max_length=320)
    role: RoleName
    delivery_mode: Literal["email", "link"] = "email"


class InvitationOut(_StrictModel):
    """Organization invitation record (raw token link only returned once on 'link' creation)."""

    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    role: str
    status: str
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime
    delivery_mode: str = "email"
    invite_url: str | None = None


class InvitationAcceptIn(_StrictModel):
    """Accept an invitation token (supplying password when creating a new user)."""

    token: str = Field(min_length=1, max_length=256)
    password: str | None = Field(default=None, min_length=12, max_length=128)


class InvitationRejectIn(_StrictModel):
    """Decline/reject a pending invitation token."""

    token: str = Field(min_length=1, max_length=256)


class InvitationAcceptOut(_StrictModel):
    """Outcome of accepting an organization invitation."""

    org_id: uuid.UUID
    organization_name: str
    role: str
    message: str
