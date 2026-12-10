"""Add the job queue table, resume file metadata and the candidate status.

Revision ID: f3c7e9a1d524
Revises: e2b6d8f0c413
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f3c7e9a1d524"
down_revision: Union[str, Sequence[str], None] = "e2b6d8f0c413"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Rows that exist now were imported complete, hence the default. The upload
    # path sets `pending` explicitly.
    op.add_column(
        "resumes",
        sa.Column("processing_status", sa.Text(), server_default="completed", nullable=False),
    )
    op.add_column("resumes", sa.Column("mime_type", sa.Text(), nullable=True))
    op.add_column("resumes", sa.Column("file_sha256", sa.String(length=64), nullable=True))
    op.add_column("resumes", sa.Column("storage_key", sa.Text(), nullable=True))
    op.add_column(
        "resumes",
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_check_constraint(
        "ck_resumes_processing_status",
        "resumes",
        "processing_status IN ('pending', 'processing', 'completed', 'failed')",
    )

    op.create_check_constraint(
        "ck_employees_status",
        "employees",
        "status IN ('candidate', 'active', 'exited', 'unknown')",
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("resume_id", sa.UUID(), nullable=True),
        sa.Column("vacancy_id", sa.UUID(), nullable=True),
        sa.Column("prediction_id", sa.UUID(), nullable=True),
        sa.Column("request_id", sa.UUID(), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('queued', 'processing', 'completed', 'failed')", name="ck_jobs_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_jobs_attempts"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"]),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"]),
        sa.ForeignKeyConstraint(["prediction_id"], ["predictions.id"]),
        sa.PrimaryKeyConstraint("id"),
        # NULL keys never collide, so requests without a key are not limited.
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_jobs_tenant_idempotency_key"),
    )
    op.create_index("ix_jobs_tenant_id", "jobs", ["tenant_id"])
    op.create_index("ix_jobs_resume_id", "jobs", ["resume_id"])
    # The worker looks for the oldest job it may take.
    op.create_index("ix_jobs_status_available_at", "jobs", ["status", "available_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_status_available_at", table_name="jobs")
    op.drop_index("ix_jobs_resume_id", table_name="jobs")
    op.drop_index("ix_jobs_tenant_id", table_name="jobs")
    op.drop_table("jobs")
    op.drop_constraint("ck_employees_status", "employees", type_="check")
    op.drop_constraint("ck_resumes_processing_status", "resumes", type_="check")
    for column in ("created_at", "storage_key", "file_sha256", "mime_type", "processing_status"):
        op.drop_column("resumes", column)
