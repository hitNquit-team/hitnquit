"""Rules the database itself enforces for the Epic 2 tables.

The application validates these values too; the constraints are the last line
of defence for data written by a script or by a future code path.
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, Job, Prediction, Resume, Tenant, User, Vacancy


@pytest_asyncio.fixture
async def tenants(test_db_session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    first, second = uuid.uuid4(), uuid.uuid4()
    test_db_session.add_all([Tenant(id=first, name="first"), Tenant(id=second, name="second")])
    await test_db_session.flush()
    return first, second


def _employee(tenant_id: uuid.UUID, status: str) -> Employee:
    return Employee(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        status=status,
        source_dataset="test",
        source_record_id=str(uuid.uuid4()),
    )


async def _rejected(session: AsyncSession, *rows: object) -> bool:
    """Whether the database refuses the rows; the session stays usable either way."""
    try:
        async with session.begin_nested():
            session.add_all(rows)
            await session.flush()
    except IntegrityError:
        return True
    return False


@pytest.mark.asyncio
async def test_employee_may_be_a_candidate_but_not_an_unknown_status(test_db_session, tenants) -> None:
    tenant_id, _ = tenants

    assert not await _rejected(test_db_session, _employee(tenant_id, "candidate"))
    assert await _rejected(test_db_session, _employee(tenant_id, "applicant"))


@pytest.mark.asyncio
async def test_user_has_a_known_role_and_a_unique_email(test_db_session, tenants) -> None:
    tenant_id, other_tenant_id = tenants

    assert not await _rejected(test_db_session, User(tenant_id=tenant_id, email="hr@example.test", role="hr_manager"))
    assert await _rejected(test_db_session, User(tenant_id=tenant_id, email="root@example.test", role="superuser"))
    # The address identifies a person, whatever its case and whatever the tenant.
    assert await _rejected(test_db_session, User(tenant_id=other_tenant_id, email="HR@Example.test", role="viewer"))


@pytest.mark.asyncio
async def test_new_resume_is_complete_unless_the_upload_says_otherwise(test_db_session, tenants) -> None:
    tenant_id, _ = tenants
    employee = _employee(tenant_id, "candidate")
    imported = Resume(id=uuid.uuid4(), employee_id=employee.id)
    uploaded = Resume(id=uuid.uuid4(), employee_id=employee.id, processing_status="pending")
    test_db_session.add(employee)
    await test_db_session.flush()

    assert not await _rejected(test_db_session, imported, uploaded)
    await test_db_session.refresh(imported)
    assert imported.processing_status == "completed"
    assert imported.created_at is not None
    assert await _rejected(test_db_session, Resume(employee_id=employee.id, processing_status="done"))


@pytest.mark.asyncio
async def test_job_starts_queued_and_its_idempotency_key_is_unique_per_tenant(test_db_session, tenants) -> None:
    tenant_id, other_tenant_id = tenants
    job = Job(id=uuid.uuid4(), tenant_id=tenant_id, type="parse_and_predict", idempotency_key="key-1")

    assert not await _rejected(test_db_session, job)
    await test_db_session.refresh(job)
    assert (job.status, job.attempts, job.error_code, job.finished_at) == ("queued", 0, None, None)
    assert job.available_at is not None

    def another(tenant: uuid.UUID, key: str | None, **values: object) -> Job:
        return Job(tenant_id=tenant, type="parse_and_predict", idempotency_key=key, **values)

    assert await _rejected(test_db_session, another(tenant_id, "key-1"))
    # The same key of another tenant is another request.
    assert not await _rejected(test_db_session, another(other_tenant_id, "key-1"))
    # Requests without a key are never deduplicated.
    assert not await _rejected(test_db_session, another(tenant_id, None), another(tenant_id, None))
    assert await _rejected(test_db_session, another(tenant_id, "key-2", status="paused"))
    assert await _rejected(test_db_session, another(tenant_id, "key-3", attempts=-1))


@pytest.mark.asyncio
async def test_prediction_may_reference_only_an_existing_vacancy(test_db_session, tenants) -> None:
    tenant_id, _ = tenants
    employee = _employee(tenant_id, "candidate")
    resume = Resume(id=uuid.uuid4(), employee_id=employee.id)
    vacancy = Vacancy(id=uuid.uuid4(), tenant_id=tenant_id, title="Backend engineer")
    test_db_session.add_all([employee, vacancy])
    await test_db_session.flush()
    test_db_session.add(resume)
    await test_db_session.flush()

    def prediction(vacancy_id: uuid.UUID | None) -> Prediction:
        return Prediction(employee_id=employee.id, resume_id=resume.id, vacancy_id=vacancy_id)

    assert not await _rejected(test_db_session, prediction(vacancy.id))
    # Records made before Epic 2 have no vacancy.
    assert not await _rejected(test_db_session, prediction(None))
    assert await _rejected(test_db_session, prediction(uuid.uuid4()))
