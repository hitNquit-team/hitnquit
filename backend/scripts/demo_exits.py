"""Exit form of the demo page: an employee leaves and says why.

Recording an exit does two things to the demo database: the employee becomes
``exited`` and an ``exit_feedbacks`` row keeps the answers. That is all Model 2
needs: the next search already finds the person. The main reason is the one
Model 2 reads; the second reason and what could have kept the person are stored
in ``details`` for later analysis and do not influence a prediction.

Every answer is a code from a closed list. There is deliberately no free text:
it would collect names, health and family details.

The rows carry ``source_dataset = 'demo-exit-form'``. Only such an exit can be
undone, so a rehearsal never touches the imported history.
"""
from __future__ import annotations

import uuid
from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, ExitFeedback
from app.domain.exit_reasons import EXIT_REASON_DIRECTORY_VERSION, ExitReason

EXIT_FORM_DATASET = "demo-exit-form"


class Retention(StrEnum):
    """What could have kept the person."""

    PAY = "pay"
    GROWTH = "growth"
    FLEXIBILITY = "flexibility"
    WORKLOAD = "workload"
    MANAGER = "manager"
    TEAM = "team"
    NOTHING = "nothing"


class ExitForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_id: uuid.UUID
    reason: ExitReason
    second_reason: ExitReason | None = None
    retention: Retention | None = None

    @model_validator(mode="after")
    def _reasons_differ(self) -> ExitForm:
        if self.second_reason == self.reason:
            raise ValueError("the second reason must differ from the main one")
        return self


class ExitNotPossible(Exception):
    """There is no such current employee (or no such recorded exit) in the organisation."""


def left_through_form() -> Any:
    """Condition on ``Employee``: the exit was recorded with this form."""
    return exists().where(
        ExitFeedback.employee_id == Employee.id, ExitFeedback.source_dataset == EXIT_FORM_DATASET
    )


async def record_exit(session: AsyncSession, tenant_id: uuid.UUID, form: ExitForm, *, today: date) -> None:
    """The caller commits."""
    employee = await session.scalar(
        select(Employee)
        .where(Employee.id == form.employee_id, Employee.tenant_id == tenant_id, Employee.status == "active")
        .with_for_update()
    )
    if employee is None:
        raise ExitNotPossible
    employee.status = "exited"
    employee.exit_date = today
    session.add(
        ExitFeedback(
            employee_id=employee.id,
            exit_reason=form.reason.value,
            details={
                "directory": EXIT_REASON_DIRECTORY_VERSION,
                "second_reason": form.second_reason,
                "retention": form.retention,
            },
            source_dataset=EXIT_FORM_DATASET,
            source_record_id=employee.source_record_id,
        )
    )
    await session.flush()


async def undo_exit(session: AsyncSession, tenant_id: uuid.UUID, employee_id: uuid.UUID) -> None:
    """Make the person a current employee again. The caller commits.

    Predictions that already used the person stay as they are: the history of
    predictions is immutable.
    """
    employee = await session.scalar(
        select(Employee)
        .where(Employee.id == employee_id, Employee.tenant_id == tenant_id, left_through_form())
        .with_for_update()
    )
    if employee is None:
        raise ExitNotPossible
    await session.execute(
        delete(ExitFeedback).where(
            ExitFeedback.employee_id == employee.id, ExitFeedback.source_dataset == EXIT_FORM_DATASET
        )
    )
    employee.status = "active"
    employee.exit_date = None
    await session.flush()


async def current_employees(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(Employee.id, Employee.source_record_id, Employee.job_title, Employee.tenure_months)
        .where(Employee.tenant_id == tenant_id, Employee.status == "active", Employee.tenure_months.is_not(None))
        .order_by(Employee.job_title, Employee.tenure_months, Employee.source_record_id)
    )
    return [
        {
            "id": str(row.id),
            "number": row.source_record_id,
            "job_title": row.job_title,
            "tenure_months": row.tenure_months,
        }
        for row in rows
    ]


async def recorded_exits(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    """Exits entered with the form, the latest first."""
    rows = await session.execute(
        select(Employee.id, Employee.source_record_id, Employee.job_title, Employee.tenure_months, ExitFeedback)
        .join(ExitFeedback, ExitFeedback.employee_id == Employee.id)
        .where(Employee.tenant_id == tenant_id, ExitFeedback.source_dataset == EXIT_FORM_DATASET)
        .order_by(ExitFeedback.submitted_at.desc(), ExitFeedback.id)
    )
    return [
        {
            "id": str(row.id),
            "number": row.source_record_id,
            "job_title": row.job_title,
            "tenure_months": row.tenure_months,
            "reason": row.ExitFeedback.exit_reason,
            "second_reason": (row.ExitFeedback.details or {}).get("second_reason"),
            "retention": (row.ExitFeedback.details or {}).get("retention"),
        }
        for row in rows
    ]


async def history(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    """Everyone who left: position, tenure and the reason Model 2 would read.

    The reason is the latest non-blank one, the same rule as the neighbour search.
    """
    latest_reason = (
        select(ExitFeedback.exit_reason)
        .where(
            ExitFeedback.employee_id == Employee.id,
            ExitFeedback.exit_reason.is_not(None),
            func.btrim(ExitFeedback.exit_reason) != "",
        )
        .order_by(ExitFeedback.submitted_at.desc(), ExitFeedback.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            Employee.job_title,
            Employee.tenure_months,
            latest_reason.label("reason"),
            left_through_form().label("fresh"),
        )
        .where(Employee.tenant_id == tenant_id, Employee.status == "exited", Employee.tenure_months.is_not(None))
        .order_by(Employee.tenure_months, Employee.id)
    )
    return [
        {
            "job_title": row.job_title,
            "tenure_months": row.tenure_months,
            "reason": row.reason,
            "through_form": row.fresh,
        }
        for row in rows
    ]
