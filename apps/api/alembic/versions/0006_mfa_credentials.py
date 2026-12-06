"""Add TOTP MFA credentials table and session MFA challenge/step-up columns.

Revision ID: 0006_mfa_credentials
Revises: 0005_tenant_rls_policies
Create Date: 2026-12-06 15:40:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_mfa_credentials"
down_revision: str | Sequence[str] | None = "0005_tenant_rls_policies"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create mfa_credentials table and add mfa_pending/mfa_verified_at columns to sessions."""
    op.create_table(
        "mfa_credentials",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("secret_ciphertext", sa.Text(), nullable=False),
        sa.Column(
            "key_id",
            sa.String(length=64),
            server_default=sa.text("'dek-v1'"),
            nullable=False,
        ),
        sa.Column(
            "recovery_code_hashes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("last_totp_step", sa.BigInteger(), nullable=True),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_mfa_credentials_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mfa_credentials")),
        sa.UniqueConstraint("user_id", name=op.f("uq_mfa_credentials_user_id")),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE mfa_credentials TO convora_app")

    op.add_column(
        "sessions",
        sa.Column("mfa_pending", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "sessions",
        sa.Column("mfa_verified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Drop session MFA columns, revokes, and mfa_credentials table safely."""
    op.drop_column("sessions", "mfa_verified_at")
    op.drop_column("sessions", "mfa_pending")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE mfa_credentials FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("mfa_credentials")
