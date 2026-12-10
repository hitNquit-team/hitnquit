"""The worker loop: run the handler of a job and record what happened."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.db.models import Job, Vacancy
from app.services import job_queue
from app.services.job_queue import RetryPolicy, enqueue_job
from app.workers import runner
from app.workers.runner import JobError, JobResult, Worker

POLICY = RetryPolicy(max_attempts=3, base_delay=timedelta(0), lock_for=timedelta(minutes=10))
_PERSONAL_TEXT = "Jane Doe, jane@example.test"


def _job_type() -> str:
    return f"test-{uuid.uuid4()}"


def _worker(db, handlers, policy: RetryPolicy = POLICY) -> Worker:
    return Worker(db.session_factory, handlers, policy, poll_seconds=0.01)


async def _enqueue(db, tenant_id: uuid.UUID, job_type: str) -> uuid.UUID:
    async with db.session_factory() as session:
        job = await enqueue_job(session, tenant_id=tenant_id, job_type=job_type)
        await session.commit()
        return job.id


async def _stored(db, job_id: uuid.UUID) -> Job:
    async with db.session_factory() as session:
        return await session.get(Job, job_id)


async def _vacancy_titles(db, tenant_id: uuid.UUID) -> list[str]:
    async with db.session_factory() as session:
        return list(await session.scalars(select(Vacancy.title).where(Vacancy.tenant_id == tenant_id)))


@pytest.mark.asyncio
async def test_result_of_the_handler_is_saved_together_with_the_completed_job(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    seen = []

    async def handler(session, job) -> JobResult:
        seen.append((job.id, job.status, job.attempts))
        # Not committed by the handler: the worker commits it with the job.
        session.add(Vacancy(tenant_id=job.tenant_id, title="written by the handler"))
        return JobResult()

    worker = _worker(committed_db, {job_type: handler})

    assert await worker.run_once() is True
    assert await worker.run_once() is False

    assert seen == [(job_id, "processing", 1)]
    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 1, None)
    assert stored.finished_at is not None and stored.locked_until is None
    assert await _vacancy_titles(committed_db, tenant_id) == ["written by the handler"]


@pytest.mark.asyncio
async def test_failure_the_handler_calls_final_fails_the_job_and_saves_nothing(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)

    async def handler(session, job) -> JobResult:
        session.add(Vacancy(tenant_id=job.tenant_id, title="must not be saved"))
        await session.flush()
        raise JobError("INTERNAL_ERROR", retryable=False)

    worker = _worker(committed_db, {job_type: handler})

    assert await worker.run_once() is True
    assert await worker.run_once() is False

    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 1, "INTERNAL_ERROR")
    assert await _vacancy_titles(committed_db, tenant_id) == []


@pytest.mark.asyncio
async def test_retryable_failure_is_tried_again_until_it_succeeds(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    attempts = []

    async def handler(session, job) -> JobResult:
        attempts.append(job.attempts)
        if job.attempts < 3:
            raise JobError("INTERNAL_ERROR", retryable=True)
        return JobResult()

    worker = _worker(committed_db, {job_type: handler})
    while await worker.run_once():
        pass

    assert attempts == [1, 2, 3]
    stored = await _stored(committed_db, job_id)
    # The code of an earlier attempt does not stay on a job that succeeded.
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 3, None)


@pytest.mark.asyncio
async def test_unexpected_error_is_retried_then_fails_with_a_code_and_no_message(committed_db, caplog) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    attempts = []

    async def handler(session, job) -> JobResult:
        attempts.append(job.attempts)
        raise RuntimeError(f"could not read the line: {_PERSONAL_TEXT}")

    worker = _worker(committed_db, {job_type: handler})
    with caplog.at_level(logging.INFO, logger=runner.__name__):
        while await worker.run_once():
            pass

    assert attempts == [1, 2, 3]
    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "INTERNAL_ERROR")
    # The row carries a code only; the text of the exception is in the log.
    assert not any(_PERSONAL_TEXT in str(getattr(stored, column.name)) for column in Job.__table__.columns)
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 3
    assert all(str(job_id) in record.getMessage() for record in errors)
    assert [record.getMessage() for record in caplog.records if "failed with INTERNAL_ERROR" in record.getMessage()][
        -1
    ].startswith(f"job {job_id} ({job_type}) failed with INTERNAL_ERROR after attempt 3")


@pytest.mark.asyncio
async def test_result_of_an_attempt_that_outlived_its_lock_is_discarded(committed_db, caplog) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)

    async def handler(session, job) -> JobResult:
        # While this attempt runs, its lock expires and another worker takes the job.
        async with committed_db.session_factory() as other:
            await other.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(attempts=2, locked_until=datetime.now(timezone.utc) + timedelta(minutes=5))
            )
            await other.commit()
        session.add(Vacancy(tenant_id=job.tenant_id, title="from the attempt that lost the job"))
        return JobResult()

    worker = _worker(committed_db, {job_type: handler})
    with caplog.at_level(logging.WARNING, logger=runner.__name__):
        assert await worker.run_once() is True

    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts) == ("processing", 2)
    assert await _vacancy_titles(committed_db, tenant_id) == []
    assert any("taken over" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_worker_without_handlers_leaves_the_queue_alone(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_id = await _enqueue(committed_db, tenant_id, _job_type())

    assert await _worker(committed_db, {}).run_once() is False
    assert (await _stored(committed_db, job_id)).status == "queued"


@pytest.mark.asyncio
async def test_loop_processes_what_is_queued_and_stops_when_asked(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_ids = [await _enqueue(committed_db, tenant_id, job_type) for _ in range(3)]
    stop = asyncio.Event()
    done = []

    async def handler(session, job) -> JobResult:
        done.append(job.id)
        if len(done) == len(job_ids):
            stop.set()
        return JobResult()

    await asyncio.wait_for(_worker(committed_db, {job_type: handler}).run_forever(stop), timeout=30)

    assert sorted(done) == sorted(job_ids)
    assert {(await _stored(committed_db, job_id)).status for job_id in job_ids} == {"completed"}


@pytest.mark.asyncio
async def test_loop_survives_a_database_error_and_goes_on(committed_db, monkeypatch, caplog) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    stop = asyncio.Event()
    claim = job_queue.claim_next_job
    calls = 0

    async def failing_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("the database is restarting")
        return await claim(*args, **kwargs)

    async def handler(session, job) -> JobResult:
        stop.set()
        return JobResult()

    monkeypatch.setattr(runner, "claim_next_job", failing_once)
    with caplog.at_level(logging.ERROR, logger=runner.__name__):
        await asyncio.wait_for(_worker(committed_db, {job_type: handler}).run_forever(stop), timeout=30)

    assert calls >= 2
    assert (await _stored(committed_db, job_id)).status == "completed"
    assert any("could not take or record a job" in record.getMessage() for record in caplog.records)
