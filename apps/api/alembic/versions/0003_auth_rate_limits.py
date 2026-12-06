"""Add PostgreSQL-backed rate_limit_buckets table for CNV-010 shared rate limiting.

Revision ID: 0003_auth_rate_limits
Revises: 0002_auth_email_tokens
Create Date: 2026-12-06 14:30:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_auth_rate_limits"
down_revision: str | Sequence[str] | None = "0002_auth_email_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create rate_limit_buckets table, expiry index, and convora_app table privileges."""
    op.create_table(
        "rate_limit_buckets",
        sa.Column("bucket_key", sa.String(length=128), nullable=False),
        sa.Column("policy_name", sa.String(length=64), nullable=False),
        sa.Column(
            "request_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("window_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "failure_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "failure_count >= 0",
            name=op.f("ck_rate_limit_buckets_failure_count_non_negative"),
        ),
        sa.CheckConstraint(
            "request_count >= 0",
            name=op.f("ck_rate_limit_buckets_request_count_non_negative"),
        ),
        sa.PrimaryKeyConstraint("bucket_key", name=op.f("pk_rate_limit_buckets")),
    )
    op.create_index(
        "ix_rate_limit_buckets_window_expires_at",
        "rate_limit_buckets",
        ["window_expires_at"],
        unique=False,
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE rate_limit_buckets TO convora_app")


def downgrade() -> None:
    """Revoke convora_app privileges and drop rate_limit_buckets cleanly."""
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE rate_limit_buckets FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_rate_limit_buckets_window_expires_at", table_name="rate_limit_buckets")
    op.drop_table("rate_limit_buckets")
