"""Create customers, conversations, and append-only consent_records with RLS (CNV-027).

Revision ID: 0015_consent_conversations
Revises: 0014_ai_usage_quotas
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_consent_conversations"
down_revision: str | None = "0014_ai_usage_quotas"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TENANT_TABLES: tuple[str, ...] = ("customers", "conversations", "consent_records")


def _enable_tenant_rls(table_name: str, *, allow_update_delete: bool = True) -> None:
    perms = (
        "SELECT, INSERT, UPDATE, DELETE" if allow_update_delete else "SELECT, INSERT"
    )
    op.execute(f"GRANT {perms} ON TABLE {table_name} TO convora_app")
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
    """Create customers, conversations, and append-only consent_records with FORCE RLS."""
    op.create_table(
        "customers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column(
            "email",
            sa.String(length=320),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "phone",
            sa.String(length=64),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.String(length=64),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "preferences",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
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
            name=op.f("fk_customers_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_customers_owner_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customers")),
        sa.UniqueConstraint("org_id", "id", name="uq_customers_org_id_id"),
    )
    op.create_index("ix_customers_org_created", "customers", ["org_id", "created_at"])
    _enable_tenant_rls("customers")

    op.create_table(
        "conversations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("branch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "channel",
            sa.String(length=24),
            server_default=sa.text("'upload'"),
            nullable=False,
        ),
        sa.Column(
            "title",
            sa.String(length=200),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "language",
            sa.String(length=16),
            server_default=sa.text("'en'"),
            nullable=False,
        ),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'created'"),
            nullable=False,
        ),
        sa.Column("audio_file_object_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "handoff_required",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "handoff_reason",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("handoff_assignee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
            "channel IN ('upload', 'live', 'phone', 'web')",
            name=op.f("ck_conversations_channel_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('created', 'processing', 'transcribed', 'analyzed', 'failed', 'deleted')",
            name=op.f("ck_conversations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversations_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            name="fk_conversations_org_customer_customers",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "branch_id"],
            ["branches.org_id", "branches.id"],
            name="fk_conversations_org_branch_branches",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "audio_file_object_id"],
            ["file_objects.org_id", "file_objects.id"],
            name="fk_conversations_org_file_objects",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_conversations_owner_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["handoff_assignee_id"],
            ["users.id"],
            name=op.f("fk_conversations_handoff_assignee_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
        sa.UniqueConstraint("org_id", "id", name="uq_conversations_org_id_id"),
    )
    op.create_index("ix_conversations_org_created", "conversations", ["org_id", "created_at"])
    op.create_index("ix_conversations_org_expires", "conversations", ["org_id", "expires_at"])
    _enable_tenant_rls("conversations")

    op.create_table(
        "consent_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("consent_type", sa.String(length=32), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column(
            "notice_version",
            sa.String(length=32),
            server_default=sa.text("'v1'"),
            nullable=False,
        ),
        sa.Column("notice_text", sa.Text(), nullable=False),
        sa.Column("lawful_basis", sa.String(length=32), nullable=False),
        sa.Column("captured_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "consent_type IN ('recording', 'transcription', 'ai_analysis', "
            "'cloud_processing', 'follow_up')",
            name=op.f("ck_consent_records_consent_type_valid"),
        ),
        sa.CheckConstraint(
            "lawful_basis IN ('customer_affirmative', 'uploader_attestation', 'withdrawal')",
            name=op.f("ck_consent_records_lawful_basis_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_consent_records_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            name="fk_consent_records_org_conv",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            name="fk_consent_records_org_cust",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["captured_by"],
            ["users.id"],
            name=op.f("fk_consent_records_captured_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consent_records")),
    )
    op.create_index(
        "ix_consent_records_org_conv_captured",
        "consent_records",
        ["org_id", "conversation_id", "captured_at"],
    )
    _enable_tenant_rls("consent_records", allow_update_delete=False)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_reject_consent_update()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'consent_records is append-only; insert a new withdrawal row instead.'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_consent_records_append_only_update
            BEFORE UPDATE ON consent_records
            FOR EACH ROW
            EXECUTE FUNCTION convora_reject_consent_update()
        """
    )


def downgrade() -> None:
    """Drop consent_records, conversations, customers, and triggers."""
    op.execute("DROP TRIGGER IF EXISTS trg_consent_records_append_only_update ON consent_records")
    op.execute("DROP FUNCTION IF EXISTS convora_reject_consent_update()")
    for table in reversed(_TENANT_TABLES):
        _disable_tenant_rls(table)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE consent_records FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE conversations FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE customers FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_consent_records_org_conv_captured", table_name="consent_records")
    op.drop_table("consent_records")
    op.drop_index("ix_conversations_org_expires", table_name="conversations")
    op.drop_index("ix_conversations_org_created", table_name="conversations")
    op.drop_table("conversations")
    op.drop_index("ix_customers_org_created", table_name="customers")
    op.drop_table("customers")
