"""Repository protocol and async SQLAlchemy implementation for CNV-011 orgs & RBAC."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from fastapi import Depends
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.core.db import set_tenant_context
from app.core.models import (
    Invitation,
    Organization,
    OrganizationMembership,
    Role,
    Session,
    User,
)
from app.core.tenancy import TenantScopedRepository
from app.deps import get_db_session


@dataclass(frozen=True, slots=True)
class OrgRecord:
    """Domain projection of an organization row."""

    id: uuid.UUID
    name: str
    industry: str
    status: str
    plan: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class UserOrgMembershipRecord:
    """Projection of a user's organization and membership role/status."""

    org_id: uuid.UUID
    name: str
    industry: str
    status: str
    plan: str
    role: str
    membership_status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OrgMemberRecord:
    """Projection of a member belonging to a specific organization."""

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    role: str
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InvitationRecord:
    """Projection of an organization invitation (hashed token never exposed to API callers)."""

    id: uuid.UUID
    org_id: uuid.UUID
    organization_name: str
    email: str
    role_id: uuid.UUID
    role: str
    token_hash: str
    status: str
    invited_by: uuid.UUID | None
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime


def _to_org_record(row: Organization) -> OrgRecord:
    return OrgRecord(
        id=row.id,
        name=row.name,
        industry=row.industry,
        status=row.status,
        plan=row.plan,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class OrgRepository(Protocol):
    """Storage abstraction for organizations, memberships, invitations, and switch-org."""

    async def create_organization_with_owner(
        self,
        *,
        user_id: uuid.UUID,
        name: str,
        industry: str,
        now: datetime,
    ) -> OrgRecord:
        """Create an organization and active owner membership for user_id."""

    async def list_user_organizations(self, user_id: uuid.UUID) -> list[UserOrgMembershipRecord]:
        """List all organizations where user_id holds a membership."""

    async def count_user_owned_orgs(self, user_id: uuid.UUID) -> int:
        """Count active organizations where user_id holds an active owner membership."""

    async def get_organization(self, org_id: uuid.UUID) -> OrgRecord | None:
        """Fetch an organization by primary key."""

    async def update_organization(
        self,
        *,
        org_id: uuid.UUID,
        name: str | None,
        industry: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgRecord | None:
        """Update organization metadata or status."""

    async def list_members(self, org_id: uuid.UUID) -> list[OrgMemberRecord]:
        """List all memberships scoped to org_id under tenant RLS."""

    async def get_member(
        self, *, org_id: uuid.UUID, member_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        """Fetch one membership strictly scoped to org_id."""

    async def get_member_by_user(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        """Fetch user's membership within org_id."""

    async def count_active_owners(self, org_id: uuid.UUID) -> int:
        """Count active owners in org_id for last-owner protection."""

    async def update_member(
        self,
        *,
        org_id: uuid.UUID,
        member_id: uuid.UUID,
        role_name: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgMemberRecord | None:
        """Update role and/or status of a member strictly scoped to org_id."""

    async def remove_member(self, *, org_id: uuid.UUID, member_id: uuid.UUID) -> bool:
        """Delete a membership strictly scoped to org_id."""

    async def detach_org_sessions(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        now: datetime,
    ) -> int:
        """Revoke sessions currently pinned to org_id (optionally filtered to one user)."""

    async def list_invitations(self, org_id: uuid.UUID) -> list[InvitationRecord]:
        """List invitations scoped to org_id."""

    async def get_invitation_by_id(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        """Fetch one invitation strictly within org_id."""

    async def has_pending_invitation(
        self, *, org_id: uuid.UUID, email: str, now: datetime
    ) -> bool:
        """Expire stale pending invites for (org_id, email) and report if an active one exists."""

    async def create_invitation(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        role_name: str,
        token_hash: str,
        invited_by: uuid.UUID,
        expires_at: datetime,
    ) -> InvitationRecord:
        """Create a pending hashed organization invitation."""

    async def revoke_invitation(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        """Revoke a pending invitation strictly within org_id."""

    async def lookup_invitation_by_token_hash(
        self, token_hash: str
    ) -> InvitationRecord | None:
        """Look up an invitation by token hash across RLS via SECURITY DEFINER org resolver."""

    async def claim_invitation_acceptance(
        self,
        *,
        org_id: uuid.UUID,
        token_hash: str,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        invited_by: uuid.UUID | None,
        now: datetime,
    ) -> bool:
        """Atomically consume pending invitation and activate membership in one transaction."""

    async def claim_invitation_rejection(
        self, *, org_id: uuid.UUID, token_hash: str, now: datetime
    ) -> bool:
        """Atomically reject a pending non-expired invitation."""

    async def create_verified_user(
        self, *, email: str, password_hash: str, now: datetime
    ) -> uuid.UUID:
        """Insert a pre-verified user row during invitation acceptance."""

    async def mark_user_verified_if_needed(self, *, user_id: uuid.UUID, now: datetime) -> None:
        """Set email_verified_at if user had not yet verified email before accepting invite."""

    async def rotate_session_for_org_switch(
        self,
        *,
        old_session_id: uuid.UUID,
        user_id: uuid.UUID,
        new_org_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_hash: str,
        expires_at: datetime,
        ip_hash: str | None,
        user_agent_hash: str | None,
        now: datetime,
        mfa_verified_at: datetime | None = None,
    ) -> datetime:
        """Revoke old session and create rotated session scoped to new_org_id."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Persist append-only audit row."""

    async def commit(self) -> None:
        """Commit transaction."""


class SqlOrgRepository:
    """Async SQLAlchemy repository enforcing org scoping and PostgreSQL RLS."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._auth_audit = SqlAuthRepository(session)

    def _members_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[OrganizationMembership]:
        return TenantScopedRepository[OrganizationMembership](self._session, org_id)

    def _invites_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[Invitation]:
        return TenantScopedRepository[Invitation](self._session, org_id)

    async def create_organization_with_owner(
        self,
        *,
        user_id: uuid.UUID,
        name: str,
        industry: str,
        now: datetime,
    ) -> OrgRecord:
        org = Organization(name=name, industry=industry, created_at=now, updated_at=now)
        self._session.add(org)
        await self._session.flush()

        scoped_members = self._members_repo(org.id)
        owner_role = (
            await self._session.execute(select(Role).where(Role.name == "owner"))
        ).scalar_one()
        membership = OrganizationMembership(
            org_id=org.id,
            user_id=user_id,
            role_id=owner_role.id,
            status="active",
        )
        from app.business.templates.repository import seed_default_org_settings_row

        await scoped_members.add_scoped(membership)
        await seed_default_org_settings_row(
            self._session,
            org_id=org.id,
            industry=industry,
            now=now,
        )
        return _to_org_record(org)

    async def list_user_organizations(self, user_id: uuid.UUID) -> list[UserOrgMembershipRecord]:
        rows = (
            await self._session.execute(
                text("SELECT * FROM convora_list_user_organizations(CAST(:user_id AS uuid))"),
                {"user_id": user_id},
            )
        ).all()
        return [
            UserOrgMembershipRecord(
                org_id=row.org_id,
                name=row.org_name,
                industry=row.industry,
                status=row.org_status,
                plan=row.plan,
                role=row.role_name,
                membership_status=row.membership_status,
                created_at=row.org_created_at,
                updated_at=row.org_updated_at,
            )
            for row in rows
        ]

    async def count_user_owned_orgs(self, user_id: uuid.UUID) -> int:
        """Count active organizations where user_id holds active ownership."""
        orgs = await self.list_user_organizations(user_id)
        return sum(
            1
            for item in orgs
            if item.role == "owner"
            and item.membership_status == "active"
            and item.status == "active"
        )

    async def get_organization(self, org_id: uuid.UUID) -> OrgRecord | None:
        row = (
            await self._session.execute(select(Organization).where(Organization.id == org_id))
        ).scalar_one_or_none()
        return _to_org_record(row) if row is not None else None

    async def update_organization(
        self,
        *,
        org_id: uuid.UUID,
        name: str | None,
        industry: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgRecord | None:
        await set_tenant_context(self._session, org_id)
        row = (
            await self._session.execute(select(Organization).where(Organization.id == org_id))
        ).scalar_one_or_none()
        if row is None:
            return None
        if name is not None:
            row.name = name
        if industry is not None:
            row.industry = industry
        if status is not None:
            row.status = status
        row.updated_at = now
        await self._session.flush()
        return _to_org_record(row)

    async def list_members(self, org_id: uuid.UUID) -> list[OrgMemberRecord]:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            OrganizationMembership,
            select(OrganizationMembership, User.email, Role.name)
            .join(User, User.id == OrganizationMembership.user_id)
            .join(Role, Role.id == OrganizationMembership.role_id)
            .order_by(OrganizationMembership.created_at.asc()),
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            OrgMemberRecord(
                id=m.id,
                org_id=m.org_id,
                user_id=m.user_id,
                email=email,
                role=role_name,
                status=m.status,
                created_at=m.created_at,
                updated_at=m.updated_at,
            )
            for m, email, role_name in rows
        ]

    async def get_member(
        self, *, org_id: uuid.UUID, member_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            OrganizationMembership,
            select(OrganizationMembership, User.email, Role.name)
            .join(User, User.id == OrganizationMembership.user_id)
            .join(Role, Role.id == OrganizationMembership.role_id)
            .where(OrganizationMembership.id == member_id),
        )
        row = (await self._session.execute(stmt)).one_or_none()
        if row is None:
            return None
        m, email, role_name = row
        return OrgMemberRecord(
            id=m.id,
            org_id=m.org_id,
            user_id=m.user_id,
            email=email,
            role=role_name,
            status=m.status,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_member_by_user(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrgMemberRecord | None:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            OrganizationMembership,
            select(OrganizationMembership, User.email, Role.name)
            .join(User, User.id == OrganizationMembership.user_id)
            .join(Role, Role.id == OrganizationMembership.role_id)
            .where(OrganizationMembership.user_id == user_id),
        )
        row = (await self._session.execute(stmt)).one_or_none()
        if row is None:
            return None
        m, email, role_name = row
        return OrgMemberRecord(
            id=m.id,
            org_id=m.org_id,
            user_id=m.user_id,
            email=email,
            role=role_name,
            status=m.status,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def count_active_owners(self, org_id: uuid.UUID) -> int:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            OrganizationMembership,
            select(func.count(OrganizationMembership.id))
            .join(Role, Role.id == OrganizationMembership.role_id)
            .where(
                OrganizationMembership.status == "active",
                Role.name == "owner",
            ),
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def update_member(
        self,
        *,
        org_id: uuid.UUID,
        member_id: uuid.UUID,
        role_name: str | None,
        status: str | None,
        now: datetime,
    ) -> OrgMemberRecord | None:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        row = (
            await self._session.execute(
                scoped.scope_query(
                    OrganizationMembership,
                    select(OrganizationMembership).where(OrganizationMembership.id == member_id),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        if role_name is not None:
            role_id = (
                await self._session.execute(select(Role.id).where(Role.name == role_name))
            ).scalar_one()
            row.role_id = role_id
        if status is not None:
            row.status = status
        row.updated_at = now
        await self._session.flush()
        return await self.get_member(org_id=org_id, member_id=member_id)

    async def remove_member(self, *, org_id: uuid.UUID, member_id: uuid.UUID) -> bool:
        scoped = self._members_repo(org_id)
        await scoped.ensure_rls_context()
        res = await self._session.execute(
            delete(OrganizationMembership).where(
                OrganizationMembership.org_id == scoped.org_id,
                OrganizationMembership.id == member_id,
            )
        )
        await self._session.flush()
        return int(getattr(res, "rowcount", 0) or 0) > 0

    async def detach_org_sessions(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None,
        now: datetime,
    ) -> int:
        stmt = update(Session).where(
            Session.active_org_id == org_id,
            Session.revoked_at.is_(None),
        )
        if user_id is not None:
            stmt = stmt.where(Session.user_id == user_id)
        res = await self._session.execute(stmt.values(revoked_at=now))
        await self._session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    async def list_invitations(self, org_id: uuid.UUID) -> list[InvitationRecord]:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            Invitation,
            select(Invitation, Organization.name, Role.name)
            .join(Organization, Organization.id == Invitation.org_id)
            .join(Role, Role.id == Invitation.role_id)
            .order_by(Invitation.created_at.desc()),
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            InvitationRecord(
                id=inv.id,
                org_id=inv.org_id,
                organization_name=org_name,
                email=inv.email,
                role_id=inv.role_id,
                role=role_name,
                token_hash=inv.token_hash,
                status=inv.status,
                invited_by=inv.invited_by,
                expires_at=inv.expires_at,
                accepted_at=inv.accepted_at,
                created_at=inv.created_at,
            )
            for inv, org_name, role_name in rows
        ]

    async def get_invitation_by_id(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            Invitation,
            select(Invitation, Organization.name, Role.name)
            .join(Organization, Organization.id == Invitation.org_id)
            .join(Role, Role.id == Invitation.role_id)
            .where(Invitation.id == invitation_id),
        )
        row = (await self._session.execute(stmt)).one_or_none()
        if row is None:
            return None
        inv, org_name, role_name = row
        return InvitationRecord(
            id=inv.id,
            org_id=inv.org_id,
            organization_name=org_name,
            email=inv.email,
            role_id=inv.role_id,
            role=role_name,
            token_hash=inv.token_hash,
            status=inv.status,
            invited_by=inv.invited_by,
            expires_at=inv.expires_at,
            accepted_at=inv.accepted_at,
            created_at=inv.created_at,
        )

    async def has_pending_invitation(
        self, *, org_id: uuid.UUID, email: str, now: datetime
    ) -> bool:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        # Expire stale pending invitations first so re-inviting works cleanly.
        await self._session.execute(
            update(Invitation)
            .where(
                Invitation.org_id == scoped.org_id,
                Invitation.email == email,
                Invitation.status == "pending",
                Invitation.expires_at <= now,
            )
            .values(status="revoked")
        )
        active = (
            await self._session.execute(
                scoped.scope_query(
                    Invitation,
                    select(Invitation.id).where(
                        Invitation.email == email,
                        Invitation.status == "pending",
                        Invitation.expires_at > now,
                    ),
                )
            )
        ).scalar_one_or_none()
        return active is not None

    async def create_invitation(
        self,
        *,
        org_id: uuid.UUID,
        email: str,
        role_name: str,
        token_hash: str,
        invited_by: uuid.UUID,
        expires_at: datetime,
    ) -> InvitationRecord:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        role_id = (
            await self._session.execute(select(Role.id).where(Role.name == role_name))
        ).scalar_one()
        inv = Invitation(
            org_id=org_id,
            email=email,
            role_id=role_id,
            token_hash=token_hash,
            status="pending",
            invited_by=invited_by,
            expires_at=expires_at,
        )
        await scoped.add_scoped(inv)
        created = await self.get_invitation_by_id(org_id=org_id, invitation_id=inv.id)
        if created is None:
            raise RuntimeError("Failed to reload created invitation.")
        return created

    async def revoke_invitation(
        self, *, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationRecord | None:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = (
            update(Invitation)
            .where(
                Invitation.org_id == scoped.org_id,
                Invitation.id == invitation_id,
                Invitation.status == "pending",
            )
            .values(status="revoked")
            .returning(Invitation.id)
        )
        revoked_id = (await self._session.execute(stmt)).scalar_one_or_none()
        if revoked_id is None:
            return None
        await self._session.flush()
        return await self.get_invitation_by_id(org_id=org_id, invitation_id=revoked_id)

    async def lookup_invitation_by_token_hash(
        self, token_hash: str
    ) -> InvitationRecord | None:
        org_id = (
            await self._session.execute(
                text("SELECT convora_lookup_invitation_org(CAST(:token_hash AS varchar))"),
                {"token_hash": token_hash},
            )
        ).scalar_one_or_none()
        if org_id is None:
            return None
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(
            Invitation,
            select(Invitation, Organization.name, Role.name)
            .join(Organization, Organization.id == Invitation.org_id)
            .join(Role, Role.id == Invitation.role_id)
            .where(Invitation.token_hash == token_hash),
        )
        row = (await self._session.execute(stmt)).one_or_none()
        if row is None:
            return None
        inv, org_name, role_name = row
        return InvitationRecord(
            id=inv.id,
            org_id=inv.org_id,
            organization_name=org_name,
            email=inv.email,
            role_id=inv.role_id,
            role=role_name,
            token_hash=inv.token_hash,
            status=inv.status,
            invited_by=inv.invited_by,
            expires_at=inv.expires_at,
            accepted_at=inv.accepted_at,
            created_at=inv.created_at,
        )

    async def claim_invitation_acceptance(
        self,
        *,
        org_id: uuid.UUID,
        token_hash: str,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        invited_by: uuid.UUID | None,
        now: datetime,
    ) -> bool:
        scoped_invites = self._invites_repo(org_id)
        scoped_members = self._members_repo(org_id)
        await scoped_invites.ensure_rls_context()
        claim = (
            update(Invitation)
            .where(
                Invitation.org_id == scoped_invites.org_id,
                Invitation.token_hash == token_hash,
                Invitation.status == "pending",
                Invitation.expires_at > now,
            )
            .values(status="accepted", accepted_at=now)
            .returning(Invitation.id)
        )
        claimed_id = (await self._session.execute(claim)).scalar_one_or_none()
        if claimed_id is None:
            return False

        existing = (
            await self._session.execute(
                scoped_members.scope_query(
                    OrganizationMembership,
                    select(OrganizationMembership).where(
                        OrganizationMembership.user_id == user_id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.role_id = role_id
            existing.status = "active"
            existing.updated_at = now
            await self._session.flush()
        else:
            await scoped_members.add_scoped(
                OrganizationMembership(
                    org_id=org_id,
                    user_id=user_id,
                    role_id=role_id,
                    status="active",
                    invited_by=invited_by,
                )
            )
        return True

    async def claim_invitation_rejection(
        self, *, org_id: uuid.UUID, token_hash: str, now: datetime
    ) -> bool:
        scoped = self._invites_repo(org_id)
        await scoped.ensure_rls_context()
        claim = (
            update(Invitation)
            .where(
                Invitation.org_id == scoped.org_id,
                Invitation.token_hash == token_hash,
                Invitation.status == "pending",
                Invitation.expires_at > now,
            )
            .values(status="rejected")
            .returning(Invitation.id)
        )
        return (await self._session.execute(claim)).scalar_one_or_none() is not None

    async def create_verified_user(
        self, *, email: str, password_hash: str, now: datetime
    ) -> uuid.UUID:
        user = User(email=email, password_hash=password_hash, email_verified_at=now)
        self._session.add(user)
        await self._session.flush()
        return user.id

    async def mark_user_verified_if_needed(self, *, user_id: uuid.UUID, now: datetime) -> None:
        await self._session.execute(
            update(User)
            .where(User.id == user_id, User.email_verified_at.is_(None))
            .values(email_verified_at=now)
        )

    async def rotate_session_for_org_switch(
        self,
        *,
        old_session_id: uuid.UUID,
        user_id: uuid.UUID,
        new_org_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_hash: str,
        expires_at: datetime,
        ip_hash: str | None,
        user_agent_hash: str | None,
        now: datetime,
        mfa_verified_at: datetime | None = None,
    ) -> datetime:
        await self._auth_audit.revoke_session(old_session_id, now)
        sess = await self._auth_audit.create_session(
            token_hash=new_token_hash,
            user_id=user_id,
            active_org_id=new_org_id,
            csrf_token_hash=new_csrf_hash,
            now=now,
            expires_at=expires_at,
            ip_hash=ip_hash,
            user_agent_hash=user_agent_hash,
            mfa_verified_at=mfa_verified_at,
        )
        return sess.expires_at

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._auth_audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()


def get_org_repository(
    session: AsyncSession = Depends(get_db_session),
) -> OrgRepository:
    """Provide SQL-backed OrgRepository scoped to the active DB session."""
    return SqlOrgRepository(session)
