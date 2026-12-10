"""Add vector(1024) embedding, generated tsvector, HNSW, and GIN indexes (CNV-020).

Revision ID: 0012_document_chunks_vectors_fts
Revises: 0011_branches_and_retention_setup
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.models import VectorType

revision: str = "0012_document_chunks_vectors_fts"
down_revision: str | None = "0011_branches_and_retention_setup"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Extend document_chunks with 1024-dim pgvector embedding, tsvector, HNSW, & GIN."""
    op.add_column(
        "document_chunks",
        sa.Column("embedding", VectorType(1024), nullable=True),
    )
    op.add_column(
        "document_chunks",
        sa.Column("embedding_model", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_document_chunks_tsv_gin",
        "document_chunks",
        ["tsv"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    """Drop HNSW/GIN indexes and vector/tsvector columns safely."""
    op.drop_index("ix_document_chunks_tsv_gin", table_name="document_chunks")
    op.drop_index("ix_document_chunks_embedding_hnsw", table_name="document_chunks")
    op.drop_column("document_chunks", "tsv")
    op.drop_column("document_chunks", "embedding_model")
    op.drop_column("document_chunks", "embedding")
