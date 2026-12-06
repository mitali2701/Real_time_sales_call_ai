"""Add organization invitations table, partial unique pending index, and lookup helper.

Revision ID: 0004_org_invitations
Revises: 0003_auth_rate_limits
Create Date: 2026-12-06 15:10:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_org_invitations"
down_revision: str | Sequence[str] | None = "0003_auth_rate_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create invitations table, constraints, indexes, convora_app grants, and org lookup."""
    op.create_table(
        "invitations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_invitations_email_lowercase")),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'revoked', 'rejected')",
            name=op.f("ck_invitations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_invitations_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_invitations_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_invitations_role_id_roles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invitations_token_hash")),
    )
    op.create_index(
        "ix_invitations_org_created",
        "invitations",
        ["org_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_invitations_expires_at",
        "invitations",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        "uq_invitations_org_email_pending",
        "invitations",
        ["org_id", "email"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE invitations TO convora_app")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_lookup_invitation_org(p_token_hash varchar)
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT org_id
            FROM invitations
            WHERE token_hash = p_token_hash
            LIMIT 1;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION convora_lookup_invitation_org(varchar) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION convora_lookup_invitation_org(varchar) TO convora_app"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_resolve_user_default_org(p_user_id uuid)
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT m.org_id
            FROM organization_memberships m
            JOIN organizations o ON o.id = m.org_id
            WHERE m.user_id = p_user_id
              AND m.status = 'active'
              AND o.status = 'active'
            ORDER BY m.created_at ASC
            LIMIT 1;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_list_user_organizations(p_user_id uuid)
        RETURNS TABLE (
            org_id uuid,
            org_name varchar,
            industry varchar,
            org_status varchar,
            plan varchar,
            role_name varchar,
            membership_status varchar,
            org_created_at timestamptz,
            org_updated_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT
                o.id,
                o.name,
                o.industry,
                o.status,
                o.plan,
                r.name,
                m.status,
                o.created_at,
                o.updated_at
            FROM organization_memberships m
            JOIN organizations o ON o.id = m.org_id
            JOIN roles r ON r.id = m.role_id
            WHERE m.user_id = p_user_id
            ORDER BY m.created_at ASC;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION convora_list_user_organizations(uuid) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION convora_list_user_organizations(uuid) TO convora_app"
    )


def downgrade() -> None:
    """Drop invitation lookup helper, grants, indexes, and invitations table."""
    op.execute("DROP FUNCTION IF EXISTS convora_list_user_organizations(uuid)")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_resolve_user_default_org(p_user_id uuid)
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT org_id
            FROM organization_memberships
            WHERE user_id = p_user_id AND status = 'active'
            ORDER BY created_at ASC
            LIMIT 1;
        $$;
        """
    )
    op.execute("DROP FUNCTION IF EXISTS convora_lookup_invitation_org(varchar)")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE invitations FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index(
        "uq_invitations_org_email_pending",
        table_name="invitations",
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.drop_index("ix_invitations_expires_at", table_name="invitations")
    op.drop_index("ix_invitations_org_created", table_name="invitations")
    op.drop_table("invitations")
