"""GET /api/v1/jobs/{job_id}: what a client sees while a resume is processed."""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func

from app.db.models import Job
from app.schemas.errors import ErrorResponse
from app.schemas.jobs import JobResponse
from tests.conftest import make_pdf

UPLOAD_PATH = "/api/v1/resumes/upload"


@pytest_asyncio.fixture
async def uploaded(api_client, prediction_scenario, file_storage, test_db_session):
    """A scenario with one uploaded resume and its queued job."""
    scenario = await prediction_scenario()
    response = await api_client.post(
        UPLOAD_PATH,
        files={"file": ("resume.pdf", make_pdf(), "application/pdf")},
        data={"vacancy_id": str(scenario["vacancy_id"])},
    )
    assert response.status_code == 202
    job = await test_db_session.get(Job, uuid.UUID(response.json()["job_id"]))
    return {**scenario, "job": job, "upload": response.json()}


async def _read(client, job_id: object, **kwargs) -> dict:
    response = await client.get(f"/api/v1/jobs/{job_id}", **kwargs)
    assert response.status_code == 200, response.text
    JobResponse.model_validate(response.json())
    return response.json()


@pytest.mark.asyncio
async def test_queued_job_has_no_result_yet(api_client, uploaded) -> None:
    body = await _read(api_client, uploaded["job"].id)

    assert body == {
        "job_id": uploaded["upload"]["job_id"],
        "type": "parse_and_predict",
        "status": "queued",
        "employee_id": uploaded["upload"]["employee_id"],
        "vacancy_id": str(uploaded["vacancy_id"]),
        "attempts": 0,
        "error_code": None,
        "prediction": None,
        "created_at": body["created_at"],
        "updated_at": body["updated_at"],
        "finished_at": None,
    }
    assert body["created_at"]


@pytest.mark.asyncio
async def test_error_of_an_attempt_is_not_shown_while_the_job_may_still_succeed(
    api_client,
    uploaded,
    test_db_session,
) -> None:
    job = uploaded["job"]
    job.status, job.attempts, job.error_code = "queued", 1, "INTERNAL_ERROR"
    await test_db_session.commit()

    body = await _read(api_client, job.id)

    assert (body["status"], body["attempts"], body["error_code"]) == ("queued", 1, None)


@pytest.mark.asyncio
async def test_failed_job_shows_its_error_code(api_client, uploaded, test_db_session) -> None:
    job = uploaded["job"]
    job.status, job.attempts, job.error_code, job.finished_at = "failed", 3, "WORKER_TIMEOUT", func.now()
    await test_db_session.commit()

    body = await _read(api_client, job.id)

    assert (body["status"], body["attempts"], body["error_code"]) == ("failed", 3, "WORKER_TIMEOUT")
    assert body["prediction"] is None
    assert body["finished_at"] is not None


@pytest.mark.asyncio
async def test_completed_job_carries_the_prediction_as_the_prediction_endpoint_returns_it(
    api_client,
    uploaded,
    test_db_session,
) -> None:
    created = await api_client.post(
        "/api/v1/predictions/test-model2",
        json={
            "employee_id": str(uploaded["candidate_id"]),
            "resume_id": str(uploaded["resume_id"]),
            "vacancy_id": str(uploaded["vacancy_id"]),
            "candidate_embedding": uploaded["candidate_embedding"],
        },
    )
    assert created.status_code == 200
    job = uploaded["job"]
    job.status, job.attempts, job.finished_at = "completed", 1, func.now()
    job.prediction_id = uuid.UUID(created.json()["prediction_id"])
    await test_db_session.commit()

    body = await _read(api_client, job.id)
    prediction = await api_client.get(f"/api/v1/predictions/{job.prediction_id}")

    assert (body["status"], body["error_code"]) == ("completed", None)
    assert body["prediction"] == prediction.json() == created.json()


@pytest.mark.asyncio
async def test_read_only_role_may_follow_a_job(api_client, auth_headers, uploaded) -> None:
    body = await _read(api_client, uploaded["job"].id, headers=auth_headers(uploaded["tenant_id"], "viewer"))

    assert body["status"] == "queued"


@pytest.mark.asyncio
async def test_job_id_must_be_a_uuid(api_client) -> None:
    response = await api_client.get("/api/v1/jobs/not-a-uuid")

    assert response.status_code == 422
    assert ErrorResponse.model_validate(response.json()).error.code == "VALIDATION_ERROR"
