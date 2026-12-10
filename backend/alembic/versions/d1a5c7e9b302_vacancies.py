"""Add vacancies and store the vacancy with each prediction.

Revision ID: d1a5c7e9b302
Revises: d7b3f9a2c641
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1a5c7e9b302"
down_revision: Union[str, Sequence[str], None] = "d7b3f9a2c641"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_VIEW_COLUMNS = """
            p.id AS prediction_id,
            p.employee_id AS candidate_employee_id,
            e.tenant_id,
            p.resume_id,
            p.predicted_tenure,
            p.risk_score,
            p.confidence,
            p.likely_reason,
            p.evidence,
            p.model_version,
            p.created_at,
            pm.matched_employee_id,
            pm.similarity,
            pm.matched_exit_reason"""

_VIEW_SOURCE = """
        FROM predictions AS p
        JOIN employees AS e
          ON e.id = p.employee_id
        LEFT JOIN prediction_matches AS pm
          ON pm.prediction_id = p.id"""


def upgrade() -> None:
    op.create_table(
        "vacancies",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("department", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_vacancies_tenant_id", "vacancies", ["tenant_id"])

    # Predictions made before this migration have no known vacancy.
    op.add_column("predictions", sa.Column("vacancy_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_predictions_vacancy_id_vacancies",
        "predictions",
        "vacancies",
        ["vacancy_id"],
        ["id"],
    )
    op.create_index("ix_predictions_vacancy_id", "predictions", ["vacancy_id"])

    # New view columns must be appended: CREATE OR REPLACE VIEW cannot reorder.
    op.execute(
        f"CREATE OR REPLACE VIEW prediction_results AS SELECT{_VIEW_COLUMNS},\n"
        f"            p.vacancy_id{_VIEW_SOURCE}"
    )


def downgrade() -> None:
    # A view column cannot be dropped in place, so the view is recreated.
    op.execute("DROP VIEW IF EXISTS prediction_results")
    op.execute(f"CREATE VIEW prediction_results AS SELECT{_VIEW_COLUMNS}{_VIEW_SOURCE}")
    op.drop_index("ix_predictions_vacancy_id", table_name="predictions")
    op.drop_constraint("fk_predictions_vacancy_id_vacancies", "predictions", type_="foreignkey")
    op.drop_column("predictions", "vacancy_id")
    op.drop_index("ix_vacancies_tenant_id", table_name="vacancies")
    op.drop_table("vacancies")
