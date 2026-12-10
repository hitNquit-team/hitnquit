"""The job queue: the ``jobs`` table, read with ``FOR UPDATE SKIP LOCKED``.

There is no separate broker. A job is a row; a worker takes the oldest row it
may take while skipping rows another worker is taking at the same moment, so
two workers never get the same job and never wait for each other.

Life of a job::

    queued --claim--> processing --complete--> completed
                          |  \\--fail, attempts left--> queued (after a delay)
                          \\--fail, no attempts left--> failed

A worker that dies leaves its job in ``processing``. Its lock (``locked_until``)
expires and the job is taken again, or failed with ``WORKER_TIMEOUT`` when that
was its last attempt. Every state change checks that the job is still held by
the attempt that makes the change, so a worker that lost its lock cannot
overwrite the result of the worker that took over.

The functions here change rows but never commit: the caller decides what is
saved together with the state of the job.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.db.models import Job, Resume
from app.domain.statuses import JobErrorCode, JobStatus, JobType, ResumeProcessingStatus


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int
    base_delay: timedelta
    lock_for: timedelta

    @classmethod
    def from_settings(cls, settings: Settings) -> RetryPolicy:
        return cls(
            max_attempts=settings.job_max_attempts,
            base_delay=timedelta(seconds=settings.job_retry_base_seconds),
            lock_for=timedelta(seconds=settings.job_lock_seconds),
        )

    def delay_after(self, attempts: int) -> timedelta:
        """Pause before the next attempt once ``attempts`` have failed: 1x, 2x, 4x the base."""
        return self.base_delay * (2 ** max(attempts - 1, 0))


async def enqueue_job(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    job_type: JobType,
    resume_id: uuid.UUID | None = None,
    vacancy_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    request_id: uuid.UUID | None = None,
) -> Job:
    """Add a job to the queue. It becomes visible to workers when the caller commits."""
    job = Job(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        type=job_type,
        status="queued",
        attempts=0,
        resume_id=resume_id,
        vacancy_id=vacancy_id,
        idempotency_key=idempotency_key,
        request_id=request_id,
    )
    session.add(job)
    await session.flush()
    return job


async def _set_resume_status(session: AsyncSession, job: Job, status: ResumeProcessingStatus) -> None:
    """Keep the processing status of the job's resume in step with the job."""
    if job.resume_id is not None:
        await session.execute(update(Resume).where(Resume.id == job.resume_id).values(processing_status=status))


async def claim_next_job(
    session: AsyncSession,
    *,
    types: Sequence[str],
    policy: RetryPolicy,
) -> Job | None:
    """Take the oldest job of ``types`` that is due, and commit the claim.

    Returns None when there is nothing to take. A worker asks only for the
    types it has a handler for, so a job nobody here can do stays queued.
    The clock is the database's, so all workers agree on what is due.
    """
    if not types:
        return None

    due = or_(
        and_(Job.status == "queued", Job.available_at <= func.now()),
        and_(Job.status == "processing", Job.locked_until < func.now()),
    )
    while True:
        job = await session.scalar(
            select(Job)
            .where(Job.type.in_(types), due)
            .order_by(Job.available_at, Job.created_at, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            await session.rollback()
            return None

        if job.status == "processing" and job.attempts >= policy.max_attempts:
            # Its worker disappeared during the last allowed attempt.
            job.status = "failed"
            job.error_code = "WORKER_TIMEOUT"
            job.locked_until = None
            job.finished_at = func.now()
            await _set_resume_status(session, job, "failed")
            await session.commit()
            continue

        job.status = "processing"
        job.attempts += 1
        job.locked_until = func.now() + policy.lock_for
        await _set_resume_status(session, job, "processing")
        await session.commit()
        await session.refresh(job)
        return job


async def _finish_attempt(session: AsyncSession, job: Job, **values: Any) -> bool:
    """Change a job only if this attempt still holds it (fencing by ``attempts``)."""
    result = await session.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "processing", Job.attempts == job.attempts)
        .values(locked_until=None, updated_at=func.now(), **values)
    )
    return result.rowcount == 1


async def complete_job(
    session: AsyncSession,
    job: Job,
    *,
    prediction_id: uuid.UUID | None = None,
) -> bool:
    """Mark the job done. False: another worker took the job over; save nothing."""
    held = await _finish_attempt(
        session,
        job,
        status="completed",
        prediction_id=prediction_id,
        error_code=None,
        finished_at=func.now(),
    )
    if held:
        await _set_resume_status(session, job, "completed")
    return held


async def fail_job(
    session: AsyncSession,
    job: Job,
    *,
    error_code: JobErrorCode,
    retryable: bool,
    policy: RetryPolicy,
) -> JobStatus | None:
    """Record a failed attempt: back to the queue after a delay, or failed for good.

    Returns the new status, or None when another worker took the job over.
    """
    if retryable and job.attempts < policy.max_attempts:
        held = await _finish_attempt(
            session,
            job,
            status="queued",
            error_code=error_code,
            available_at=func.now() + policy.delay_after(job.attempts),
        )
        if held:
            await _set_resume_status(session, job, "pending")
        return "queued" if held else None

    held = await _finish_attempt(session, job, status="failed", error_code=error_code, finished_at=func.now())
    if held:
        await _set_resume_status(session, job, "failed")
    return "failed" if held else None


async def get_tenant_job(session: AsyncSession, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> Job | None:
    """A job of the tenant with its resume and prediction, or None."""
    return await session.scalar(
        select(Job)
        .where(Job.id == job_id, Job.tenant_id == tenant_id)
        .options(selectinload(Job.resume), selectinload(Job.prediction))
    )


async def find_job_by_idempotency_key(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    idempotency_key: str,
) -> Job | None:
    return await session.scalar(
        select(Job)
        .where(Job.tenant_id == tenant_id, Job.idempotency_key == idempotency_key)
        .options(selectinload(Job.resume))
    )
