"""Add single-use email_tokens table and narrow auth RLS lookup/audit helpers.

Revision ID: 0002_auth_email_tokens
Revises: 0001_core_foundation
Create Date: 2026-12-06 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_auth_email_tokens"
down_revision: str | Sequence[str] | None = "0001_core_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create email_tokens table, indexes, convora_app grants, and SECURITY DEFINER helpers."""
    op.create_table(
        "email_tokens",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('verify_email', 'password_reset')",
            name=op.f("ck_email_tokens_purpose_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_email_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_email_tokens_token_hash")),
    )
    op.create_index("ix_email_tokens_expires_at", "email_tokens", ["expires_at"], unique=False)
    op.create_index("ix_email_tokens_user_id", "email_tokens", ["user_id"], unique=False)

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE email_tokens TO convora_app")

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
    op.execute("REVOKE ALL ON FUNCTION convora_resolve_user_default_org(uuid) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION convora_resolve_user_default_org(uuid) TO convora_app"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_record_global_audit(
            p_actor_user_id uuid,
            p_action varchar,
            p_target_type varchar,
            p_target_id varchar,
            p_result varchar,
            p_request_id varchar,
            p_ip_hash varchar,
            p_diff_summary jsonb
        )
        RETURNS void
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            INSERT INTO audit_logs (
                org_id,
                actor_user_id,
                action,
                target_type,
                target_id,
                result,
                request_id,
                ip_hash,
                diff_summary
            )
            VALUES (
                NULL,
                p_actor_user_id,
                p_action,
                p_target_type,
                p_target_id,
                p_result,
                p_request_id,
                p_ip_hash,
                COALESCE(p_diff_summary, '{}'::jsonb)
            );
        $$;
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION convora_record_global_audit("
        "uuid, varchar, varchar, varchar, varchar, varchar, varchar, jsonb) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION convora_record_global_audit("
        "uuid, varchar, varchar, varchar, varchar, varchar, varchar, jsonb) TO convora_app"
    )


def downgrade() -> None:
    """Drop auth helper functions, email_tokens grants, indexes, and table."""
    op.execute(
        "DROP FUNCTION IF EXISTS convora_record_global_audit("
        "uuid, varchar, varchar, varchar, varchar, varchar, varchar, jsonb)"
    )
    op.execute("DROP FUNCTION IF EXISTS convora_resolve_user_default_org(uuid)")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE email_tokens FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_email_tokens_user_id", table_name="email_tokens")
    op.drop_index("ix_email_tokens_expires_at", table_name="email_tokens")
    op.drop_table("email_tokens")
