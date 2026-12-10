"""Store the profile text template version with every resume vector.

A vector is comparable only with vectors built from the same text template
and by the same embedding model. ``resumes.embedding_model`` already names
the model; this column names the template (for example ``profile-text-v2``).
It stays NULL for rows written before templates were versioned.

Revision ID: d2b6f0a4c8e1
Revises: f3c7e9a1d524
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d2b6f0a4c8e1"
down_revision: Union[str, Sequence[str], None] = "f3c7e9a1d524"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE resumes ADD COLUMN profile_text_version TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE resumes DROP COLUMN profile_text_version")
