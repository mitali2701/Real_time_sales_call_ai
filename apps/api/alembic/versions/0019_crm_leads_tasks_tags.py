"""Create CRM leads, interactions, follow-up tasks, and tags with FORCE RLS (CNV-033).

Revision ID: 0019_crm_leads_tasks_tags
Revises: 0018_conv_participants
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019_crm_leads_tasks_tags"
down_revision: str | None = "0018_conv_participants"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TENANT_TABLES: tuple[str, ...] = (
    "leads",
    "customer_interactions",
    "follow_up_tasks",
    "tags",
    "taggings",
)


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
    """Create CRM tables with composite tenant foreign keys and FORCE RLS."""
    op.create_table(
        "leads",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "stage",
            sa.String(length=64),
            server_default=sa.text("'new'"),
            nullable=False,
        ),
        sa.Column("score", sa.Integer(), server_default=sa.text("50"), nullable=False),
        sa.Column(
            "source",
            sa.String(length=64),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column("assigned_to", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "interested_product_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_from_conversation", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.Text(), server_default=sa.text("''"), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name="pk_leads"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_leads_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="CASCADE",
            name="fk_leads_org_customer",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "created_from_conversation"],
            ["conversations.org_id", "conversations.id"],
            ondelete="SET NULL",
            name="fk_leads_org_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_leads_assigned_to_users",
        ),
        sa.UniqueConstraint("org_id", "id", name="uq_leads_org_id_id"),
        sa.CheckConstraint("score >= 0 AND score <= 100", name="ck_leads_leads_score_range"),
    )
    op.create_index("ix_leads_org_stage", "leads", ["org_id", "stage"])
    op.create_index("ix_leads_org_assigned", "leads", ["org_id", "assigned_to"])
    op.create_index(
        "uq_leads_org_idempotency_key",
        "leads",
        ["org_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "customer_interactions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ticket_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("interaction_type", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customer_interactions"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_customer_interactions_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="CASCADE",
            name="fk_customer_interactions_org_customer",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "lead_id"],
            ["leads.org_id", "leads.id"],
            ondelete="SET NULL",
            name="fk_customer_interactions_org_lead",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            ondelete="SET NULL",
            name="fk_customer_interactions_org_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_customer_interactions_actor_user_id_users",
        ),
    )
    op.create_index(
        "ix_customer_interactions_org_customer",
        "customer_interactions",
        ["org_id", "customer_id", "created_at"],
    )

    op.create_table(
        "follow_up_tasks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'open'"),
            nullable=False,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_to", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ticket_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_follow_up_tasks"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_follow_up_tasks_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="CASCADE",
            name="fk_follow_up_tasks_org_customer",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "lead_id"],
            ["leads.org_id", "leads.id"],
            ondelete="SET NULL",
            name="fk_follow_up_tasks_org_lead",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_follow_up_tasks_assigned_to_users",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_follow_up_tasks_created_by_users",
        ),
        sa.UniqueConstraint("org_id", "id", name="uq_follow_up_tasks_org_id_id"),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="ck_follow_up_tasks_follow_up_tasks_status_valid",
        ),
    )
    op.create_index("ix_follow_up_tasks_org_due", "follow_up_tasks", ["org_id", "status", "due_at"])
    op.create_index("ix_follow_up_tasks_org_assigned", "follow_up_tasks", ["org_id", "assigned_to"])

    op.create_table(
        "tags",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("color", sa.String(length=24), server_default=sa.text("'slate'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tags"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_tags_org_id_organizations",
        ),
        sa.UniqueConstraint("org_id", "id", name="uq_tags_org_id_id"),
        sa.UniqueConstraint("org_id", "name", name="uq_tags_org_name"),
    )

    op.create_table(
        "taggings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tag_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(length=24), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_taggings"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_taggings_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "tag_id"],
            ["tags.org_id", "tags.id"],
            ondelete="CASCADE",
            name="fk_taggings_org_tag",
        ),
        sa.UniqueConstraint(
            "org_id",
            "tag_id",
            "entity_type",
            "entity_id",
            name="uq_taggings_org_tag_entity",
        ),
        sa.CheckConstraint(
            "entity_type IN ('customer', 'lead', 'conversation')",
            name="ck_taggings_taggings_entity_type_valid",
        ),
    )
    op.create_index("ix_taggings_org_entity", "taggings", ["org_id", "entity_type", "entity_id"])

    for table in _TENANT_TABLES:
        _enable_tenant_rls(table)


def downgrade() -> None:
    """Drop CRM tables and RLS policies."""
    for table in reversed(_TENANT_TABLES):
        _disable_tenant_rls(table)
    op.drop_index("ix_taggings_org_entity", table_name="taggings")
    op.drop_table("taggings")
    op.drop_table("tags")
    op.drop_index("ix_follow_up_tasks_org_assigned", table_name="follow_up_tasks")
    op.drop_index("ix_follow_up_tasks_org_due", table_name="follow_up_tasks")
    op.drop_table("follow_up_tasks")
    op.drop_index("ix_customer_interactions_org_customer", table_name="customer_interactions")
    op.drop_table("customer_interactions")
    op.drop_index("uq_leads_org_idempotency_key", table_name="leads")
    op.drop_index("ix_leads_org_assigned", table_name="leads")
    op.drop_index("ix_leads_org_stage", table_name="leads")
    op.drop_table("leads")
