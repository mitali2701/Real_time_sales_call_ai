"""Create tenant-isolated branches and retention_policies tables with FORCE RLS (CNV-017).

Revision ID: 0011_branches_retention
Revises: 0010_knowledge_ingestion_jobs
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_branches_retention"
down_revision: str | None = "0010_knowledge_ingestion_jobs"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TENANT_TABLES: tuple[str, ...] = ("branches", "retention_policies")


def _enable_tenant_rls(table_name: str) -> None:
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_name} TO convora_app")
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table_name}
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )


def _disable_tenant_rls(table_name: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
    op.execute(f"ALTER TABLE IF EXISTS {table_name} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    """Create branches and retention_policies tables with constraints and FORCE RLS."""
    op.create_table(
        "branches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "city",
            sa.String(length=120),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "address",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "phone",
            sa.String(length=32),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "operating_hours",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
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
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_branches_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_branches")),
        sa.UniqueConstraint("org_id", "id", name="uq_branches_org_id_id"),
        sa.UniqueConstraint("org_id", "name", name="uq_branches_org_id_name"),
    )
    op.create_index("ix_branches_org_created", "branches", ["org_id", "created_at"], unique=False)
    _enable_tenant_rls("branches")

    op.create_table(
        "retention_policies",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "transcript_days",
            sa.Integer(),
            server_default=sa.text("365"),
            nullable=False,
        ),
        sa.Column(
            "audit_days",
            sa.Integer(),
            server_default=sa.text("730"),
            nullable=False,
        ),
        sa.Column(
            "audio_retention_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "audio_days",
            sa.Integer(),
            server_default=sa.text("30"),
            nullable=False,
        ),
        sa.Column(
            "consent_notice",
            sa.Text(),
            server_default=sa.text(
                "'This call may be transcribed to assist our team during your conversation. "
                "No audio is retained unless explicitly enabled.'"
            ),
            nullable=False,
        ),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.CheckConstraint(
            "transcript_days >= 7 AND transcript_days <= 3650",
            name=op.f("ck_retention_policies_transcript_days_bounds"),
        ),
        sa.CheckConstraint(
            "audit_days >= 30 AND audit_days <= 3650",
            name=op.f("ck_retention_policies_audit_days_bounds"),
        ),
        sa.CheckConstraint(
            "audio_days >= 1 AND audio_days <= 365",
            name=op.f("ck_retention_policies_audio_days_bounds"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_retention_policies_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_retention_policies_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_retention_policies")),
        sa.UniqueConstraint("org_id", name="uq_retention_policies_org_id"),
    )
    _enable_tenant_rls("retention_policies")

    op.execute(
        """
        INSERT INTO retention_policies (org_id)
        SELECT id FROM organizations
        ON CONFLICT (org_id) DO NOTHING
        """
    )
    op.create_foreign_key(
        "fk_kdocs_org_branch_branches",
        "knowledge_documents",
        "branches",
        ["org_id", "branch_id"],
        ["org_id", "id"],
    )
    op.create_foreign_key(
        "fk_dchunks_org_branch_branches",
        "document_chunks",
        "branches",
        ["org_id", "branch_id"],
        ["org_id", "id"],
    )


def downgrade() -> None:
    """Drop retention_policies and branches tables and FORCE RLS policies."""
    op.drop_constraint("fk_dchunks_org_branch_branches", "document_chunks", type_="foreignkey")
    op.drop_constraint("fk_kdocs_org_branch_branches", "knowledge_documents", type_="foreignkey")
    for table in reversed(_TENANT_TABLES):
        _disable_tenant_rls(table)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE retention_policies FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE branches FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("retention_policies")
    op.drop_index("ix_branches_org_created", table_name="branches")
    op.drop_table("branches")
