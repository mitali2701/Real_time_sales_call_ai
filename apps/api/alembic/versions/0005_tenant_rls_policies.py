"""Enforce tenant RLS across invitations and provide convora_current_tenant_org_id helper.

Revision ID: 0005_tenant_rls_policies
Revises: 0004_org_invitations
Create Date: 2026-12-06 15:25:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_tenant_rls_policies"
down_revision: str | Sequence[str] | None = "0004_org_invitations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enable and force Row-Level Security on invitations and add tenant GUC reader helper."""
    op.execute("ALTER TABLE invitations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invitations FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON invitations
            USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_current_tenant_org_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY INVOKER
        SET search_path = public, pg_temp
        AS $$
            SELECT NULLIF(current_setting('app.org_id', true), '')::uuid;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION convora_current_tenant_org_id() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION convora_current_tenant_org_id() TO convora_app")


def downgrade() -> None:
    """Drop tenant helper function and revert invitations RLS policy cleanly."""
    op.execute("DROP FUNCTION IF EXISTS convora_current_tenant_org_id()")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON invitations")
    op.execute("ALTER TABLE IF EXISTS invitations DISABLE ROW LEVEL SECURITY")
