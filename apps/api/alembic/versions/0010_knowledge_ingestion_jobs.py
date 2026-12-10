"""Create knowledge ingestion tables, composite FKs, RLS, and SKIP LOCKED job helper (CNV-019).

Revision ID: 0010_knowledge_ingestion_jobs
Revises: 0009_products_and_offers
Create Date: 2026-12-10 07:15:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_knowledge_ingestion_jobs"
down_revision: str | Sequence[str] | None = "0009_products_and_offers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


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
    """Create file_objects, knowledge_documents, document_versions, document_chunks, and jobs."""
    op.create_table(
        "file_objects",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_file_objects_size_positive")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_file_objects_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_file_objects_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_file_objects")),
        sa.UniqueConstraint("org_id", "id", name="uq_file_objects_org_id_id"),
        sa.UniqueConstraint("storage_key", name="uq_file_objects_storage_key"),
    )
    op.create_index(
        "ix_file_objects_org_created", "file_objects", ["org_id", "created_at"], unique=False
    )
    _enable_tenant_rls("file_objects")

    op.create_table(
        "knowledge_documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "language",
            sa.String(length=16),
            server_default=sa.text("'en'"),
            nullable=False,
        ),
        sa.Column("branch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "warning_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "kind IN ('faq', 'policy', 'catalog', 'manual')",
            name=op.f("ck_knowledge_documents_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'indexed', 'failed')",
            name=op.f("ck_knowledge_documents_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_knowledge_documents_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_knowledge_documents_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_documents")),
        sa.UniqueConstraint("org_id", "id", name="uq_knowledge_documents_org_id_id"),
    )
    op.create_index(
        "ix_knowledge_documents_org_created",
        "knowledge_documents",
        ["org_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_knowledge_documents_org_status",
        "knowledge_documents",
        ["org_id", "status"],
        unique=False,
    )
    _enable_tenant_rls("knowledge_documents")

    op.create_table(
        "document_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("file_object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "warning_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column(
            "chunk_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "version_number >= 1",
            name=op.f("ck_document_versions_version_positive"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'indexed', 'failed')",
            name=op.f("ck_document_versions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_document_versions_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "document_id"],
            ["knowledge_documents.org_id", "knowledge_documents.id"],
            name="fk_doc_versions_org_doc",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "file_object_id"],
            ["file_objects.org_id", "file_objects.id"],
            name="fk_doc_versions_org_file",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_versions")),
        sa.UniqueConstraint("org_id", "id", name="uq_document_versions_org_id_id"),
        sa.UniqueConstraint("document_id", "version_number", name="uq_document_versions_doc_ver"),
    )
    op.create_index(
        "ix_document_versions_org_doc",
        "document_versions",
        ["org_id", "document_id", "version_number"],
        unique=False,
    )
    _enable_tenant_rls("document_versions")

    op.create_table(
        "document_chunks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("section", sa.String(length=200), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column(
            "language",
            sa.String(length=16),
            server_default=sa.text("'en'"),
            nullable=False,
        ),
        sa.Column("branch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "chunk_metadata",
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
        sa.CheckConstraint(
            "chunk_index >= 0", name=op.f("ck_document_chunks_chunk_index_non_negative")
        ),
        sa.CheckConstraint(
            "token_count >= 0", name=op.f("ck_document_chunks_token_count_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_document_chunks_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "document_id"],
            ["knowledge_documents.org_id", "knowledge_documents.id"],
            name="fk_doc_chunks_org_doc",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "version_id"],
            ["document_versions.org_id", "document_versions.id"],
            name="fk_doc_chunks_org_ver",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunks")),
    )
    op.create_index(
        "ix_document_chunks_org_active_kind",
        "document_chunks",
        ["org_id", "is_active", "kind"],
        unique=False,
    )
    op.create_index(
        "ix_document_chunks_version_idx",
        "document_chunks",
        ["version_id", "chunk_index"],
        unique=False,
    )
    _enable_tenant_rls("document_chunks")

    op.create_table(
        "jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "state",
            sa.String(length=24),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column(
            "run_after",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=128), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'succeeded', 'failed', 'dead_letter')",
            name=op.f("ck_jobs_state_valid"),
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_jobs_attempts_non_negative")),
        sa.CheckConstraint("max_attempts >= 1", name=op.f("ck_jobs_max_attempts_positive")),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_jobs_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index("ix_jobs_state_run_after", "jobs", ["state", "run_after"], unique=False)
    op.create_index(
        "ix_jobs_org_resource", "jobs", ["org_id", "resource_type", "resource_id"], unique=False
    )
    _enable_tenant_rls("jobs")

    # Narrow SECURITY DEFINER queue-claim helper using FOR UPDATE SKIP LOCKED safely across
    # multi-tenant RLS queues while returning org_id so workers bind SET LOCAL app.org_id.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION convora_claim_next_jobs(
            p_job_type text,
            p_worker_id text,
            p_limit integer,
            p_stale_seconds integer
        )
        RETURNS TABLE (
            id uuid,
            org_id uuid,
            job_type text,
            resource_type text,
            resource_id uuid,
            payload jsonb,
            attempts integer,
            max_attempts integer
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        BEGIN
            RETURN QUERY
            WITH candidates AS (
                SELECT j.id
                FROM jobs j
                WHERE (p_job_type IS NULL OR j.job_type = p_job_type)
                  AND j.attempts < j.max_attempts
                  AND (
                        (j.state = 'queued' AND j.run_after <= now())
                     OR (
                        j.state = 'running'
                        AND j.locked_at IS NOT NULL
                        AND j.locked_at < now() - make_interval(secs => p_stale_seconds)
                     )
                  )
                ORDER BY j.run_after ASC, j.created_at ASC
                LIMIT GREATEST(1, COALESCE(p_limit, 1))
                FOR UPDATE SKIP LOCKED
            )
            UPDATE jobs target
            SET state = 'running',
                attempts = target.attempts + 1,
                locked_at = now(),
                locked_by = p_worker_id,
                updated_at = now()
            FROM candidates c
            WHERE target.id = c.id
            RETURNING
                target.id,
                target.org_id,
                target.job_type::text,
                target.resource_type::text,
                target.resource_id,
                target.payload,
                target.attempts,
                target.max_attempts;
        END;
        $$;
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION convora_claim_next_jobs(text, text, integer, integer) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION "
        "convora_claim_next_jobs(text, text, integer, integer) TO convora_app"
    )


def downgrade() -> None:
    """Drop SKIP LOCKED job helper, jobs, and knowledge ingestion tables cleanly."""
    op.execute(
        "DROP FUNCTION IF EXISTS convora_claim_next_jobs(text, text, integer, integer)"
    )
    for tbl in (
        "jobs",
        "document_chunks",
        "document_versions",
        "knowledge_documents",
        "file_objects",
    ):
        _disable_tenant_rls(tbl)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'convora_app') THEN
                REVOKE ALL PRIVILEGES ON TABLE jobs FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE document_chunks FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE document_versions FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE knowledge_documents FROM convora_app;
                REVOKE ALL PRIVILEGES ON TABLE file_objects FROM convora_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_jobs_org_resource", table_name="jobs")
    op.drop_index("ix_jobs_state_run_after", table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("ix_document_chunks_version_idx", table_name="document_chunks")
    op.drop_index("ix_document_chunks_org_active_kind", table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_index("ix_document_versions_org_doc", table_name="document_versions")
    op.drop_table("document_versions")
    op.drop_index("ix_knowledge_documents_org_status", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_org_created", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
    op.drop_index("ix_file_objects_org_created", table_name="file_objects")
    op.drop_table("file_objects")
