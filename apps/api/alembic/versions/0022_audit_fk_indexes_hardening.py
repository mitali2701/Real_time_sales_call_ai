"""Audit DB hardening: column-targeted composite SET NULL FKs, indexes, defaults & privileges.

Revision ID: 0022_audit_fk_indexes_hardening
Revises: 0021_automation_workflows
Create Date: 2026-12-13 00:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_audit_fk_indexes_hardening"
down_revision: str | None = "0021_automation_workflows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, constraint_name, nullable_col, ref_table)
_COMPOSITE_SET_NULL_FKS: tuple[tuple[str, str, str, str], ...] = (
    ("conversations", "fk_conversations_org_branch_branches", "branch_id", "branches"),
    (
        "conversations",
        "fk_conversations_org_file_objects",
        "audio_file_object_id",
        "file_objects",
    ),
    ("leads", "fk_leads_org_conversation", "created_from_conversation", "conversations"),
    ("customer_interactions", "fk_customer_interactions_org_lead", "lead_id", "leads"),
    (
        "customer_interactions",
        "fk_customer_interactions_org_conversation",
        "conversation_id",
        "conversations",
    ),
    ("follow_up_tasks", "fk_follow_up_tasks_org_lead", "lead_id", "leads"),
    ("support_tickets", "fk_support_tickets_org_customer", "customer_id", "customers"),
    (
        "support_tickets",
        "fk_support_tickets_org_conversation",
        "conversation_id",
        "conversations",
    ),
    ("approvals", "fk_approvals_org_execution", "execution_id", "workflow_executions"),
)

# (index_name, table, columns)
_AUDIT_INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_org_memberships_user_id", "organization_memberships", ["user_id"]),
    ("ix_offers_org_product", "offers", ["org_id", "product_id"]),
    ("ix_conversations_org_customer", "conversations", ["org_id", "customer_id"]),
    ("ix_conversations_org_owner", "conversations", ["org_id", "owner_user_id"]),
    ("ix_leads_org_customer", "leads", ["org_id", "customer_id"]),
    ("ix_leads_org_conversation", "leads", ["org_id", "created_from_conversation"]),
    ("ix_follow_up_tasks_org_customer", "follow_up_tasks", ["org_id", "customer_id"]),
    ("ix_follow_up_tasks_org_lead", "follow_up_tasks", ["org_id", "lead_id"]),
    ("ix_support_tickets_org_customer", "support_tickets", ["org_id", "customer_id"]),
    ("ix_support_tickets_org_conversation", "support_tickets", ["org_id", "conversation_id"]),
    ("ix_approvals_org_execution", "approvals", ["org_id", "execution_id"]),
)


def upgrade() -> None:
    """Fix composite SET NULL FKs, consent basis check, defaults, roles privs & indexes."""
    # 1. PostgreSQL 15+ column-targeted ON DELETE SET NULL so NOT NULL org_id is never nulled
    for table, cname, col, ref_table in _COMPOSITE_SET_NULL_FKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {cname}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} "
            f"FOREIGN KEY (org_id, {col}) REFERENCES {ref_table} (org_id, id) "
            f"ON DELETE SET NULL ({col})"
        )

    # 2. Allow 'contractual_notice' lawful basis in consent_records check constraint
    op.execute(
        "ALTER TABLE consent_records "
        "DROP CONSTRAINT IF EXISTS ck_consent_records_lawful_basis_valid"
    )
    op.execute(
        "ALTER TABLE consent_records ADD CONSTRAINT ck_consent_records_lawful_basis_valid "
        "CHECK (lawful_basis IN ('customer_affirmative', 'contractual_notice', "
        "'uploader_attestation', 'withdrawal'))"
    )

    # 3. Pin search_path on consent append-only trigger function
    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_reject_consent_update()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        BEGIN
            RAISE EXCEPTION 'consent_records is append-only; insert a new withdrawal row instead.'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$;
        """
    )

    # 4. Ensure UUID server_default parity on conversation_analysis & conversation_participants
    op.alter_column(
        "conversation_analysis",
        "id",
        server_default=sa.text("gen_random_uuid()"),
    )
    op.alter_column(
        "conversation_participants",
        "id",
        server_default=sa.text("gen_random_uuid()"),
    )

    # 5. Restrict global roles table to SELECT-only for convora_app
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE INSERT, UPDATE, DELETE ON TABLE roles FROM convora_app;
                GRANT SELECT ON TABLE roles TO convora_app;
            END IF;
        END
        $$;
        """
    )

    # 6. Add missing foreign-key & frequent-query indexes
    for idx_name, table, columns in _AUDIT_INDEXES:
        op.create_index(idx_name, table, columns, if_not_exists=True)


def downgrade() -> None:
    """Revert audit DB hardening changes cleanly."""
    for idx_name, table, _ in reversed(_AUDIT_INDEXES):
        op.drop_index(idx_name, table_name=table, if_exists=True)

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE roles TO convora_app;
            END IF;
        END
        $$;
        """
    )

    op.alter_column("conversation_participants", "id", server_default=None)
    op.alter_column("conversation_analysis", "id", server_default=None)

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
        "ALTER TABLE consent_records "
        "DROP CONSTRAINT IF EXISTS ck_consent_records_lawful_basis_valid"
    )
    op.execute(
        "ALTER TABLE consent_records ADD CONSTRAINT ck_consent_records_lawful_basis_valid "
        "CHECK (lawful_basis IN ('customer_affirmative', 'uploader_attestation', 'withdrawal'))"
    )

    for table, cname, col, ref_table in reversed(_COMPOSITE_SET_NULL_FKS):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {cname}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} "
            f"FOREIGN KEY (org_id, {col}) REFERENCES {ref_table} (org_id, id) "
            f"ON DELETE SET NULL"
        )
