"""Pydantic v2 request and response schemas for CNV-009 auth endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    """Base schema rejecting unexpected client fields (Blueprint Section 15.2 B-15)."""

    model_config = ConfigDict(extra="forbid")


class RegisterIn(_StrictModel):
    """Owner & organization registration payload."""

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)
    organization_name: str = Field(min_length=2, max_length=200)
    industry: str = Field(default="general", min_length=2, max_length=100)


class ResendVerificationIn(_StrictModel):
    """Non-enumerating verification email resend payload."""

    email: str = Field(min_length=3, max_length=320)


class MessageOut(_StrictModel):
    """Generic non-enumerating acknowledgment returned by registration."""

    message: str


class LoginIn(_StrictModel):
    """Email and password credentials for session authentication."""

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class PasswordResetRequestIn(_StrictModel):
    """Password reset request payload (never reveals whether email exists)."""

    email: str = Field(min_length=3, max_length=320)


class PasswordResetConfirmIn(_StrictModel):
    """Password reset confirmation payload requiring single-use token and strong password."""

    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)


class SessionOut(_StrictModel):
    """Authenticated session summary delivered alongside the HttpOnly session cookie."""

    user_id: uuid.UUID
    email: str
    active_org_id: uuid.UUID | None
    role: str | None
    csrf_token: str
    expires_at: datetime
    mfa_required: bool = False
    mfa_verified: bool = False


class MeOut(_StrictModel):
    """Current authenticated user, role, active organization, and CSRF token."""

    user_id: uuid.UUID
    email: str
    active_org_id: uuid.UUID | None
    role: str | None
    csrf_token: str
    email_verified_at: datetime
    expires_at: datetime
    mfa_enabled: bool = False
    mfa_verified: bool = False


class PasswordChangeIn(_StrictModel):
    """Authenticated user password change request (invalidates existing sessions)."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class MeExportMembershipOut(_StrictModel):
    """Organization membership summary returned inside self-service data export."""

    org_id: uuid.UUID
    organization_name: str
    industry: str
    role: str
    membership_status: str


class MeExportOut(_StrictModel):
    """GDPR personal account export (never exposes hashes, tokens, or MFA secrets)."""

    exported_at: datetime
    user_id: uuid.UUID
    email: str
    email_verified_at: datetime | None
    mfa_enabled: bool
    active_org_id: uuid.UUID | None
    active_role: str | None
    memberships: list[MeExportMembershipOut]
