"""Create tenant-isolated conversation_participants table with FORCE RLS (CNV-030).

Revision ID: 0018_conv_participants
Revises: 0017_conversation_analysis
Create Date: 2026-04-18 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018_conv_participants"
down_revision = "0017_conversation_analysis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_participants",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("speaker_label", sa.String(length=64), nullable=False),
        sa.Column(
            "role",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'unknown'"),
        ),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column(
            "is_user_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("mapped_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("mapped_customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_participants")),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversation_participants_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            name="fk_conversation_participants_org_conv",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["mapped_user_id"],
            ["users.id"],
            name=op.f("fk_conversation_participants_mapped_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "org_id",
            "conversation_id",
            "speaker_label",
            name="uq_conversation_participants_org_conv_label",
        ),
        sa.CheckConstraint(
            "role IN ('salesperson', 'customer', 'unknown')",
            name=op.f("ck_conversation_participants_conversation_participants_role_valid"),
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name=op.f("ck_conversation_participants_conversation_participants_confidence_range"),
        ),
    )
    op.create_index(
        "ix_conversation_participants_org_conv",
        "conversation_participants",
        ["org_id", "conversation_id"],
        unique=False,
    )

    op.execute("ALTER TABLE conversation_participants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_participants FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversation_participants")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON conversation_participants
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE
                ON TABLE conversation_participants TO convora_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversation_participants")
    op.drop_index("ix_conversation_participants_org_conv", table_name="conversation_participants")
    op.drop_table("conversation_participants")
