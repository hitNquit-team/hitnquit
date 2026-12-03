"""Add an HNSW cosine index for pgvector benchmark search.

Revision ID: c4e7a1d2f903
Revises: 8d4f2a6b1c90
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c4e7a1d2f903"
down_revision: Union[str, Sequence[str], None] = "8d4f2a6b1c90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_resumes_embedding_hnsw_cosine
        ON resumes
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 128)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_resumes_embedding_hnsw_cosine")
