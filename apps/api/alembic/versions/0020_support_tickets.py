"""Create support_tickets with composite tenant FKs and FORCE RLS (CNV-036).

Revision ID: 0020_support_tickets
Revises: 0019_crm_leads_tasks_tags
Create Date: 2026-12-12

Rollback: downgrade drops the policy and table. Expand-only change; no existing
columns are altered, so the previous application version runs unchanged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_support_tickets"
down_revision: str | None = "0019_crm_leads_tasks_tags"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create support_tickets and enable forced tenant RLS."""
    op.create_table(
        "support_tickets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("status", sa.String(length=24), server_default=sa.text("'open'"), nullable=False),
        sa.Column(
            "priority", sa.String(length=16), server_default=sa.text("'normal'"), nullable=False
        ),
        sa.Column(
            "escalation_reason",
            sa.String(length=64),
            server_default=sa.text("'other'"),
            nullable=False,
        ),
        sa.Column(
            "source", sa.String(length=32), server_default=sa.text("'manual'"), nullable=False
        ),
        sa.Column("assigned_to", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("confirmed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_support_tickets"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_support_tickets_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="SET NULL",
            name="fk_support_tickets_org_customer",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "conversation_id"],
            ["conversations.org_id", "conversations.id"],
            ondelete="SET NULL",
            name="fk_support_tickets_org_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_support_tickets_assigned_to_users",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_support_tickets_created_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_support_tickets_confirmed_by_users",
        ),
        sa.UniqueConstraint("org_id", "id", name="uq_support_tickets_org_id_id"),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'in_progress', 'resolved', 'closed')",
            name="ck_support_tickets_support_tickets_status_valid",
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_support_tickets_support_tickets_priority_valid",
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'assistant', 'conversation_handoff')",
            name="ck_support_tickets_support_tickets_source_valid",
        ),
    )
    op.create_index(
        "ix_support_tickets_org_status", "support_tickets", ["org_id", "status", "created_at"]
    )
    op.create_index("ix_support_tickets_org_assigned", "support_tickets", ["org_id", "assigned_to"])

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE support_tickets TO convora_app")
    op.execute("ALTER TABLE support_tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE support_tickets FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON support_tickets
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )


def downgrade() -> None:
    """Drop support_tickets policy, indexes, and table."""
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON support_tickets")
    op.drop_index("ix_support_tickets_org_assigned", table_name="support_tickets")
    op.drop_index("ix_support_tickets_org_status", table_name="support_tickets")
    op.drop_table("support_tickets")
