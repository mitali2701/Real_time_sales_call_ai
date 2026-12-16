"""Add global oauth_identities table for verified GitHub OAuth sign-in and linking.

Revision ID: 0023_github_oauth_identities
Revises: 0022_audit_fk_indexes_hardening
Create Date: 2026-12-16 00:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_github_oauth_identities"
down_revision: str | None = "0022_audit_fk_indexes_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create oauth_identities table and grant convora_app CRUD privileges."""
    op.create_table(
        "oauth_identities",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_user_id", sa.String(length=128), nullable=False),
        sa.Column(
            "provider_login",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("verified_email", sa.String(length=320), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("provider IN ('github')", name="ck_oauth_identities_provider_valid"),
        sa.CheckConstraint(
            "verified_email = lower(verified_email)",
            name="ck_oauth_identities_email_lowercase",
        ),
        sa.UniqueConstraint(
            "provider",
            "provider_user_id",
            name="uq_oauth_identities_provider_subject",
        ),
        sa.UniqueConstraint(
            "user_id",
            "provider",
            name="uq_oauth_identities_user_provider",
        ),
    )
    op.create_index(
        "ix_oauth_identities_user_id",
        "oauth_identities",
        ["user_id"],
        if_not_exists=True,
    )
    op.create_table(
        "oauth_states",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("cookie_hash", sa.String(length=128), nullable=False),
        sa.Column("state_hash", sa.String(length=128), nullable=False),
        sa.Column("code_verifier", sa.String(length=128), nullable=False),
        sa.Column("next_path", sa.String(length=512), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column(
            "link_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("mode IN ('login', 'link')", name="ck_oauth_states_mode_valid"),
        sa.UniqueConstraint("cookie_hash", name="uq_oauth_states_cookie_hash"),
    )
    op.create_index(
        "ix_oauth_states_expires_at",
        "oauth_states",
        ["expires_at"],
        if_not_exists=True,
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE oauth_identities TO convora_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE oauth_states TO convora_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    """Drop oauth_states and oauth_identities cleanly."""
    op.drop_index("ix_oauth_states_expires_at", table_name="oauth_states", if_exists=True)
    op.drop_table("oauth_states")
    op.drop_index("ix_oauth_identities_user_id", table_name="oauth_identities", if_exists=True)
    op.drop_table("oauth_identities")
