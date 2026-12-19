"""The exit form of the demo page: what it stores, who it may touch, and its effect on the search."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, ExitFeedback, Tenant
from app.services.similarity_search import find_similar_profiles
from scripts.demo_exits import (
    ExitForm,
    ExitNotPossible,
    current_employees,
    history,
    record_exit,
    recorded_exits,
    undo_exit,
)

TODAY = date(2026, 12, 11)


@pytest.fixture
def add_active(
    test_db_session: AsyncSession,
    tenant_ids: dict[str, uuid.UUID],
    add_employee_profile: Callable[..., Any],
    candidate_embedding: list[float],
) -> Callable[..., Any]:
    async def add(tenant: str = "local") -> uuid.UUID:
        for key, tenant_id in tenant_ids.items():
            if await test_db_session.get(Tenant, tenant_id) is None:
                test_db_session.add(Tenant(id=tenant_id, name=f"Exit form test {key}"))
        await test_db_session.flush()
        employee_id = await add_employee_profile(
            key=f"exit-form-{tenant}",
            tenant_id=tenant_ids[tenant],
            embedding=candidate_embedding,
            tenure=7,
            exit_reason=None,
        )
        await test_db_session.flush()
        employee = await test_db_session.get(Employee, employee_id)
        employee.status = "active"
        await test_db_session.flush()
        return employee_id

    return add


@pytest.mark.asyncio
async def test_recorded_exit_is_found_by_the_next_search_and_can_be_undone(
    test_db_session: AsyncSession,
    tenant_id: uuid.UUID,
    add_active: Callable[..., Any],
    candidate_embedding: list[float],
) -> None:
    employee_id = await add_active()

    async def found() -> list[tuple[uuid.UUID, str | None, int | None]]:
        people = await find_similar_profiles(
            test_db_session, tenant_id=tenant_id, candidate_embedding=candidate_embedding, limit=10
        )
        return [(person.employee_id, person.exit_reason, person.tenure_months) for person in people]

    assert await found() == []
    form = ExitForm(employee_id=employee_id, reason="management", second_reason="compensation", retention="manager")
    await record_exit(test_db_session, tenant_id, form, today=TODAY)

    assert await found() == [(employee_id, "management", 7)]
    employee = await test_db_session.get(Employee, employee_id)
    assert (employee.status, employee.exit_date) == ("exited", TODAY)
    assert await current_employees(test_db_session, tenant_id) == []
    (recorded,) = await recorded_exits(test_db_session, tenant_id)
    assert (recorded["reason"], recorded["second_reason"], recorded["retention"]) == (
        "management",
        "compensation",
        "manager",
    )

    assert await history(test_db_session, tenant_id) == [
        {"job_title": employee.job_title, "tenure_months": 7, "reason": "management", "through_form": True}
    ]

    await undo_exit(test_db_session, tenant_id, employee_id)
    assert await found() == []
    assert await history(test_db_session, tenant_id) == []
    assert (employee.status, employee.exit_date) == ("active", None)
    assert await recorded_exits(test_db_session, tenant_id) == []


@pytest.mark.asyncio
async def test_exit_is_recorded_once(
    test_db_session: AsyncSession, tenant_id: uuid.UUID, add_active: Callable[..., Any]
) -> None:
    form = ExitForm(employee_id=await add_active(), reason="relocation")
    await record_exit(test_db_session, tenant_id, form, today=TODAY)
    with pytest.raises(ExitNotPossible):
        await record_exit(test_db_session, tenant_id, form, today=TODAY)
    stored = await test_db_session.scalars(select(ExitFeedback).where(ExitFeedback.employee_id == form.employee_id))
    assert len(stored.all()) == 1


@pytest.mark.asyncio
async def test_employee_of_another_organisation_is_out_of_reach(
    test_db_session: AsyncSession, tenant_id: uuid.UUID, other_tenant_id: uuid.UUID, add_active: Callable[..., Any]
) -> None:
    form = ExitForm(employee_id=await add_active("other"), reason="relocation")
    with pytest.raises(ExitNotPossible):
        await record_exit(test_db_session, tenant_id, form, today=TODAY)
    await record_exit(test_db_session, other_tenant_id, form, today=TODAY)
    with pytest.raises(ExitNotPossible):
        await undo_exit(test_db_session, tenant_id, form.employee_id)


@pytest.mark.asyncio
async def test_imported_exit_cannot_be_undone(
    test_db_session: AsyncSession, tenant_id: uuid.UUID, add_active: Callable[..., Any]
) -> None:
    employee_id = await add_active()
    (await test_db_session.get(Employee, employee_id)).status = "exited"
    await test_db_session.flush()
    with pytest.raises(ExitNotPossible):
        await undo_exit(test_db_session, tenant_id, employee_id)


@pytest.mark.parametrize(
    "answers",
    [
        {"reason": "because"},
        {"reason": "management", "second_reason": "management"},
        {"reason": "management", "retention": "a horse"},
        {"reason": "management", "comment": "free text"},
        {},
    ],
)
def test_only_listed_answers_are_accepted(answers: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        ExitForm(employee_id=uuid.uuid4(), **answers)
