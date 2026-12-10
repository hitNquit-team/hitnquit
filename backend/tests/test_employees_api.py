"""GET /api/v1/employees/{id}: the normalised profile, never the resume itself."""
from __future__ import annotations

import json
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.db.models import Employee, Resume
from app.schemas.employees import EMPLOYEE_PROFILE_EXAMPLES, EmployeeProfileResponse
from app.schemas.errors import ErrorResponse
from app.schemas.profile import ParsedProfileV1, ParsedRoleV1
from app.services.resume_profiles import store_parsed_profile
from tests.conftest import make_pdf

UPLOAD_PATH = "/api/v1/resumes/upload"
MODEL_ID = "test/hashing-bag-of-words@1"

PROFILE = ParsedProfileV1(
    parser_version="stand-in-parser-v1",
    headline="Account Manager",
    hard_skills=["CRM", "Excel"],
    roles=[ParsedRoleV1(title="Account Manager", duration_months=30, is_current=True)],
    total_experience_months=30,
)


@pytest_asyncio.fixture
async def uploaded(api_client, prediction_scenario, file_storage, test_db_session):
    """A scenario with one uploaded resume that nothing has processed yet."""
    scenario = await prediction_scenario()
    response = await api_client.post(
        UPLOAD_PATH,
        files={"file": ("Jane Doe CV.pdf", make_pdf(b"Jane Doe, jane@example.test"), "application/pdf")},
        data={"vacancy_id": str(scenario["vacancy_id"])},
    )
    assert response.status_code == 202
    return {**scenario, "uploaded_id": uuid.UUID(response.json()["employee_id"])}


async def _resume_of(session, employee_id: uuid.UUID) -> Resume:
    return await session.scalar(select(Resume).where(Resume.employee_id == employee_id))


async def _read(client, employee_id: object, **kwargs) -> dict:
    response = await client.get(f"/api/v1/employees/{employee_id}", **kwargs)
    assert response.status_code == 200, response.text
    EmployeeProfileResponse.model_validate(response.json())
    return response.json()


@pytest.mark.asyncio
async def test_candidate_whose_resume_waits_for_the_worker_has_no_profile_yet(api_client, uploaded) -> None:
    body = await _read(api_client, uploaded["uploaded_id"])

    assert body == {
        "employee_id": str(uploaded["uploaded_id"]),
        "status": "candidate",
        "processing_status": "pending",
        "profile": None,
        "parser_version": None,
        "profile_text_version": None,
        "embedding_model": None,
        "resume_created_at": body["resume_created_at"],
    }
    assert body["resume_created_at"]


@pytest.mark.asyncio
async def test_processed_resume_is_returned_as_a_normalised_profile(api_client, uploaded, test_db_session) -> None:
    resume = await _resume_of(test_db_session, uploaded["uploaded_id"])
    store_parsed_profile(resume, PROFILE)
    resume.profile_text = "Position: Sales Executive\nSkills: CRM, Excel"
    resume.profile_text_version = "profile-text-v2"
    resume.embedding = [1.0] + [0.0] * 383
    resume.embedding_model = MODEL_ID
    resume.processing_status = "completed"
    await test_db_session.commit()

    body = await _read(api_client, uploaded["uploaded_id"])

    assert body["processing_status"] == "completed"
    assert ParsedProfileV1.model_validate(body["profile"]) == PROFILE
    assert body["parser_version"] == "stand-in-parser-v1"
    assert body["profile_text_version"] == "profile-text-v2"
    assert body["embedding_model"] == MODEL_ID


@pytest.mark.asyncio
async def test_answer_has_nothing_of_the_original_resume(api_client, uploaded, test_db_session) -> None:
    resume = await _resume_of(test_db_session, uploaded["uploaded_id"])
    store_parsed_profile(resume, PROFILE)
    await test_db_session.commit()

    response = await api_client.get(f"/api/v1/employees/{uploaded['uploaded_id']}")

    assert set(response.json()) == set(EmployeeProfileResponse.model_fields)
    text = response.text
    # Neither the file, nor where it is, nor what it was called, nor its text.
    for forbidden in (resume.storage_key, resume.file_sha256, "Jane", "jane@example.test", "CV.pdf", "%PDF"):
        assert forbidden not in text
    for name in ("storage_key", "file_sha256", "mime_type", "source_uri", "profile_text\"", "embedding\""):
        assert name not in text


@pytest.mark.asyncio
async def test_failed_processing_is_visible_without_a_profile(api_client, uploaded, test_db_session) -> None:
    resume = await _resume_of(test_db_session, uploaded["uploaded_id"])
    resume.processing_status = "failed"
    await test_db_session.commit()

    body = await _read(api_client, uploaded["uploaded_id"])

    assert (body["processing_status"], body["profile"]) == ("failed", None)


@pytest.mark.asyncio
async def test_historical_employee_without_a_parsed_profile_is_still_readable(
    api_client, prediction_scenario, test_db_session
) -> None:
    scenario = await prediction_scenario()
    resume = await test_db_session.get(Resume, scenario["resume_id"])
    # What rows written before parsed-profile-v1 hold in the same column.
    resume.parsed_skills = {"skills": ["python"]}
    await test_db_session.commit()

    body = await _read(api_client, scenario["candidate_id"])

    assert body["profile"] is None
    assert body["processing_status"] == "completed"


@pytest.mark.asyncio
async def test_person_without_any_resume_has_only_a_status(
    api_client, prediction_scenario, tenant_id, test_db_session
) -> None:
    # prediction_scenario creates the tenant the employee belongs to.
    employee = Employee(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        status="active",
        source_dataset="test",
        source_record_id="no-resume",
    )
    test_db_session.add(employee)
    await test_db_session.commit()

    body = await _read(api_client, employee.id)

    assert body == {
        "employee_id": str(employee.id),
        "status": "active",
        "processing_status": None,
        "profile": None,
        "parser_version": None,
        "profile_text_version": None,
        "embedding_model": None,
        "resume_created_at": None,
    }


@pytest.mark.asyncio
async def test_every_role_may_read_a_profile(api_client, uploaded, auth_headers) -> None:
    for role in ("admin", "hr_manager", "analyst", "viewer"):
        await _read(api_client, uploaded["uploaded_id"], headers=auth_headers(role=role))


@pytest.mark.asyncio
async def test_person_of_another_tenant_reads_like_one_that_does_not_exist(
    api_client, uploaded, auth_headers, other_tenant_id
) -> None:
    foreign = await api_client.get(
        f"/api/v1/employees/{uploaded['uploaded_id']}",
        headers=auth_headers(tenant=other_tenant_id),
    )
    missing = await api_client.get(f"/api/v1/employees/{uuid.uuid4()}")

    assert foreign.status_code == missing.status_code == 404
    foreign_error = ErrorResponse.model_validate(foreign.json()).error
    missing_error = ErrorResponse.model_validate(missing.json()).error
    assert (foreign_error.code, foreign_error.message) == (missing_error.code, missing_error.message)
    assert foreign_error.code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_profile_is_not_readable_without_a_token(anonymous_client, uploaded) -> None:
    response = await anonymous_client.get(f"/api/v1/employees/{uploaded['uploaded_id']}")

    assert response.status_code == 401
    assert ErrorResponse.model_validate(response.json()).error.code == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_identifier_that_is_not_a_uuid_is_a_validation_error(api_client) -> None:
    response = await api_client.get("/api/v1/employees/not-a-uuid")

    assert response.status_code == 422
    assert ErrorResponse.model_validate(response.json()).error.code == "VALIDATION_ERROR"


def test_documented_examples_match_the_schema() -> None:
    for example in EMPLOYEE_PROFILE_EXAMPLES.values():
        parsed = EmployeeProfileResponse.model_validate(example["value"])
        assert json.loads(parsed.model_dump_json()) == example["value"]
