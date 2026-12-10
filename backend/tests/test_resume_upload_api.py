"""POST /api/v1/resumes/upload: store the original, queue the job, answer 202."""
from __future__ import annotations

import hashlib
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.core.request_id import REQUEST_ID_HEADER
from app.db.models import Employee, Job, Resume
from app.main import app
from app.schemas.errors import ErrorResponse
from app.services import resume_upload
from app.services.resume_files import DOCX_MIME_TYPE, PDF_MIME_TYPE
from tests.conftest import make_docx, make_pdf, make_zip, stored_files

UPLOAD_PATH = "/api/v1/resumes/upload"
FIVE_MEBIBYTES = 5 * 1024 * 1024


async def _upload(
    client,
    data: bytes,
    vacancy_id: object,
    *,
    key: str | None = None,
    filename: str = "resume.pdf",
    content_type: str = "application/pdf",
    headers: dict[str, str] | None = None,
):
    request_headers = dict(headers or {})
    if key is not None:
        request_headers["Idempotency-Key"] = key
    return await client.post(
        UPLOAD_PATH,
        files={"file": (filename, data, content_type)},
        data={"vacancy_id": str(vacancy_id)},
        headers=request_headers,
    )


async def _counts(session) -> dict[str, int]:
    return {
        "candidates": await session.scalar(
            select(func.count()).select_from(Employee).where(Employee.status == "candidate")
        ),
        "uploaded_resumes": await session.scalar(
            select(func.count()).select_from(Resume).where(Resume.storage_key.is_not(None))
        ),
        "jobs": await session.scalar(select(func.count()).select_from(Job)),
    }


def _assert_error(response, status_code: int, code: str) -> dict:
    assert response.status_code == status_code, response.text
    assert ErrorResponse.model_validate(response.json()).error.code == code
    return response.json()["error"]


@pytest_asyncio.fixture
async def scenario(prediction_scenario):
    """Two tenants with vacancies; the client acts for the local one."""
    return await prediction_scenario()


@pytest.mark.asyncio
async def test_pdf_upload_is_stored_and_queued(api_client, scenario, test_db_session, file_storage) -> None:
    data = make_pdf(b"Jane Doe, senior engineer")
    request_id = str(uuid.uuid4())

    response = await _upload(api_client, data, scenario["vacancy_id"], headers={REQUEST_ID_HEADER: request_id})

    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"job_id", "employee_id", "status"}
    assert body["status"] == "queued"
    assert response.headers["location"] == f"/api/v1/jobs/{body['job_id']}"

    job = await test_db_session.get(Job, uuid.UUID(body["job_id"]))
    assert (job.type, job.status, job.attempts, job.error_code) == ("parse_and_predict", "queued", 0, None)
    assert (job.tenant_id, job.vacancy_id) == (scenario["tenant_id"], scenario["vacancy_id"])
    assert (job.idempotency_key, job.prediction_id) == (None, None)
    # The job remembers the request that created it, to join API and worker logs.
    assert str(job.request_id) == request_id

    employee = await test_db_session.get(Employee, uuid.UUID(body["employee_id"]))
    assert (employee.tenant_id, employee.status) == (scenario["tenant_id"], "candidate")

    resume = await test_db_session.get(Resume, job.resume_id)
    assert resume.employee_id == employee.id
    assert resume.processing_status == "pending"
    assert resume.mime_type == PDF_MIME_TYPE
    assert resume.file_sha256 == hashlib.sha256(data).hexdigest()
    assert resume.storage_key == f"{scenario['tenant_id']}/{resume.id}"
    # Nothing is parsed by the upload itself.
    assert (resume.profile_text, resume.parsed_skills, resume.embedding) == (None, None, None)

    assert await file_storage.read(resume.storage_key) == data
    assert len(stored_files(file_storage)) == 1


@pytest.mark.asyncio
async def test_type_comes_from_the_content_not_from_what_the_client_declares(
    api_client,
    scenario,
    test_db_session,
    file_storage,
) -> None:
    response = await _upload(
        api_client,
        make_docx(),
        scenario["vacancy_id"],
        filename="resume.pdf",
        content_type="application/pdf",
    )

    assert response.status_code == 202
    job = await test_db_session.get(Job, uuid.UUID(response.json()["job_id"]))
    resume = await test_db_session.get(Resume, job.resume_id)
    assert resume.mime_type == DOCX_MIME_TYPE


@pytest.mark.asyncio
async def test_file_name_is_not_kept_anywhere(api_client, scenario, test_db_session, file_storage) -> None:
    """The name of a resume file is usually the name of a person."""
    response = await _upload(api_client, make_pdf(), scenario["vacancy_id"], filename="Jane-Doe-CV.pdf")

    assert response.status_code == 202
    assert "Jane" not in response.text
    job = await test_db_session.get(Job, uuid.UUID(response.json()["job_id"]))
    resume = await test_db_session.get(Resume, job.resume_id)
    employee = await test_db_session.get(Employee, resume.employee_id)
    for row in (job, resume, employee):
        values = [str(getattr(row, column.name)) for column in row.__table__.columns]
        assert not any("Jane" in value for value in values)
    assert not any("Jane" in path.name for path in stored_files(file_storage))


@pytest.mark.asyncio
async def test_repeated_request_with_the_same_key_returns_the_same_job_and_creates_nothing(
    api_client,
    scenario,
    test_db_session,
    file_storage,
) -> None:
    data = make_pdf()
    key = str(uuid.uuid4())

    first = await _upload(api_client, data, scenario["vacancy_id"], key=key)
    after_first = await _counts(test_db_session)
    second = await _upload(api_client, data, scenario["vacancy_id"], key=key)
    third = await _upload(api_client, data, scenario["vacancy_id"], key=key)

    assert first.status_code == second.status_code == third.status_code == 202
    assert first.json() == second.json() == third.json()
    assert second.headers["location"] == first.headers["location"]
    assert after_first == {"candidates": 1, "uploaded_resumes": 1, "jobs": 1}
    assert await _counts(test_db_session) == after_first
    assert len(stored_files(file_storage)) == 1


@pytest.mark.asyncio
async def test_repeated_request_reports_what_the_job_has_reached(
    api_client,
    scenario,
    test_db_session,
    file_storage,
) -> None:
    data = make_pdf()
    first = await _upload(api_client, data, scenario["vacancy_id"], key="retry-1")
    job = await test_db_session.get(Job, uuid.UUID(first.json()["job_id"]))
    job.status = "failed"
    job.error_code = "INTERNAL_ERROR"
    await test_db_session.commit()

    second = await _upload(api_client, data, scenario["vacancy_id"], key="retry-1")

    assert second.status_code == 202
    assert second.json() == {**first.json(), "status": "failed"}


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["file", "vacancy"])
async def test_key_of_another_upload_is_a_conflict(
    api_client,
    scenario,
    test_db_session,
    file_storage,
    changed: str,
) -> None:
    await _upload(api_client, make_pdf(b"first"), scenario["vacancy_id"], key="key-1")
    before = await _counts(test_db_session)

    response = await _upload(
        api_client,
        make_pdf(b"second") if changed == "file" else make_pdf(b"first"),
        scenario["second_vacancy_id"] if changed == "vacancy" else scenario["vacancy_id"],
        key="key-1",
    )

    _assert_error(response, 409, "CONFLICT")
    assert await _counts(test_db_session) == before
    assert len(stored_files(file_storage)) == 1


@pytest.mark.asyncio
async def test_key_is_scoped_to_the_tenant(api_client, auth_headers, scenario, test_db_session, file_storage) -> None:
    data = make_pdf()

    ours = await _upload(api_client, data, scenario["vacancy_id"], key="shared-key")
    theirs = await _upload(
        api_client,
        data,
        scenario["other_vacancy_id"],
        key="shared-key",
        headers=auth_headers(scenario["other_tenant_id"]),
    )

    assert ours.status_code == theirs.status_code == 202
    assert ours.json()["job_id"] != theirs.json()["job_id"]
    assert (await _counts(test_db_session))["jobs"] == 2


@pytest.mark.asyncio
async def test_without_a_key_every_request_is_a_new_upload(api_client, scenario, test_db_session, file_storage) -> None:
    data = make_pdf()

    first = await _upload(api_client, data, scenario["vacancy_id"])
    second = await _upload(api_client, data, scenario["vacancy_id"])

    assert first.json()["job_id"] != second.json()["job_id"]
    assert first.json()["employee_id"] != second.json()["employee_id"]
    assert (await _counts(test_db_session))["jobs"] == 2
    assert len(stored_files(file_storage)) == 2


@pytest.mark.asyncio
async def test_concurrent_request_with_the_same_key_gets_the_job_that_was_created_first(
    api_client,
    scenario,
    test_db_session,
    file_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two requests pass the first look-up together; the unique key decides."""
    data = make_pdf()
    first = await _upload(api_client, data, scenario["vacancy_id"], key="race-1")
    before = await _counts(test_db_session)

    find = resume_upload.find_job_by_idempotency_key
    calls = 0

    async def find_nothing_at_first(*args, **kwargs):
        nonlocal calls
        calls += 1
        return None if calls == 1 else await find(*args, **kwargs)

    monkeypatch.setattr(resume_upload, "find_job_by_idempotency_key", find_nothing_at_first)
    second = await _upload(api_client, data, scenario["vacancy_id"], key="race-1")

    assert calls == 2
    assert second.status_code == 202
    assert second.json() == first.json()
    assert await _counts(test_db_session) == before
    assert len(stored_files(file_storage)) == 1


@pytest.mark.asyncio
async def test_file_of_exactly_the_limit_is_accepted_and_one_byte_more_is_not(
    api_client,
    scenario,
    test_db_session,
    file_storage,
) -> None:
    accepted = await _upload(api_client, make_pdf(size=FIVE_MEBIBYTES), scenario["vacancy_id"])
    before = await _counts(test_db_session)
    refused = await _upload(api_client, make_pdf(size=FIVE_MEBIBYTES + 1), scenario["vacancy_id"])

    assert accepted.status_code == 202
    error = _assert_error(refused, 413, "PAYLOAD_TOO_LARGE")
    assert str(FIVE_MEBIBYTES) in error["message"]
    assert await _counts(test_db_session) == before
    assert len(stored_files(file_storage)) == 1


@pytest.mark.asyncio
async def test_upload_limit_is_configurable(api_client, scenario, file_storage) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, max_upload_bytes=64)
    try:
        response = await _upload(api_client, make_pdf(size=65), scenario["vacancy_id"])
    finally:
        app.dependency_overrides.pop(get_settings, None)

    _assert_error(response, 413, "PAYLOAD_TOO_LARGE")
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("data", "filename", "content_type"),
    [
        pytest.param(b"Jane Doe\nSenior engineer", "resume.txt", "text/plain", id="plain text"),
        pytest.param(b"Jane Doe\nSenior engineer", "resume.pdf", "application/pdf", id="text declared as PDF"),
        pytest.param(b"\x89PNG\r\n\x1a\n" + b"\0" * 64, "scan.png", "image/png", id="image"),
        pytest.param(b"MZ\x90\x00" + b"\0" * 64, "resume.pdf.exe", "application/pdf", id="executable"),
        pytest.param(make_zip({"resume.txt": b"hello"}), "resume.docx", "application/zip", id="archive"),
        pytest.param(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64, "resume.doc", "application/msword", id="DOC"),
    ],
)
async def test_file_that_is_not_pdf_or_docx_is_refused(
    api_client,
    scenario,
    test_db_session,
    file_storage,
    data: bytes,
    filename: str,
    content_type: str,
) -> None:
    before = await _counts(test_db_session)

    response = await _upload(api_client, data, scenario["vacancy_id"], filename=filename, content_type=content_type)

    _assert_error(response, 415, "UNSUPPORTED_MEDIA_TYPE")
    assert await _counts(test_db_session) == before
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_empty_file_is_refused(api_client, scenario, test_db_session, file_storage) -> None:
    before = await _counts(test_db_session)

    response = await _upload(api_client, b"", scenario["vacancy_id"])

    error = _assert_error(response, 422, "VALIDATION_ERROR")
    assert error["message"] == "The file is empty."
    assert await _counts(test_db_session) == before
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_missing_or_malformed_fields_are_reported(api_client, scenario, file_storage) -> None:
    file = {"file": ("resume.pdf", make_pdf(), "application/pdf")}
    vacancy = {"vacancy_id": str(scenario["vacancy_id"])}

    no_file = await api_client.post(UPLOAD_PATH, data=vacancy)
    no_vacancy = await api_client.post(UPLOAD_PATH, files=file)
    bad_vacancy = await api_client.post(UPLOAD_PATH, files=file, data={"vacancy_id": "not-a-uuid"})

    for response, location in (
        (no_file, ["body", "file"]),
        (no_vacancy, ["body", "vacancy_id"]),
        (bad_vacancy, ["body", "vacancy_id"]),
    ):
        error = _assert_error(response, 422, "VALIDATION_ERROR")
        assert [item["loc"] for item in error["details"]] == [location]
    assert "not-a-uuid" not in bad_vacancy.text
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key",
    [
        pytest.param("", id="empty"),
        pytest.param("a" * 129, id="too long"),
        pytest.param("two words", id="space"),
        pytest.param("key/../../x", id="path characters"),
        pytest.param("key;drop", id="punctuation"),
    ],
)
async def test_malformed_idempotency_key_is_refused(api_client, scenario, file_storage, key: str) -> None:
    response = await _upload(api_client, make_pdf(), scenario["vacancy_id"], key=key)

    error = _assert_error(response, 422, "VALIDATION_ERROR")
    assert [item["loc"] for item in error["details"]] == [["header", "Idempotency-Key"]]
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_vacancy_must_be_the_callers(api_client, scenario, test_db_session, file_storage) -> None:
    before = await _counts(test_db_session)

    foreign = await _upload(api_client, make_pdf(), scenario["other_vacancy_id"])
    missing = await _upload(api_client, make_pdf(), uuid.uuid4())

    for response in (foreign, missing):
        _assert_error(response, 404, "NOT_FOUND")
    assert foreign.json()["error"]["message"] == missing.json()["error"]["message"]
    assert await _counts(test_db_session) == before
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["analyst", "viewer"])
async def test_read_only_roles_may_not_upload(
    api_client,
    auth_headers,
    scenario,
    test_db_session,
    file_storage,
    role: str,
) -> None:
    before = await _counts(test_db_session)

    response = await _upload(
        api_client,
        make_pdf(),
        scenario["vacancy_id"],
        headers=auth_headers(scenario["tenant_id"], role),
    )

    _assert_error(response, 403, "FORBIDDEN")
    assert await _counts(test_db_session) == before
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_anonymous_upload_is_refused_before_the_file_is_looked_at(anonymous_client, file_storage) -> None:
    response = await _upload(anonymous_client, make_pdf(), uuid.uuid4())

    _assert_error(response, 401, "UNAUTHORIZED")
    assert stored_files(file_storage) == []


@pytest.mark.asyncio
async def test_storage_failure_leaves_no_records(
    api_client,
    scenario,
    test_db_session,
    file_storage,
    monkeypatch,
) -> None:
    before = await _counts(test_db_session)

    async def disk_full(key: str, data: bytes) -> None:
        raise OSError(28, "No space left on device: /var/lib/hitnquit/resumes")

    monkeypatch.setattr(file_storage, "save", disk_full)
    response = await _upload(api_client, make_pdf(), scenario["vacancy_id"], key="disk-full")

    error = _assert_error(response, 503, "PERSISTENCE_ERROR")
    assert error["message"] == "The upload could not be saved."
    assert "/var/lib" not in response.text
    assert await _counts(test_db_session) == before
    # The key is free again: the caller can retry with it.
    monkeypatch.undo()
    assert (await _upload(api_client, make_pdf(), scenario["vacancy_id"], key="disk-full")).status_code == 202


@pytest.mark.asyncio
async def test_failed_commit_removes_the_stored_file(
    api_client,
    scenario,
    test_db_session,
    file_storage,
    monkeypatch,
) -> None:
    before = await _counts(test_db_session)

    async def connection_lost() -> None:
        raise SQLAlchemyError("connection to the database was lost")

    with monkeypatch.context() as patch:
        patch.setattr(test_db_session, "commit", connection_lost)
        response = await _upload(api_client, make_pdf(), scenario["vacancy_id"])

    _assert_error(response, 503, "PERSISTENCE_ERROR")
    assert stored_files(file_storage) == []
    assert await _counts(test_db_session) == before
