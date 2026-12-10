"""Create tenant-isolated conversation_analysis table with FORCE RLS (CNV-028).

Revision ID: 0017_conversation_analysis
Revises: 0016_conversation_segments
Create Date: 2026-04-18 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017_conversation_analysis"
down_revision = "0016_conversation_segments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_analysis",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "schema_version",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'1'"),
        ),
        sa.Column("intent", sa.String(length=64), nullable=False),
        sa.Column("sentiment_label", sa.String(length=16), nullable=False),
        sa.Column("sentiment_score", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "entities_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "requirements_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "objections_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("summary", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "analysis_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "provenance_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "model_name",
            sa.String(length=120),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "model_digest",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "fallback_tier",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'fallback'"),
        ),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_analysis")),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversation_analysis_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            name="fk_conversation_analysis_org_conv",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "org_id",
            "conversation_id",
            name="uq_conversation_analysis_org_conv",
        ),
        sa.CheckConstraint(
            "sentiment_label IN ('positive', 'neutral', 'negative')",
            name=op.f("ck_conversation_analysis_conversation_analysis_sentiment_valid"),
        ),
        sa.CheckConstraint(
            "sentiment_score >= 0 AND sentiment_score <= 1",
            name=op.f("ck_conversation_analysis_conversation_analysis_score_range"),
        ),
        sa.CheckConstraint(
            "fallback_tier IN ('primary', 'secondary', 'fallback', 'escalation')",
            name=op.f("ck_conversation_analysis_conversation_analysis_tier_valid"),
        ),
    )
    op.create_index(
        "ix_conversation_analysis_org_conv",
        "conversation_analysis",
        ["org_id", "conversation_id"],
        unique=False,
    )

    op.execute("ALTER TABLE conversation_analysis ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_analysis FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversation_analysis")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON conversation_analysis
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE conversation_analysis TO convora_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversation_analysis")
    op.drop_index("ix_conversation_analysis_org_conv", table_name="conversation_analysis")
    op.drop_table("conversation_analysis")
