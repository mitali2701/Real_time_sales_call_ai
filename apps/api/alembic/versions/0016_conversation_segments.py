"""Create tenant-isolated conversation_segments table with FORCE RLS (CNV-026).

Revision ID: 0016_conversation_segments
Revises: 0015_consent_conversations
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_conversation_segments"
down_revision: str | None = "0015_consent_conversations"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create conversation_segments with composite FK to conversations and FORCE RLS."""
    op.create_table(
        "conversation_segments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column(
            "speaker_label",
            sa.String(length=64),
            server_default=sa.text("'SPEAKER_00'"),
            nullable=False,
        ),
        sa.Column(
            "speaker_role",
            sa.String(length=24),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column(
            "words_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "speaker_role IN ('salesperson', 'customer', 'unknown')",
            name=op.f("ck_conversation_segments_speaker_role_valid"),
        ),
        sa.CheckConstraint(
            "segment_index >= 0",
            name=op.f("ck_conversation_segments_segment_index_non_negative"),
        ),
        sa.CheckConstraint(
            "start_ms >= 0",
            name=op.f("ck_conversation_segments_start_ms_non_negative"),
        ),
        sa.CheckConstraint(
            "end_ms >= start_ms",
            name=op.f("ck_conversation_segments_end_ms_gte_start_ms"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversation_segments_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            name="fk_conv_segments_org_conv",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_segments")),
    )
    op.create_index(
        "ix_conversation_segments_org_conv_idx",
        "conversation_segments",
        ["org_id", "conversation_id", "segment_index"],
        unique=False,
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE conversation_segments TO convora_app"
    )
    op.execute("ALTER TABLE conversation_segments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_segments FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON conversation_segments
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )


def downgrade() -> None:
    """Drop conversation_segments RLS policy and table."""
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversation_segments")
    op.execute("ALTER TABLE IF EXISTS conversation_segments DISABLE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE conversation_segments FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_conversation_segments_org_conv_idx", table_name="conversation_segments")
    op.drop_table("conversation_segments")
