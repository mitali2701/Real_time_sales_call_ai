"""Create global model_configs table and seed default M3 task configs (CNV-023).

Revision ID: 0013_model_configs
Revises: 0012_chunks_vectors_fts
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_model_configs"
down_revision: str | None = "0012_chunks_vectors_fts"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_DEFAULT_TASKS: tuple[tuple[str, str, str, str, int, float, float, float], ...] = (
    ("intent", "qwen3:8b", "gemma4:e4b", "phi3:mini", 4096, 3.0, 20.0, 30.0),
    ("sentiment", "qwen3:8b", "gemma4:e4b", "phi3:mini", 4096, 3.0, 20.0, 30.0),
    ("entity_extraction", "qwen3:8b", "gemma4:e4b", "phi3:mini", 4096, 3.0, 20.0, 45.0),
    ("rag_answer", "qwen3:8b", "gemma4:e4b", "phi3:mini", 8192, 3.0, 20.0, 20.0),
    ("summary", "qwen3:8b", "gemma4:e4b", "phi3:mini", 8192, 3.0, 20.0, 45.0),
    ("product_recommendation", "qwen3:8b", "gemma4:e4b", "phi3:mini", 8192, 3.0, 20.0, 30.0),
    ("sales_suggestions", "qwen3:8b", "gemma4:e4b", "phi3:mini", 8192, 3.0, 20.0, 30.0),
    ("conversation_analysis", "qwen3:8b", "gemma4:e4b", "phi3:mini", 8192, 3.0, 20.0, 60.0),
    ("health_probe", "qwen3:8b", "gemma4:e4b", "phi3:mini", 1024, 3.0, 10.0, 15.0),
)


def upgrade() -> None:
    """Create model_configs table, grant SELECT to convora_app, and seed canonical tasks."""
    op.create_table(
        "model_configs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("primary_model", sa.String(length=120), nullable=False),
        sa.Column(
            "primary_digest",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("secondary_model", sa.String(length=120), nullable=False),
        sa.Column(
            "secondary_digest",
            sa.String(length=128),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "fallback_model",
            sa.String(length=120),
            server_default=sa.text("'phi3:mini'"),
            nullable=False,
        ),
        sa.Column(
            "num_ctx",
            sa.Integer(),
            server_default=sa.text("8192"),
            nullable=False,
        ),
        sa.Column(
            "connect_timeout_seconds",
            sa.Numeric(precision=6, scale=2),
            server_default=sa.text("3.0"),
            nullable=False,
        ),
        sa.Column(
            "first_token_timeout_seconds",
            sa.Numeric(precision=6, scale=2),
            server_default=sa.text("20.0"),
            nullable=False,
        ),
        sa.Column(
            "total_timeout_seconds",
            sa.Numeric(precision=6, scale=2),
            server_default=sa.text("60.0"),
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
        sa.CheckConstraint(
            "num_ctx >= 512 AND num_ctx <= 262144",
            name=op.f("ck_model_configs_num_ctx_bounds"),
        ),
        sa.CheckConstraint(
            "connect_timeout_seconds > 0",
            name=op.f("ck_model_configs_connect_timeout_positive"),
        ),
        sa.CheckConstraint(
            "first_token_timeout_seconds > 0",
            name=op.f("ck_model_configs_first_token_timeout_positive"),
        ),
        sa.CheckConstraint(
            "total_timeout_seconds > 0",
            name=op.f("ck_model_configs_total_timeout_positive"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_configs")),
        sa.UniqueConstraint("task_type", name="uq_model_configs_task_type"),
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT SELECT ON TABLE model_configs TO convora_app;
            END IF;
        END
        $$;
        """
    )

    model_configs_tbl = sa.table(
        "model_configs",
        sa.column("task_type", sa.String()),
        sa.column("primary_model", sa.String()),
        sa.column("secondary_model", sa.String()),
        sa.column("fallback_model", sa.String()),
        sa.column("num_ctx", sa.Integer()),
        sa.column("connect_timeout_seconds", sa.Numeric()),
        sa.column("first_token_timeout_seconds", sa.Numeric()),
        sa.column("total_timeout_seconds", sa.Numeric()),
    )
    op.bulk_insert(
        model_configs_tbl,
        [
            {
                "task_type": t[0],
                "primary_model": t[1],
                "secondary_model": t[2],
                "fallback_model": t[3],
                "num_ctx": t[4],
                "connect_timeout_seconds": t[5],
                "first_token_timeout_seconds": t[6],
                "total_timeout_seconds": t[7],
            }
            for t in _DEFAULT_TASKS
        ],
    )


def downgrade() -> None:
    """Revoke privileges and drop model_configs table."""
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE model_configs FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("model_configs")
