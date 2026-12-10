"""Create industry_templates and tenant-isolated organization_settings tables (CNV-016).

Revision ID: 0008_industry_templates_settings
Revises: 0007_mfa_credentials
Create Date: 2026-12-06 16:40:00+00:00
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

_INITIAL_TEMPLATES_PATH = Path(__file__).with_name("data_0008_initial_templates.json")

revision: str = "0008_industry_templates_settings"
down_revision: str | Sequence[str] | None = "0007_mfa_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create industry_templates and organization_settings with RLS and initial template seeds."""
    templates_table = op.create_table(
        "industry_templates",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("support_class", sa.String(length=16), nullable=False),
        sa.Column(
            "schema_version",
            sa.String(length=32),
            server_default=sa.text("'2026-01'"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("definition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "support_class IN ('class_a', 'class_b')",
            name=op.f("ck_industry_templates_support_class_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_industry_templates")),
        sa.UniqueConstraint(
            "slug", "version", name="uq_industry_templates_slug_version"
        ),
    )
    op.create_index(
        "ix_industry_templates_slug_active",
        "industry_templates",
        ["slug", "is_active"],
        unique=False,
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE industry_templates TO convora_app")

    initial_templates = json.loads(_INITIAL_TEMPLATES_PATH.read_text(encoding="utf-8"))
    for tpl in initial_templates:
        payload_json = json.dumps(tpl, separators=(",", ":"), sort_keys=True)
        stmt = (
            postgresql.insert(templates_table)
            .values(
                id=sa.text("gen_random_uuid()"),
                slug=tpl["slug"],
                version=tpl["version"],
                name=tpl["name"],
                description=tpl["description"],
                support_class=tpl["support_class"],
                schema_version=tpl["schema_version"],
                is_active=True,
                definition=sa.cast(sa.literal(payload_json), postgresql.JSONB()),
            )
            .on_conflict_do_nothing(index_elements=["slug", "version"])
        )
        op.execute(stmt)

    op.create_table(
        "organization_settings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "template_slug",
            sa.String(length=64),
            server_default=sa.text("'general'"),
            nullable=False,
        ),
        sa.Column(
            "template_version",
            sa.String(length=32),
            server_default=sa.text("'1.0.0'"),
            nullable=False,
        ),
        sa.Column(
            "template_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "custom_overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "business_profile",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "ai_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{\"cloud_opt_in\": false}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "enabled_modules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "setup_state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{\"completed_steps\": []}'::jsonb"),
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
            name=op.f("fk_organization_settings_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_settings")),
        sa.UniqueConstraint("org_id", name="uq_organization_settings_org_id"),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE organization_settings TO convora_app"
    )
    op.execute(
        """
        INSERT INTO organization_settings (
            org_id, template_slug, template_version, template_snapshot
        )
        SELECT
            o.id,
            t.slug,
            t.version,
            t.definition
        FROM organizations o
        JOIN industry_templates t
            ON t.is_active = true
            AND t.version = '1.0.0'
            AND t.slug = COALESCE(
                (SELECT t2.slug FROM industry_templates t2
                 WHERE t2.slug = o.industry
                   AND t2.version = '1.0.0'
                   AND t2.is_active = true
                 LIMIT 1),
                'general'
            )
        ON CONFLICT (org_id) DO NOTHING
        """
    )
    op.execute("ALTER TABLE organization_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE organization_settings FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON organization_settings
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )


def downgrade() -> None:
    """Drop organization_settings RLS/table and industry_templates table cleanly."""
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON organization_settings")
    op.execute("ALTER TABLE IF EXISTS organization_settings DISABLE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE organization_settings FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE industry_templates FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("organization_settings")
    op.drop_index("ix_industry_templates_slug_active", table_name="industry_templates")
    op.drop_table("industry_templates")
