"""Business rules for organizations, memberships, invitations, and RBAC."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote

from app.auth.email import EmailDeliveryError, EmailSandboxRestrictedError, EmailSender
from app.auth.repository import AuditEventInput, AuthRepository, SessionRecord
from app.auth.security import (
    PasswordService,
    derive_session_csrf_token,
    generate_opaque_token,
    hash_metadata,
    hash_token,
    normalize_email,
    validate_password_policy,
)
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.permissions import ROLE_PERMISSIONS
from app.errors import ProblemError
from app.orgs.repository import (
    InvitationRecord,
    OrgMemberRecord,
    OrgRecord,
    OrgRepository,
    UserOrgMembershipRecord,
)


def _not_found(detail: str) -> ProblemError:
    return ProblemError(status=404, title="Not found", detail=detail, problem_type="not-found")


def _forbidden(detail: str) -> ProblemError:
    return ProblemError(status=403, title="Forbidden", detail=detail, problem_type="forbidden")


def _conflict(detail: str) -> ProblemError:
    return ProblemError(status=409, title="Conflict", detail=detail, problem_type="conflict")


def _bad_request(detail: str) -> ProblemError:
    return ProblemError(
        status=400,
        title="Invitation invalid",
        detail=detail,
        problem_type="invitation-invalid",
    )


class OrgService:
    """Orchestrates org lifecycle, memberships, single-use invitations, and org switching."""

    def __init__(
        self,
        *,
        settings: Settings,
        password_service: PasswordService,
        email_sender: EmailSender,
    ) -> None:
        self._settings = settings
        self._password_service = password_service
        self._email_sender = email_sender
        self._audit = AuditService(settings=settings)

    async def _record_denied_event(
        self,
        *,
        repo: OrgRepository,
        org_id: uuid.UUID | None,
        actor_user_id: uuid.UUID | None,
        target_type: str,
        target_id: str | None,
        request_id: str,
        client_ip: str | None,
        reason: str,
    ) -> None:
        await self._audit.record_security_event(
            RepositoryAuditAdapter(repo),
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="authz.denied",
            target_type=target_type,
            target_id=target_id,
            result="denied",
            request_id=request_id,
            client_ip=client_ip,
            diff_summary={"reason": reason},
            auto_commit=True,
        )

    async def create_organization(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        name: str,
        industry: str,
        request_id: str,
        client_ip: str | None,
    ) -> OrgRecord:
        """Create a new organization owned by the authenticated user."""
        cleaned_name = name.strip()
        if len(cleaned_name) < 2:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="name: must contain at least 2 non-whitespace characters",
                problem_type="validation",
            )
        cleaned_industry = industry.strip() or "general"
        if len(cleaned_industry) < 2:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="industry: must contain at least 2 non-whitespace characters",
                problem_type="validation",
            )
        now = datetime.now(UTC)
        owned_count = await repo.count_user_owned_orgs(auth.user.id)
        if owned_count >= self._settings.max_orgs_per_user:
            raise ProblemError(
                status=403,
                title="Organization quota reached",
                detail=(
                    f"You have reached the free-tier limit of {self._settings.max_orgs_per_user} "
                    "owned organizations per account."
                ),
                problem_type="org/quota-exceeded",
            )
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        org = await repo.create_organization_with_owner(
            user_id=auth.user.id,
            name=cleaned_name,
            industry=cleaned_industry,
            now=now,
        )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org.id,
                actor_user_id=auth.user.id,
                action="org.created",
                target_type="organization",
                target_id=str(org.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"name": org.name, "industry": org.industry},
            )
        )
        await repo.commit()
        return org

    async def list_accessible_organizations(
        self,
        *,
        repo: OrgRepository,
        user_id: uuid.UUID,
    ) -> list[UserOrgMembershipRecord]:
        """List organizations where the caller holds an active membership in an active org."""
        items = await repo.list_user_organizations(user_id)
        return [
            item
            for item in items
            if item.membership_status == "active" and item.status == "active"
        ]

    async def switch_organization(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        target_org_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> tuple[uuid.UUID, str, str, str, datetime]:
        """Verify membership in target_org_id and rotate session ID with new active org."""
        memberships = await repo.list_user_organizations(auth.user.id)
        match = next(
            (
                item
                for item in memberships
                if item.org_id == target_org_id
                and item.membership_status == "active"
                and item.status == "active"
            ),
            None,
        )
        if match is None:
            raise _not_found("Organization not found.")

        now = datetime.now(UTC)
        secret_key = self._settings.validated_secret_key
        ip_hash = hash_metadata(client_ip, secret_key)
        ua_hash = hash_metadata(user_agent, secret_key)
        new_sid = generate_opaque_token()
        new_csrf = derive_session_csrf_token(new_sid, secret_key)
        new_expires = now + timedelta(hours=self._settings.session_absolute_hours)

        expires_at = await repo.rotate_session_for_org_switch(
            old_session_id=auth.session.id,
            user_id=auth.user.id,
            new_org_id=match.org_id,
            new_token_hash=hash_token(new_sid),
            new_csrf_hash=hash_token(new_csrf),
            expires_at=new_expires,
            ip_hash=ip_hash,
            user_agent_hash=ua_hash,
            now=now,
            mfa_verified_at=auth.session.mfa_verified_at,
        )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=match.org_id,
                actor_user_id=auth.user.id,
                action="auth.switch_org",
                target_type="organization",
                target_id=str(match.org_id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"role": match.role},
            )
        )
        await repo.commit()
        return match.org_id, match.role, new_sid, new_csrf, expires_at

    async def get_current_organization(
        self,
        *,
        repo: OrgRepository,
        org_id: uuid.UUID,
    ) -> OrgRecord:
        """Retrieve current active organization metadata."""
        org = await repo.get_organization(org_id)
        if org is None:
            raise _not_found("Organization not found.")
        return org

    async def update_current_organization(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        name: str | None,
        industry: str | None,
        status: str | None,
        request_id: str,
        client_ip: str | None,
    ) -> OrgRecord:
        """Update organization metadata and owner-only status lifecycle."""
        if auth.active_org_id is None:
            raise _forbidden("No active organization selected.")

        cleaned_name: str | None = None
        if name is not None:
            cleaned_name = name.strip()
            if len(cleaned_name) < 2:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="name: must contain at least 2 non-whitespace characters",
                    problem_type="validation",
                )

        cleaned_industry: str | None = None
        if industry is not None:
            cleaned_industry = industry.strip()
            if len(cleaned_industry) < 2:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="industry: must contain at least 2 non-whitespace characters",
                    problem_type="validation",
                )

        if status is not None and auth.role != "owner":
            await self._record_denied_event(
                repo=repo,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                target_type="organization",
                target_id=str(auth.active_org_id),
                request_id=request_id,
                client_ip=client_ip,
                reason="owner_required_for_org_status",
            )
            raise _forbidden("Only an organization owner may change organization status.")

        if cleaned_name is None and cleaned_industry is None and status is None:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="At least one organization field must be provided.",
                problem_type="validation",
            )

        now = datetime.now(UTC)
        updated = await repo.update_organization(
            org_id=auth.active_org_id,
            name=cleaned_name,
            industry=cleaned_industry,
            status=status,
            now=now,
        )
        if updated is None:
            raise _not_found("Organization not found.")

        if status == "suspended":
            await repo.detach_org_sessions(org_id=auth.active_org_id, user_id=None, now=now)

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="org.updated",
                target_type="organization",
                target_id=str(auth.active_org_id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={
                    "name_updated": cleaned_name is not None,
                    "industry_updated": cleaned_industry is not None,
                    "status": updated.status,
                },
            )
        )
        await repo.commit()
        return updated

    async def list_members(
        self,
        *,
        repo: OrgRepository,
        org_id: uuid.UUID,
    ) -> list[OrgMemberRecord]:
        """List memberships in the caller's active organization."""
        return await repo.list_members(org_id)

    async def update_member(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        member_id: uuid.UUID,
        new_role: str | None,
        new_status: str | None,
        request_id: str,
        client_ip: str | None,
    ) -> OrgMemberRecord:
        """Update member role or status enforcing owner hierarchy and last-owner protection."""
        if auth.active_org_id is None:
            raise _forbidden("No active organization selected.")
        if new_role is None and new_status is None:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="Provide role and/or status to update.",
                problem_type="validation",
            )
        if new_role is not None and new_role not in ROLE_PERMISSIONS:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail=f"Unknown role '{new_role}'.",
                problem_type="validation",
            )

        target = await repo.get_member(org_id=auth.active_org_id, member_id=member_id)
        if target is None:
            raise _not_found("Organization member not found.")

        if auth.role != "owner" and (target.role == "owner" or new_role == "owner"):
            await self._record_denied_event(
                repo=repo,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                target_type="organization_membership",
                target_id=str(target.id),
                request_id=request_id,
                client_ip=client_ip,
                reason="owner_escalation_denied",
            )
            raise _forbidden("Only an organization owner can assign or modify the owner role.")

        will_leave_owner = (
            target.role == "owner"
            and target.status == "active"
            and ((new_role is not None and new_role != "owner") or new_status == "suspended")
        )
        if will_leave_owner:
            owner_count = await repo.count_active_owners(auth.active_org_id)
            if owner_count <= 1:
                raise _conflict("Cannot demote or disable the last active organization owner.")

        now = datetime.now(UTC)
        updated = await repo.update_member(
            org_id=auth.active_org_id,
            member_id=member_id,
            role_name=new_role,
            status=new_status,
            now=now,
        )
        if updated is None:
            raise _not_found("Organization member not found.")

        if updated.status != "active":
            await repo.detach_org_sessions(
                org_id=auth.active_org_id,
                user_id=updated.user_id,
                now=now,
            )

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="org.member.updated",
                target_type="organization_membership",
                target_id=str(updated.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={
                    "previous_role": target.role,
                    "role": updated.role,
                    "previous_status": target.status,
                    "status": updated.status,
                },
            )
        )
        await repo.commit()
        return updated

    async def remove_member(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        member_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        """Remove member from active organization while preserving the last owner."""
        if auth.active_org_id is None:
            raise _forbidden("No active organization selected.")

        target = await repo.get_member(org_id=auth.active_org_id, member_id=member_id)
        if target is None:
            raise _not_found("Organization member not found.")

        if auth.role != "owner" and target.role == "owner":
            await self._record_denied_event(
                repo=repo,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                target_type="organization_membership",
                target_id=str(target.id),
                request_id=request_id,
                client_ip=client_ip,
                reason="owner_removal_denied",
            )
            raise _forbidden("Only an organization owner can remove an owner.")

        if target.role == "owner" and target.status == "active":
            owner_count = await repo.count_active_owners(auth.active_org_id)
            if owner_count <= 1:
                raise _conflict("Cannot remove the last active organization owner.")

        now = datetime.now(UTC)
        removed = await repo.remove_member(org_id=auth.active_org_id, member_id=member_id)
        if not removed:
            raise _not_found("Organization member not found.")

        await repo.detach_org_sessions(
            org_id=auth.active_org_id,
            user_id=target.user_id,
            now=now,
        )

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="org.member.removed",
                target_type="organization_membership",
                target_id=str(target.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"removed_role": target.role},
            )
        )
        await repo.commit()

    async def list_invitations(
        self,
        *,
        repo: OrgRepository,
        org_id: uuid.UUID,
    ) -> list[InvitationRecord]:
        """List invitations scoped strictly to caller's active organization."""
        return await repo.list_invitations(org_id)

    async def create_invitation(
        self,
        *,
        repo: OrgRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        email: str,
        role_name: str,
        request_id: str,
        client_ip: str | None,
    ) -> InvitationRecord:
        """Create and email a hashed single-use expiring organization invitation."""
        inv, _ = await self.create_invitation_with_delivery(
            repo=repo,
            auth_repo=auth_repo,
            auth=auth,
            email=email,
            role_name=role_name,
            delivery_mode="email",
            request_id=request_id,
            client_ip=client_ip,
        )
        return inv

    async def create_invitation_with_delivery(
        self,
        *,
        repo: OrgRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        email: str,
        role_name: str,
        delivery_mode: Literal["email", "link"],
        request_id: str,
        client_ip: str | None,
    ) -> tuple[InvitationRecord, str | None]:
        """Create a hashed single-use invitation, emailing or returning a one-time link."""
        if auth.active_org_id is None:
            raise _forbidden("No active organization selected.")
        if role_name not in ROLE_PERMISSIONS:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail=f"Unknown role '{role_name}'.",
                problem_type="validation",
            )
        if role_name == "owner" and auth.role != "owner":
            await self._record_denied_event(
                repo=repo,
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                target_type="invitation",
                target_id=None,
                request_id=request_id,
                client_ip=client_ip,
                reason="owner_invitation_denied",
            )
            raise _forbidden("Only an organization owner may invite another owner.")

        normalized_email = normalize_email(email)
        org = await repo.get_organization(auth.active_org_id)
        if org is None or org.status != "active":
            raise _not_found("Organization not found.")

        now = datetime.now(UTC)
        # Check membership only within the caller's organization without leaking global accounts.
        existing_user = await auth_repo.get_user_by_email(normalized_email)
        if existing_user is not None:
            existing_member = await repo.get_member_by_user(
                org_id=auth.active_org_id, user_id=existing_user.id
            )
            if existing_member is not None:
                raise _conflict("User already belongs to this organization.")

        if await repo.has_pending_invitation(
            org_id=auth.active_org_id, email=normalized_email, now=now
        ):
            raise _conflict("A pending invitation already exists for this email.")

        raw_token = generate_opaque_token()
        expires_at = now + timedelta(hours=self._settings.invitation_ttl_hours)
        inv = await repo.create_invitation(
            org_id=auth.active_org_id,
            email=normalized_email,
            role_name=role_name,
            token_hash=hash_token(raw_token),
            invited_by=auth.user.id,
            expires_at=expires_at,
        )

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="org.invitation.created",
                target_type="invitation",
                target_id=str(inv.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"role": inv.role, "delivery_mode": delivery_mode},
            )
        )

        base_url = self._settings.app_base_url.rstrip("/")
        invite_url = f"{base_url}/accept-invite?token={quote(raw_token, safe='')}"
        if delivery_mode == "link":
            await repo.commit()
            return inv, invite_url

        try:
            await self._email_sender.send_invitation_email(
                to_email=inv.email,
                organization_name=org.name,
                role_name=inv.role,
                invitation_url=invite_url,
                expires_at=expires_at,
            )
        except EmailSandboxRestrictedError as exc:
            raise ProblemError(
                status=503,
                title="External invitation delivery unavailable",
                detail=(
                    "Team invitation emails are limited to approved sandbox recipients during "
                    "Free Public Beta because a custom email domain is not verified yet. "
                    "No invitation was created or sent. Use Shareable Invite Link instead."
                ),
                problem_type="email-sandbox-restricted",
            ) from exc
        except EmailDeliveryError as exc:
            raise ProblemError(
                status=503,
                title="Invitation delivery unavailable",
                detail="Unable to dispatch invitation email; please retry later.",
                problem_type="email-delivery-failed",
            ) from exc

        await repo.commit()
        return inv, None

    async def revoke_invitation(
        self,
        *,
        repo: OrgRepository,
        auth: AuthenticatedSession,
        invitation_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> InvitationRecord:
        """Revoke an active pending invitation within the caller's organization."""
        if auth.active_org_id is None:
            raise _forbidden("No active organization selected.")
        revoked = await repo.revoke_invitation(
            org_id=auth.active_org_id,
            invitation_id=invitation_id,
        )
        if revoked is None:
            raise _not_found("Pending invitation not found.")

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="org.invitation.revoked",
                target_type="invitation",
                target_id=str(revoked.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"role": revoked.role},
            )
        )
        await repo.commit()
        return revoked

    async def accept_invitation(
        self,
        *,
        repo: OrgRepository,
        auth_repo: AuthRepository,
        token: str,
        password: str | None,
        current_auth: AuthenticatedSession | None,
        request_id: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> tuple[SessionRecord, uuid.UUID, str, str, str, str]:
        """Accept a single-use invitation and issue a session scoped to the target org."""
        cleaned_token = token.strip()
        if not cleaned_token:
            raise _bad_request("Invitation link is invalid or has expired.")

        now = datetime.now(UTC)
        secret_key = self._settings.validated_secret_key
        ip_hash = hash_metadata(client_ip, secret_key)
        ua_hash = hash_metadata(user_agent, secret_key)

        inv = await repo.lookup_invitation_by_token_hash(hash_token(cleaned_token))
        if inv is None or inv.status != "pending" or inv.expires_at <= now:
            raise _bad_request("Invitation link is invalid or has expired.")

        org = await repo.get_organization(inv.org_id)
        if org is None or org.status != "active":
            raise _bad_request("Invitation link is invalid or has expired.")

        existing_user = await auth_repo.get_user_by_email(inv.email)
        if current_auth is not None and current_auth.user.email != inv.email:
            raise _forbidden("Signed-in user does not match the invited email address.")

        target_user_id: uuid.UUID
        if existing_user is None:
            if password is None:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="password: required when accepting an invitation as a new user",
                    problem_type="validation",
                )
            validate_password_policy(password)
            pw_hash = await asyncio.to_thread(self._password_service.hash_password, password)
            target_user_id = await repo.create_verified_user(
                email=inv.email,
                password_hash=pw_hash,
                now=now,
            )
        else:
            if current_auth is not None and current_auth.user.id == existing_user.id:
                target_user_id = existing_user.id
            else:
                password_valid = password is not None and await asyncio.to_thread(
                    self._password_service.verify_password,
                    existing_user.password_hash,
                    password,
                )
                if not password_valid:
                    raise ProblemError(
                        status=401,
                        title="Authentication required",
                        detail="Sign in as the invited account or provide your account password.",
                        problem_type="auth-failed",
                    )
                target_user_id = existing_user.id
            await repo.mark_user_verified_if_needed(user_id=target_user_id, now=now)

        claimed = await repo.claim_invitation_acceptance(
            org_id=inv.org_id,
            token_hash=inv.token_hash,
            user_id=target_user_id,
            role_id=inv.role_id,
            invited_by=inv.invited_by,
            now=now,
        )
        if not claimed:
            raise _bad_request("Invitation link is invalid or has expired.")

        # Mitigate session fixation on privilege/org grant.
        if current_auth is not None:
            await auth_repo.revoke_session(current_auth.session.id, now)

        mfa_enabled = await auth_repo.has_enabled_mfa(target_user_id)
        if current_auth is None and mfa_enabled:
            mfa_pending = True
            mfa_verified_at: datetime | None = None
        elif current_auth is not None:
            mfa_pending = False
            mfa_verified_at = current_auth.session.mfa_verified_at
        else:
            mfa_pending = False
            mfa_verified_at = None

        raw_sid = generate_opaque_token()
        csrf_tok = derive_session_csrf_token(raw_sid, secret_key)
        expires_at = now + timedelta(hours=self._settings.session_absolute_hours)
        sess = await auth_repo.create_session(
            token_hash=hash_token(raw_sid),
            user_id=target_user_id,
            active_org_id=inv.org_id,
            csrf_token_hash=hash_token(csrf_tok),
            now=now,
            expires_at=expires_at,
            ip_hash=ip_hash,
            user_agent_hash=ua_hash,
            mfa_pending=mfa_pending,
            mfa_verified_at=mfa_verified_at,
        )

        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=inv.org_id,
                actor_user_id=target_user_id,
                action="org.invitation.accepted",
                target_type="invitation",
                target_id=str(inv.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"role": inv.role},
            )
        )
        await repo.commit()
        return sess, inv.org_id, inv.email, inv.role, raw_sid, csrf_tok

    async def reject_invitation(
        self,
        *,
        repo: OrgRepository,
        token: str,
        current_auth: AuthenticatedSession | None,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        """Decline a pending invitation without revealing unrelated account data."""
        cleaned_token = token.strip()
        if not cleaned_token:
            raise _bad_request("Invitation link is invalid or has expired.")

        inv = await repo.lookup_invitation_by_token_hash(hash_token(cleaned_token))
        now = datetime.now(UTC)
        if inv is None or inv.status != "pending" or inv.expires_at <= now:
            raise _bad_request("Invitation link is invalid or has expired.")

        if current_auth is not None and current_auth.user.email != inv.email:
            raise _forbidden("Signed-in user does not match the invited email address.")

        claimed = await repo.claim_invitation_rejection(
            org_id=inv.org_id,
            token_hash=inv.token_hash,
            now=now,
        )
        if not claimed:
            raise _bad_request("Invitation link is invalid or has expired.")

        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=inv.org_id,
                actor_user_id=current_auth.user.id if current_auth else None,
                action="org.invitation.rejected",
                target_type="invitation",
                target_id=str(inv.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"role": inv.role},
            )
        )
        await repo.commit()
