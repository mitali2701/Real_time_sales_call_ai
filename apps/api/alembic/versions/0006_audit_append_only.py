"""Enforce append-only semantics on audit_logs via privilege revocation and mutation trigger.

Revision ID: 0006_audit_append_only
Revises: 0005_tenant_rls_policies
Create Date: 2026-12-06 15:56:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_audit_append_only"
down_revision: str | Sequence[str] | None = "0005_tenant_rls_policies"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Revoke UPDATE/DELETE from convora_app on audit_logs and block row mutations."""
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE UPDATE, DELETE ON TABLE audit_logs FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_prevent_audit_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; % is not permitted', TG_OP
                USING ERRCODE = '42501';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_append_only
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION convora_prevent_audit_mutation();
        """
    )


def downgrade() -> None:
    """Drop append-only audit trigger and restore foundation convora_app grants."""
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS convora_prevent_audit_mutation()")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                GRANT UPDATE, DELETE ON TABLE audit_logs TO convora_app;
            END IF;
        END
        $$;
        """
    )
