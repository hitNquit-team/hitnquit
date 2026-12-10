"""The PostgreSQL job queue: who gets which job, retries and abandoned jobs.

These tests use connections that really commit (``committed_db``), because
the point of the queue is what several connections see. Each test uses job
types of its own, so jobs of other tests are invisible to it.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.db.models import Employee, Job, Resume
from app.services.job_queue import (
    RetryPolicy,
    claim_next_job,
    complete_job,
    enqueue_job,
    fail_job,
)

# Long delays, so "not due yet" holds however slow the machine that runs the tests is.
POLICY = RetryPolicy(max_attempts=3, base_delay=timedelta(minutes=10), lock_for=timedelta(minutes=10))


def _job_type() -> str:
    return f"test-{uuid.uuid4()}"


async def _enqueue(db, tenant_id: uuid.UUID, job_type: str, **values) -> uuid.UUID:
    async with db.session_factory() as session:
        job = await enqueue_job(session, tenant_id=tenant_id, job_type=job_type, **values)
        await session.commit()
        return job.id


async def _claim(db, job_type: str, policy: RetryPolicy = POLICY) -> Job | None:
    async with db.session_factory() as session:
        return await claim_next_job(session, types=[job_type], policy=policy)


async def _stored(db, job_id: uuid.UUID) -> Job:
    async with db.session_factory() as session:
        return await session.get(Job, job_id)


async def _change(db, job_id: uuid.UUID, **values) -> None:
    async with db.session_factory() as session:
        await session.execute(update(Job).where(Job.id == job_id).values(**values))
        await session.commit()


async def _database_now(db) -> datetime:
    async with db.session_factory() as session:
        return await session.scalar(select(func.now()))


@pytest.mark.asyncio
async def test_jobs_are_taken_oldest_first_and_each_claim_counts_an_attempt(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    now = datetime.now(timezone.utc)
    newer = await _enqueue(committed_db, tenant_id, job_type)
    older = await _enqueue(committed_db, tenant_id, job_type)
    await _change(committed_db, older, available_at=now - timedelta(minutes=10))
    await _change(committed_db, newer, available_at=now - timedelta(minutes=5))

    first = await _claim(committed_db, job_type)
    second = await _claim(committed_db, job_type)

    assert [first.id, second.id] == [older, newer]
    assert (first.status, first.attempts) == ("processing", 1)
    assert first.locked_until > await _database_now(committed_db)
    assert await _claim(committed_db, job_type) is None


@pytest.mark.asyncio
async def test_job_that_another_worker_is_taking_is_skipped_not_waited_for(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    first_id = await _enqueue(committed_db, tenant_id, job_type)
    second_id = await _enqueue(committed_db, tenant_id, job_type)
    await _change(committed_db, first_id, available_at=datetime.now(timezone.utc) - timedelta(minutes=1))

    async with committed_db.session_factory() as other_worker:
        # Another worker holds the row lock of the oldest job and has not committed yet.
        await other_worker.execute(select(Job).where(Job.id == first_id).with_for_update())

        taken = await asyncio.wait_for(_claim(committed_db, job_type), timeout=5)

        assert taken.id == second_id
        assert await asyncio.wait_for(_claim(committed_db, job_type), timeout=5) is None
        await other_worker.rollback()

    assert (await _claim(committed_db, job_type)).id == first_id


@pytest.mark.asyncio
async def test_concurrent_workers_never_get_the_same_job(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_ids = {await _enqueue(committed_db, tenant_id, job_type) for _ in range(12)}

    async def drain() -> list[uuid.UUID]:
        taken = []
        while (job := await _claim(committed_db, job_type)) is not None:
            taken.append(job.id)
        return taken

    taken_by_worker = await asyncio.gather(*(drain() for _ in range(4)))

    taken = [job_id for worker in taken_by_worker for job_id in worker]
    assert len(taken) == len(job_ids)
    assert set(taken) == job_ids


@pytest.mark.asyncio
async def test_worker_takes_only_the_job_types_it_asks_for(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    ours, theirs = _job_type(), _job_type()
    their_job = await _enqueue(committed_db, tenant_id, theirs)
    our_job = await _enqueue(committed_db, tenant_id, ours)

    async with committed_db.session_factory() as session:
        assert await claim_next_job(session, types=[], policy=POLICY) is None
    assert (await _claim(committed_db, ours)).id == our_job
    assert (await _stored(committed_db, their_job)).status == "queued"


@pytest.mark.asyncio
async def test_job_is_not_taken_before_it_is_due(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    await _change(committed_db, job_id, available_at=datetime.now(timezone.utc) + timedelta(hours=1))

    assert await _claim(committed_db, job_type) is None

    await _change(committed_db, job_id, available_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert (await _claim(committed_db, job_type)).id == job_id


@pytest.mark.asyncio
async def test_failed_attempts_are_retried_with_a_growing_delay_and_then_fail_for_good(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    delays = []

    for attempt in (1, 2):
        job = await _claim(committed_db, job_type)
        assert job.attempts == attempt
        async with committed_db.session_factory() as session:
            assert await fail_job(session, job, error_code="INTERNAL_ERROR", retryable=True, policy=POLICY) == "queued"
            await session.commit()

        stored = await _stored(committed_db, job_id)
        assert (stored.status, stored.locked_until, stored.finished_at) == ("queued", None, None)
        delays.append((stored.available_at - await _database_now(committed_db)).total_seconds())
        # Not due yet: nobody may take it during the delay.
        assert await _claim(committed_db, job_type) is None
        await _change(committed_db, job_id, available_at=datetime.now(timezone.utc) - timedelta(seconds=1))

    # 10 minutes after the first failure, 20 after the second.
    assert 540 < delays[0] <= 600
    assert 1140 < delays[1] <= 1200

    job = await _claim(committed_db, job_type)
    assert job.attempts == 3
    async with committed_db.session_factory() as session:
        assert await fail_job(session, job, error_code="INTERNAL_ERROR", retryable=True, policy=POLICY) == "failed"
        await session.commit()

    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "INTERNAL_ERROR")
    assert stored.finished_at is not None
    assert await _claim(committed_db, job_type) is None


@pytest.mark.asyncio
async def test_failure_that_cannot_be_retried_fails_the_job_at_once(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    job = await _claim(committed_db, job_type)

    async with committed_db.session_factory() as session:
        assert await fail_job(session, job, error_code="INTERNAL_ERROR", retryable=False, policy=POLICY) == "failed"
        await session.commit()

    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 1, "INTERNAL_ERROR")


@pytest.mark.asyncio
async def test_job_of_a_worker_that_died_is_taken_again_when_its_lock_expires(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    await _claim(committed_db, job_type)

    # The worker is gone but its lock still holds.
    assert await _claim(committed_db, job_type) is None

    await _change(committed_db, job_id, locked_until=datetime.now(timezone.utc) - timedelta(seconds=1))
    retaken = await _claim(committed_db, job_type)

    assert (retaken.id, retaken.status, retaken.attempts) == (job_id, "processing", 2)
    assert retaken.locked_until > await _database_now(committed_db)


@pytest.mark.asyncio
async def test_job_abandoned_on_its_last_attempt_fails_with_worker_timeout(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    abandoned = await _enqueue(committed_db, tenant_id, job_type)
    await _change(
        committed_db,
        abandoned,
        status="processing",
        attempts=POLICY.max_attempts,
        locked_until=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    waiting = await _enqueue(committed_db, tenant_id, job_type)

    taken = await _claim(committed_db, job_type)

    # The abandoned job is closed and the worker goes on to the next one.
    assert taken.id == waiting
    stored = await _stored(committed_db, abandoned)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "WORKER_TIMEOUT")
    assert (stored.locked_until, stored.finished_at is not None) == (None, True)


@pytest.mark.asyncio
async def test_attempt_that_lost_its_lock_cannot_overwrite_the_attempt_that_took_over(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    job_id = await _enqueue(committed_db, tenant_id, job_type)
    slow = await _claim(committed_db, job_type)
    await _change(committed_db, job_id, locked_until=datetime.now(timezone.utc) - timedelta(seconds=1))
    current = await _claim(committed_db, job_type)
    assert (slow.attempts, current.attempts) == (1, 2)

    async with committed_db.session_factory() as session:
        assert await complete_job(session, slow) is False
        assert await fail_job(session, slow, error_code="INTERNAL_ERROR", retryable=False, policy=POLICY) is None
        await session.commit()
    assert (await _stored(committed_db, job_id)).status == "processing"

    async with committed_db.session_factory() as session:
        assert await complete_job(session, current) is True
        await session.commit()
    stored = await _stored(committed_db, job_id)
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 2, None)
    assert stored.finished_at is not None


@pytest.mark.asyncio
async def test_resume_status_follows_its_job(committed_db) -> None:
    tenant_id = await committed_db.new_tenant()
    job_type = _job_type()
    resume_ids = []
    async with committed_db.session_factory() as session:
        for _ in range(2):
            employee = Employee(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                status="candidate",
                source_dataset="test",
                source_record_id=str(uuid.uuid4()),
            )
            session.add(employee)
            await session.flush()
            resume = Resume(id=uuid.uuid4(), employee_id=employee.id, processing_status="pending")
            session.add(resume)
            await session.flush()
            resume_ids.append(resume.id)
            await enqueue_job(session, tenant_id=tenant_id, job_type=job_type, resume_id=resume.id)
        await session.commit()

    async def status_of(resume_id: uuid.UUID) -> str:
        async with committed_db.session_factory() as session:
            return await session.scalar(select(Resume.processing_status).where(Resume.id == resume_id))

    succeeding = await _claim(committed_db, job_type)
    failing = await _claim(committed_db, job_type)
    assert await status_of(succeeding.resume_id) == await status_of(failing.resume_id) == "processing"

    async with committed_db.session_factory() as session:
        await complete_job(session, succeeding)
        assert await fail_job(session, failing, error_code="INTERNAL_ERROR", retryable=True, policy=POLICY) == "queued"
        await session.commit()
    assert await status_of(succeeding.resume_id) == "completed"
    # Waiting for its next attempt.
    assert await status_of(failing.resume_id) == "pending"

    await _change(committed_db, failing.id, available_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    failing = await _claim(committed_db, job_type)
    async with committed_db.session_factory() as session:
        await fail_job(session, failing, error_code="INTERNAL_ERROR", retryable=False, policy=POLICY)
        await session.commit()
    assert await status_of(failing.resume_id) == "failed"
    assert set(resume_ids) == {succeeding.resume_id, failing.resume_id}


def test_retry_delay_doubles_with_every_failed_attempt() -> None:
    policy = RetryPolicy(max_attempts=5, base_delay=timedelta(seconds=5), lock_for=timedelta(seconds=60))

    assert [policy.delay_after(attempts).total_seconds() for attempts in (1, 2, 3, 4)] == [5, 10, 20, 40]
