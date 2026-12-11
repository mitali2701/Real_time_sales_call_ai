"""Create tenant-isolated ai_usage_logs and ai_quotas tables with FORCE RLS (CNV-024).

Revision ID: 0014_ai_usage_quotas
Revises: 0013_model_configs
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_ai_usage_quotas"
down_revision: str | None = "0013_model_configs"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TENANT_TABLES: tuple[str, ...] = ("ai_usage_logs", "ai_quotas")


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
    """Create ai_usage_logs (metadata only) and ai_quotas with FORCE RLS."""
    op.create_table(
        "ai_usage_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column(
            "model_digest",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("tier", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "prompt_tokens",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "completion_tokens",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "latency_ms",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "request_id",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tier IN ('primary', 'secondary', 'fallback', 'escalation')",
            name=op.f("ck_ai_usage_logs_tier_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('succeeded', 'fallback', 'escalated', 'quota_denied', 'failed')",
            name=op.f("ck_ai_usage_logs_status_valid"),
        ),
        sa.CheckConstraint(
            "prompt_tokens >= 0",
            name=op.f("ck_ai_usage_logs_prompt_tokens_non_negative"),
        ),
        sa.CheckConstraint(
            "completion_tokens >= 0",
            name=op.f("ck_ai_usage_logs_completion_tokens_non_negative"),
        ),
        sa.CheckConstraint(
            "latency_ms >= 0",
            name=op.f("ck_ai_usage_logs_latency_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_ai_usage_logs_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_ai_usage_logs_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_usage_logs")),
    )
    op.create_index(
        "ix_ai_usage_logs_org_created",
        "ai_usage_logs",
        ["org_id", "created_at"],
        unique=False,
    )
    _enable_tenant_rls("ai_usage_logs")

    op.create_table(
        "ai_quotas",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "daily_request_limit",
            sa.Integer(),
            server_default=sa.text("500"),
            nullable=False,
        ),
        sa.Column(
            "daily_token_limit",
            sa.Integer(),
            server_default=sa.text("500000"),
            nullable=False,
        ),
        sa.Column(
            "requests_used_today",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "tokens_used_today",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "usage_date",
            sa.Date(),
            server_default=sa.text("CURRENT_DATE"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "daily_request_limit >= 0",
            name=op.f("ck_ai_quotas_daily_request_limit_non_negative"),
        ),
        sa.CheckConstraint(
            "daily_token_limit >= 0",
            name=op.f("ck_ai_quotas_daily_token_limit_non_negative"),
        ),
        sa.CheckConstraint(
            "requests_used_today >= 0",
            name=op.f("ck_ai_quotas_requests_used_non_negative"),
        ),
        sa.CheckConstraint(
            "tokens_used_today >= 0",
            name=op.f("ck_ai_quotas_tokens_used_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_ai_quotas_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_quotas")),
        sa.UniqueConstraint("org_id", name="uq_ai_quotas_org_id"),
    )
    _enable_tenant_rls("ai_quotas")


def downgrade() -> None:
    """Drop ai_quotas and ai_usage_logs RLS policies and tables."""
    for table in reversed(_TENANT_TABLES):
        _disable_tenant_rls(table)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE ai_quotas FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE ai_usage_logs FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("ai_quotas")
    op.drop_index("ix_ai_usage_logs_org_created", table_name="ai_usage_logs")
    op.drop_table("ai_usage_logs")
