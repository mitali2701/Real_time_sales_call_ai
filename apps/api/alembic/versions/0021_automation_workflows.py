"""Create workflows, workflow_executions, approvals, and notifications with FORCE RLS (CNV-042).

Revision ID: 0021_automation_workflows
Revises: 0020_support_tickets
Create Date: 2026-12-12

Rollback: downgrade drops tenant policies, indexes, and the four automation tables in reverse FK
order. Expand-only change; prior application versions run unchanged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021_automation_workflows"
down_revision: str | None = "0020_support_tickets"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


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


def upgrade() -> None:
    """Create automation engine, execution log, approvals inbox, and notifications tables."""
    op.create_table(
        "workflows",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("trigger_event", sa.String(length=64), nullable=False),
        sa.Column(
            "condition_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "actions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("retry_max", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_workflows"),
        sa.UniqueConstraint("org_id", "id", name="uq_workflows_org_id_id"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_workflows_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_workflows_created_by_users",
        ),
        sa.CheckConstraint(
            "trigger_event IN ('lead.created', 'ticket.escalated')",
            name="ck_workflows_trigger_valid",
        ),
        sa.CheckConstraint("retry_max >= 1 AND retry_max <= 10", name="ck_workflows_retry_range"),
    )
    op.create_index(
        "ix_workflows_org_trigger_enabled",
        "workflows",
        ["org_id", "trigger_event", "is_enabled"],
    )
    _enable_tenant_rls("workflows")

    op.create_table(
        "workflow_executions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger_event", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column("last_error", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "context_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_workflow_executions"),
        sa.UniqueConstraint("org_id", "id", name="uq_workflow_executions_org_id_id"),
        sa.UniqueConstraint(
            "org_id",
            "workflow_id",
            "idempotency_key",
            name="uq_workflow_executions_org_wf_idem",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_workflow_executions_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "workflow_id"],
            ["workflows.org_id", "workflows.id"],
            ondelete="CASCADE",
            name="fk_workflow_executions_org_workflow",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', 'awaiting_approval')",
            name="ck_workflow_executions_status_valid",
        ),
    )
    op.create_index(
        "ix_workflow_executions_org_wf_created",
        "workflow_executions",
        ["org_id", "workflow_id", "created_at"],
    )
    _enable_tenant_rls("workflow_executions")

    op.create_table(
        "approvals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "requested_by",
            sa.String(length=32),
            server_default=sa.text("'workflow'"),
            nullable=False,
        ),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(length=24), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column("decided_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "decision_reason", sa.String(length=500), server_default=sa.text("''"), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_approvals"),
        sa.UniqueConstraint("org_id", "id", name="uq_approvals_org_id_id"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_approvals_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "execution_id"],
            ["workflow_executions.org_id", "workflow_executions.id"],
            ondelete="SET NULL",
            name="fk_approvals_org_execution",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_approvals_requested_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_approvals_decided_by_users",
        ),
        sa.CheckConstraint(
            "action_type IN ('lead_status_change', 'ticket_escalate', "
            "'outbound_message', 'data_export', 'record_delete')",
            name="ck_approvals_action_type_valid",
        ),
        sa.CheckConstraint(
            "requested_by IN ('workflow', 'ai', 'user')",
            name="ck_approvals_requested_by_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_approvals_status_valid",
        ),
    )
    op.create_index("ix_approvals_org_status", "approvals", ["org_id", "status", "created_at"])
    _enable_tenant_rls("approvals")

    op.create_table(
        "notifications",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "kind", sa.String(length=48), server_default=sa.text("'workflow'"), nullable=False
        ),
        sa.Column(
            "resource_type", sa.String(length=64), server_default=sa.text("''"), nullable=False
        ),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            ondelete="CASCADE",
            name="fk_notifications_org_id_organizations",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_notifications_user_id_users",
        ),
    )
    op.create_index(
        "ix_notifications_org_user_read",
        "notifications",
        ["org_id", "user_id", "is_read", "created_at"],
    )
    _enable_tenant_rls("notifications")


def downgrade() -> None:
    """Drop automation tables, indexes, and RLS policies cleanly."""
    for tbl, idx in (
        ("notifications", "ix_notifications_org_user_read"),
        ("approvals", "ix_approvals_org_status"),
        ("workflow_executions", "ix_workflow_executions_org_wf_created"),
        ("workflows", "ix_workflows_org_trigger_enabled"),
    ):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl}")
        op.drop_index(idx, table_name=tbl)
        op.drop_table(tbl)
