"""Rebuild the HNSW cosine index with a denser graph (m = 32, ef_construction = 256).

The 10k benchmark searches uniformly random directions in 384 dimensions, the
hardest case for a graph index. With m = 16, ef_construction = 128 the search of
find_similar_profiles() measured recall@10 of 0.83 at hnsw.ef_search = 100 and
0.94 at 400, where p95 is already at the 50 ms limit. With m = 32,
ef_construction = 256 it measured 0.99 at ef_search = 100 in about half that
time; see docs/benchmarks/pgvector_10k_benchmark.md. The price is a slower
insert into the index and a build that takes about three times as long.

The index is rebuilt inside the migration transaction, so writes to ``resumes``
wait for it: about two minutes for 16,800 vectors on the benchmark machine
(a 4-core Celeron J4105), 36 seconds for the downgrade.

Revision ID: d7b3f9a2c641
Revises: c4e7a1d2f903
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d7b3f9a2c641"
down_revision: Union[str, Sequence[str], None] = "c4e7a1d2f903"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX_NAME = "ix_resumes_embedding_hnsw_cosine"


def _rebuild_index(m: int, ef_construction: int) -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    op.execute(
        f"""
        CREATE INDEX {INDEX_NAME}
        ON resumes
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = {m}, ef_construction = {ef_construction})
        """
    )


def upgrade() -> None:
    _rebuild_index(m=32, ef_construction=256)


def downgrade() -> None:
    _rebuild_index(m=16, ef_construction=128)
