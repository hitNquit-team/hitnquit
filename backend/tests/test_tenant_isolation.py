"""A token of one tenant never reaches a record of another tenant.

Every such request must end in 404 with the same body as a request for a
record that does not exist, so the answer does not reveal that the record is
there. Tickets that add endpoints add their cases to this module.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.db.models import Job, Prediction
from tests.conftest import make_pdf, stored_files

_PREDICTIONS = "/api/v1/predictions"
_UPLOAD = "/api/v1/resumes/upload"


def _payload(scenario: dict, **overrides: uuid.UUID) -> dict:
    payload = {
        "employee_id": str(scenario["candidate_id"]),
        "resume_id": str(scenario["resume_id"]),
        "vacancy_id": str(scenario["vacancy_id"]),
        "candidate_embedding": scenario["candidate_embedding"],
    }
    payload.update({key: str(value) for key, value in overrides.items()})
    return payload


def _without_request_id(body: dict) -> dict:
    error = dict(body["error"])
    error.pop("request_id")
    return error


async def _prediction_count(session) -> int:
    return await session.scalar(select(func.count()).select_from(Prediction))


@pytest.mark.asyncio
async def test_prediction_of_another_tenant_reads_as_not_found(
    api_client,
    auth_headers,
    prediction_scenario,
) -> None:
    scenario = await prediction_scenario()
    created = await api_client.post(f"{_PREDICTIONS}/test-model2", json=_payload(scenario))
    assert created.status_code == 200
    prediction_id = created.json()["prediction_id"]

    foreign = await api_client.get(
        f"{_PREDICTIONS}/{prediction_id}",
        headers=auth_headers(scenario["other_tenant_id"]),
    )
    missing = await api_client.get(
        f"{_PREDICTIONS}/{uuid.uuid4()}",
        headers=auth_headers(scenario["other_tenant_id"]),
    )

    assert foreign.status_code == missing.status_code == 404
    assert _without_request_id(foreign.json()) == _without_request_id(missing.json())
    assert foreign.json()["error"]["code"] == "NOT_FOUND"
    # The owner still reads it.
    assert (await api_client.get(f"{_PREDICTIONS}/{prediction_id}")).status_code == 200


@pytest.mark.asyncio
async def test_candidate_of_another_tenant_cannot_be_predicted(
    api_client,
    auth_headers,
    prediction_scenario,
    test_db_session,
) -> None:
    scenario = await prediction_scenario()
    other_tenant = auth_headers(scenario["other_tenant_id"])

    # A token of the other tenant with a vacancy it owns, but our candidate.
    foreign = await api_client.post(
        f"{_PREDICTIONS}/test-model2",
        json=_payload(scenario, vacancy_id=scenario["other_vacancy_id"]),
        headers=other_tenant,
    )
    missing = await api_client.post(
        f"{_PREDICTIONS}/test-model2",
        json=_payload(scenario, vacancy_id=scenario["other_vacancy_id"], employee_id=uuid.uuid4()),
        headers=other_tenant,
    )

    assert foreign.status_code == missing.status_code == 404
    assert _without_request_id(foreign.json()) == _without_request_id(missing.json())
    assert await _prediction_count(test_db_session) == 0


@pytest.mark.asyncio
async def test_vacancy_of_another_tenant_cannot_be_used(
    api_client,
    prediction_scenario,
    test_db_session,
) -> None:
    scenario = await prediction_scenario()

    foreign = await api_client.post(
        f"{_PREDICTIONS}/test-model2",
        json=_payload(scenario, vacancy_id=scenario["other_vacancy_id"]),
    )
    missing = await api_client.post(
        f"{_PREDICTIONS}/test-model2",
        json=_payload(scenario, vacancy_id=uuid.uuid4()),
    )

    assert foreign.status_code == missing.status_code == 404
    assert _without_request_id(foreign.json()) == _without_request_id(missing.json())
    assert foreign.json()["error"]["message"] == "Vacancy not found for the authorized tenant."
    assert await _prediction_count(test_db_session) == 0


@pytest.mark.asyncio
async def test_tenant_in_the_request_cannot_override_the_token(
    api_client,
    prediction_scenario,
    test_db_session,
) -> None:
    scenario = await prediction_scenario()
    body = {**_payload(scenario), "tenant_id": str(scenario["other_tenant_id"])}

    in_body = await api_client.post(f"{_PREDICTIONS}/test-model2", json=body)
    assert in_body.status_code == 422
    assert await _prediction_count(test_db_session) == 0

    created = await api_client.post(f"{_PREDICTIONS}/test-model2", json=_payload(scenario))
    assert created.status_code == 200
    # A tenant_id query parameter is not part of the contract and changes nothing:
    # the record is still read with the token's tenant.
    in_query = await api_client.get(
        f"{_PREDICTIONS}/{created.json()['prediction_id']}",
        params={"tenant_id": str(scenario["other_tenant_id"])},
    )
    assert in_query.status_code == 200


@pytest.mark.asyncio
async def test_job_of_another_tenant_reads_as_not_found(
    api_client,
    auth_headers,
    prediction_scenario,
    file_storage,
) -> None:
    scenario = await prediction_scenario()
    uploaded = await api_client.post(
        _UPLOAD,
        files={"file": ("resume.pdf", make_pdf(), "application/pdf")},
        data={"vacancy_id": str(scenario["vacancy_id"])},
    )
    assert uploaded.status_code == 202
    job_id = uploaded.json()["job_id"]
    other_tenant = auth_headers(scenario["other_tenant_id"])

    foreign = await api_client.get(f"/api/v1/jobs/{job_id}", headers=other_tenant)
    missing = await api_client.get(f"/api/v1/jobs/{uuid.uuid4()}", headers=other_tenant)

    assert foreign.status_code == missing.status_code == 404
    assert _without_request_id(foreign.json()) == _without_request_id(missing.json())
    assert (await api_client.get(f"/api/v1/jobs/{job_id}")).status_code == 200


@pytest.mark.asyncio
async def test_resume_cannot_be_uploaded_for_a_vacancy_of_another_tenant(
    api_client,
    prediction_scenario,
    test_db_session,
    file_storage,
) -> None:
    scenario = await prediction_scenario()

    def upload(vacancy_id: uuid.UUID):
        return api_client.post(
            _UPLOAD,
            files={"file": ("resume.pdf", make_pdf(), "application/pdf")},
            data={"vacancy_id": str(vacancy_id)},
        )

    foreign = await upload(scenario["other_vacancy_id"])
    missing = await upload(uuid.uuid4())

    assert foreign.status_code == missing.status_code == 404
    assert _without_request_id(foreign.json()) == _without_request_id(missing.json())
    assert await test_db_session.scalar(select(func.count()).select_from(Job)) == 0
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_idempotency_key_of_another_tenant_reveals_nothing(
    api_client,
    auth_headers,
    prediction_scenario,
    file_storage,
) -> None:
    """The same key and the same file from another tenant is simply a new upload."""
    scenario = await prediction_scenario()
    data = make_pdf()

    ours = await api_client.post(
        _UPLOAD,
        files={"file": ("resume.pdf", data, "application/pdf")},
        data={"vacancy_id": str(scenario["vacancy_id"])},
        headers={"Idempotency-Key": "same-key"},
    )
    theirs = await api_client.post(
        _UPLOAD,
        files={"file": ("resume.pdf", data, "application/pdf")},
        data={"vacancy_id": str(scenario["other_vacancy_id"])},
        headers={"Idempotency-Key": "same-key", **auth_headers(scenario["other_tenant_id"])},
    )

    assert ours.status_code == theirs.status_code == 202
    assert ours.json()["job_id"] != theirs.json()["job_id"]
    assert ours.json()["employee_id"] != theirs.json()["employee_id"]
