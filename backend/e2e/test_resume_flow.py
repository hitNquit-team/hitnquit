"""Upload -> job -> prediction on a running docker-compose stack.

Every test talks to the real API, the real worker with the real parser and
embedding model, and the database the seed filled with the HR datasets.
"""
from __future__ import annotations

import statistics
import time
import uuid

import pytest

from app.schemas.employees import EmployeeProfileResponse
from app.schemas.errors import ErrorResponse
from app.schemas.jobs import JobResponse, ResumeUploadAccepted
from app.schemas.prediction import Model2PredictionResponse

# Acceptance thresholds of Epic 2 (docs/EPIC2_RESULTS.md records what was measured).
UPLOAD_P95_LIMIT_MS = 500
JOB_P95_LIMIT_S = 30
MINIMUM_NEIGHBORS = 3
# Uploads timed for the p95 of the endpoint; six resumes are too few for one.
UPLOAD_SAMPLES = 30
# The criterion speaks of files of up to 5 MB: also time the largest file the API accepts.
UPLOAD_LIMIT_BYTES = 5 * 1024 * 1024
LARGE_UPLOAD_SAMPLES = 10

DEV_RESUMES = (
    "dev/r01_software.pdf",
    "dev/r02_sales.pdf",
    "dev/r03_healthcare.pdf",
    "dev/r04_finance.docx",
    "dev/r05_laboratory.docx",
    "dev/r06_marketing.docx",
)
# Text that the upload sends as the file name; nothing may keep it.
FILE_NAME_WORDS = ("Jane", "Doe")


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, round(0.95 * len(ordered)) - 1)]


def _error(response) -> str:
    return ErrorResponse.model_validate(response.json()).error.code


@pytest.fixture(scope="module")
def processed(stack, history_tenant, history_vacancy, golden) -> list[dict]:
    """Every dev resume uploaded and processed once, with the measured times."""
    results = []
    for relative in DEV_RESUMES:
        started = time.perf_counter()
        response = stack.upload(history_tenant, history_vacancy, golden(relative), key=str(uuid.uuid4()))
        upload_ms = (time.perf_counter() - started) * 1000
        assert response.status_code == 202, response.text
        accepted = ResumeUploadAccepted.model_validate(response.json())
        job = stack.wait_for_job(history_tenant, str(accepted.job_id))
        results.append(
            {
                "resume": relative,
                "upload_ms": upload_ms,
                "job_seconds": time.perf_counter() - started,
                "accepted": response.json(),
                "job": job,
            }
        )
    return results


def test_uploaded_resumes_reach_completed_with_a_prediction_from_real_history(processed) -> None:
    for result in processed:
        job = JobResponse.model_validate(result["job"])
        assert (job.status, job.error_code) == ("completed", None), result["resume"]
        assert job.attempts == 1
        assert str(job.employee_id) == result["accepted"]["employee_id"]

        prediction = job.prediction
        assert prediction is not None and prediction.status == "completed", result["resume"]
        assert prediction.predicted_tenure is not None and prediction.predicted_tenure >= 0
        assert 0 <= prediction.risk_score <= 1
        assert 0 <= prediction.confidence <= 1
        evidence = prediction.evidence
        if hasattr(evidence, "model_dump"):
            evidence = evidence.model_dump()
        assert evidence["model_version"] == "weighted-neighbors-v2"
        assert len(evidence["neighbors"]) >= MINIMUM_NEIGHBORS


@pytest.fixture(scope="module")
def upload_times(stack, golden) -> dict[str, list[float]]:
    """Response times of repeated uploads to an organisation of their own, in ms.

    ``typical``: a resume of the golden set. ``largest``: the same file padded
    to the upload limit; what the worker makes of the padded file does not
    matter here.

    The very first request a freshly started API serves is slower (first
    database connection, first imports); ``processed`` has usually taken it.
    One more upload here is not timed, so that the samples hold warm requests
    only whichever fixture ran first.
    """
    tenant = stack.new_tenant()
    vacancy = stack.new_vacancy(tenant)
    path = golden("dev/r02_sales.pdf")
    resume = path.read_bytes()
    padded = resume + b"\0" * (UPLOAD_LIMIT_BYTES - len(resume))
    last_job = ""

    def timed(content: bytes) -> float:
        nonlocal last_job
        started = time.perf_counter()
        response = stack.upload(tenant, vacancy, path, key=str(uuid.uuid4()), content=content)
        elapsed = (time.perf_counter() - started) * 1000
        assert response.status_code == 202, response.text
        last_job = response.json()["job_id"]
        return elapsed

    timed(resume)
    times = {
        "typical": [timed(resume) for _ in range(UPLOAD_SAMPLES)],
        "largest": [timed(padded) for _ in range(LARGE_UPLOAD_SAMPLES)],
    }
    # Let the worker finish them, so that the next tests do not queue behind.
    stack.wait_for_job(tenant, last_job, timeout=300)
    return times


def test_upload_answers_and_jobs_finish_within_the_acceptance_times(processed, upload_times) -> None:
    first_uploads = [result["upload_ms"] for result in processed]
    job_seconds = [result["job_seconds"] for result in processed]
    print()
    for name, times in upload_times.items():
        print(
            f"upload, {name} file: p50 {statistics.median(times):.0f} ms, p95 {_p95(times):.0f} ms,"
            f" max {max(times):.0f} ms (n={len(times)})"
        )
    print(
        f"slowest of the first {len(first_uploads)} uploads of the run: {max(first_uploads):.0f} ms\n"
        f"upload to completed: p50 {statistics.median(job_seconds):.2f} s, p95 {_p95(job_seconds):.2f} s,"
        f" max {max(job_seconds):.2f} s (n={len(processed)})"
    )

    for name, times in upload_times.items():
        assert _p95(times) < UPLOAD_P95_LIMIT_MS, name
    assert _p95(job_seconds) < JOB_P95_LIMIT_S


def test_stored_prediction_is_readable_and_equal_to_the_one_in_the_job(stack, history_tenant, processed) -> None:
    for result in processed:
        in_job = result["job"]["prediction"]
        response = stack.client.get(
            f"/api/v1/predictions/{in_job['prediction_id']}",
            headers=stack.headers(history_tenant, "viewer"),
        )
        assert response.status_code == 200, response.text
        Model2PredictionResponse.model_validate(response.json())
        assert response.json() == in_job


def test_candidate_profile_is_normalised_and_has_nothing_personal(stack, history_tenant, processed) -> None:
    for result in processed:
        response = stack.client.get(
            f"/api/v1/employees/{result['accepted']['employee_id']}",
            headers=stack.headers(history_tenant, "viewer"),
        )
        assert response.status_code == 200, response.text
        profile = EmployeeProfileResponse.model_validate(response.json())

        assert (profile.status, profile.processing_status) == ("candidate", "completed")
        assert profile.profile is not None, result["resume"]
        assert profile.profile.hard_skills, result["resume"]
        assert profile.profile.roles, result["resume"]
        assert profile.profile_text_version == "profile-text-v2"
        assert profile.embedding_model and "@" in profile.embedding_model
        for word in FILE_NAME_WORDS:
            assert word not in response.text

        # The stored text that was vectorized: no contact data, no tenure.
        stored_text = stack.scalar(
            "SELECT profile_text FROM resumes WHERE employee_id = :id", id=result["accepted"]["employee_id"]
        )
        assert stored_text.startswith("Position: Sales Executive")
        assert "@" not in stored_text and "http" not in stored_text.lower()
        assert "tenure" not in stored_text.lower()


def test_candidate_and_history_share_the_template_and_the_model(stack, history_tenant) -> None:
    versions = stack.scalar(
        "SELECT count(DISTINCT (r.profile_text_version, r.embedding_model)) "
        "FROM resumes r JOIN employees e ON e.id = r.employee_id "
        "WHERE e.tenant_id = :t AND r.embedding IS NOT NULL",
        t=history_tenant,
    )
    with_tenure_in_text = stack.scalar(
        "SELECT count(*) FROM resumes r JOIN employees e ON e.id = r.employee_id "
        "WHERE e.tenant_id = :t AND r.profile_text ~* 'tenure|attrit'",
        t=history_tenant,
    )

    # One pair for seeded history and uploaded candidates alike.
    assert versions == 1
    assert with_tenure_in_text == 0


def test_repeating_an_upload_with_its_key_returns_the_same_job_and_adds_nothing(
    stack, history_tenant, history_vacancy, golden
) -> None:
    key = str(uuid.uuid4())
    path = golden("dev/r02_sales.pdf")
    first = stack.upload(history_tenant, history_vacancy, path, key=key)
    assert first.status_code == 202
    job = stack.wait_for_job(history_tenant, first.json()["job_id"])
    assert job["status"] == "completed"
    before = stack.counts(history_tenant)

    replays = [stack.upload(history_tenant, history_vacancy, path, key=key) for _ in range(3)]

    for replay in replays:
        assert replay.status_code == 202
        assert replay.json() == {**first.json(), "status": "completed"}
    assert stack.counts(history_tenant) == before
    # The worker has nothing new to do either.
    time.sleep(2)
    assert stack.counts(history_tenant) == before
    assert stack.job(history_tenant, first.json()["job_id"])["attempts"] == 1

    other_file = stack.upload(history_tenant, history_vacancy, golden("dev/r01_software.pdf"), key=key)
    assert (other_file.status_code, _error(other_file)) == (409, "CONFLICT")
    assert stack.counts(history_tenant) == before


def test_no_table_holds_a_duplicate_after_the_run(stack, history_tenant, processed) -> None:
    candidates = "employees e ON e.id = {alias}.employee_id WHERE e.tenant_id = :t AND e.status = 'candidate'"
    duplicates = {
        "jobs per idempotency key": "SELECT count(*) FROM (SELECT 1 FROM jobs WHERE tenant_id = :t "
                                    "AND idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING count(*) > 1) d",
        "jobs per resume": "SELECT count(*) FROM (SELECT 1 FROM jobs WHERE tenant_id = :t "
                           "GROUP BY resume_id HAVING count(*) > 1) d",
        "resumes per candidate": f"SELECT count(*) FROM (SELECT 1 FROM resumes r JOIN {candidates.format(alias='r')} "
                                 "GROUP BY e.id HAVING count(*) > 1) d",
        "predictions per job": f"SELECT count(*) FROM (SELECT 1 FROM predictions p JOIN {candidates.format(alias='p')} "
                               "GROUP BY p.resume_id HAVING count(*) > 1) d",
    }
    assert {name: int(stack.scalar(sql, t=history_tenant)) for name, sql in duplicates.items()} == dict.fromkeys(
        duplicates, 0
    )


def test_organisation_without_history_gets_insufficient_data_not_an_error(stack, empty_tenant, golden) -> None:
    vacancy = stack.new_vacancy(empty_tenant)

    response = stack.upload(empty_tenant, vacancy, golden("dev/r04_finance.docx"))
    assert response.status_code == 202
    job = stack.wait_for_job(empty_tenant, response.json()["job_id"])

    assert (job["status"], job["error_code"]) == ("completed", None)
    prediction = job["prediction"]
    assert prediction["status"] == "insufficient_data"
    metrics = ("predicted_tenure", "risk_score", "likely_reason", "confidence")
    assert [prediction[name] for name in metrics] == [None] * 4
    assert prediction["evidence"]["neighbors"] == []


@pytest.mark.parametrize(
    ("document", "code"),
    [
        ("edge/e03_scan_image_only.pdf", "UNREADABLE_DOCUMENT"),
        ("edge/e04_corrupt.pdf", "UNREADABLE_DOCUMENT"),
        ("edge/e06_not_a_resume_invoice.pdf", "PARSING_FAILED"),
        ("edge/e07_not_a_resume_minutes.docx", "PARSING_FAILED"),
    ],
)
def test_document_that_cannot_become_a_profile_fails_the_job_with_its_code(
    stack, empty_tenant, golden, document, code
) -> None:
    vacancy = stack.new_vacancy(empty_tenant)

    response = stack.upload(empty_tenant, vacancy, golden(document))
    assert response.status_code == 202, response.text
    job = stack.wait_for_job(empty_tenant, response.json()["job_id"])

    assert (job["status"], job["error_code"], job["prediction"]) == ("failed", code, None)
    # Another attempt would read the same document.
    assert job["attempts"] == 1
    profile = stack.client.get(
        f"/api/v1/employees/{response.json()['employee_id']}", headers=stack.headers(empty_tenant)
    ).json()
    assert (profile["processing_status"], profile["profile"]) == ("failed", None)
    assert stack.counts(empty_tenant)["predictions"] == 0


def test_upload_refuses_what_is_not_a_resume_file_before_anything_is_stored(stack, empty_tenant, golden) -> None:
    vacancy = stack.new_vacancy(empty_tenant)
    path = golden("dev/r01_software.pdf")

    empty = stack.upload(empty_tenant, vacancy, golden("edge/e01_empty.pdf"))
    text = stack.upload(empty_tenant, vacancy, path, content=b"a plain text file named like a resume")
    too_big = stack.upload(empty_tenant, vacancy, path, content=path.read_bytes() + b"\0" * (5 * 1024 * 1024))

    assert (empty.status_code, _error(empty)) == (422, "VALIDATION_ERROR")
    assert (text.status_code, _error(text)) == (415, "UNSUPPORTED_MEDIA_TYPE")
    assert (too_big.status_code, _error(too_big)) == (413, "PAYLOAD_TOO_LARGE")
    assert stack.counts(empty_tenant) == {"employees": 0, "resumes": 0, "jobs": 0, "predictions": 0}


def test_other_organisation_gets_404_for_every_resource_of_the_flow(
    stack, history_tenant, history_vacancy, empty_tenant, processed, golden
) -> None:
    owned = processed[0]
    outsider = stack.headers(empty_tenant, "admin")
    paths = (
        f"/api/v1/jobs/{owned['accepted']['job_id']}",
        f"/api/v1/employees/{owned['accepted']['employee_id']}",
        f"/api/v1/predictions/{owned['job']['prediction']['prediction_id']}",
    )

    for path in paths:
        foreign = stack.client.get(path, headers=outsider)
        own = stack.client.get(path, headers=stack.headers(history_tenant, "viewer"))
        assert own.status_code == 200, path
        assert (foreign.status_code, _error(foreign)) == (404, "NOT_FOUND"), path

    # A vacancy of another organisation cannot be uploaded to ...
    upload = stack.upload(empty_tenant, history_vacancy, golden("dev/r01_software.pdf"))
    assert (upload.status_code, _error(upload)) == (404, "NOT_FOUND")
    # ... and an idempotency key of another organisation is simply a new key.
    key = str(uuid.uuid4())
    vacancy = stack.new_vacancy(empty_tenant)
    theirs = stack.upload(history_tenant, history_vacancy, golden("dev/r03_healthcare.pdf"), key=key)
    ours = stack.upload(empty_tenant, vacancy, golden("dev/r03_healthcare.pdf"), key=key)
    assert (theirs.status_code, ours.status_code) == (202, 202)
    assert theirs.json()["job_id"] != ours.json()["job_id"]
    stack.wait_for_job(history_tenant, theirs.json()["job_id"])
    stack.wait_for_job(empty_tenant, ours.json()["job_id"])


def test_api_needs_a_token_and_the_right_role(stack, history_tenant, history_vacancy, processed, golden) -> None:
    job_path = f"/api/v1/jobs/{processed[0]['accepted']['job_id']}"

    assert stack.client.get(job_path).status_code == 401
    assert stack.client.get(job_path, headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    viewer = stack.client.post(
        "/api/v1/resumes/upload",
        headers=stack.headers(history_tenant, "viewer"),
        data={"vacancy_id": str(history_vacancy)},
        files={"file": ("cv.pdf", golden("dev/r01_software.pdf").read_bytes())},
    )
    assert (viewer.status_code, _error(viewer)) == (403, "FORBIDDEN")


def test_job_left_by_a_crashed_worker_is_taken_over_and_finished_once(
    stack, history_tenant, history_vacancy, golden
) -> None:
    if stack.compose is None:
        pytest.skip("E2E_COMPOSE is not set: the worker container cannot be stopped from here")

    stack.compose_run("stop", "worker")
    try:
        path = golden("dev/r05_laboratory.docx")
        response = stack.upload(history_tenant, history_vacancy, path, key=str(uuid.uuid4()))
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        before = stack.counts(history_tenant)
        # What a worker killed in the middle of the job leaves behind: the job
        # is "processing", its first attempt is spent and its lock has run out.
        stack.execute(
            "UPDATE jobs SET status = 'processing', attempts = 1, locked_until = now() - interval '1 second' "
            "WHERE id = :id",
            id=job_id,
        )
        stack.execute(
            "UPDATE resumes SET processing_status = 'processing' "
            "WHERE id = (SELECT resume_id FROM jobs WHERE id = :id)",
            id=job_id,
        )
        assert stack.job(history_tenant, job_id)["status"] == "processing"
    finally:
        stack.compose_run("start", "worker")

    job = stack.wait_for_job(history_tenant, job_id, timeout=120)

    assert (job["status"], job["attempts"], job["error_code"]) == ("completed", 2, None)
    assert job["prediction"]["status"] == "completed"
    after = stack.counts(history_tenant)
    assert after == {**before, "predictions": before["predictions"] + 1}
