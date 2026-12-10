"""The worker loop: take a job from the queue, run its handler, record the outcome.

A handler does the work of one job type. It gets a database session and the
job, and either returns a ``JobResult`` or raises ``JobError`` with a code
that says why the job cannot be done. Anything else it raises is an
unexpected failure: the job is retried and, after the last attempt, failed
with ``INTERNAL_ERROR``.

The session a handler receives is committed by the worker together with the
"completed" state of the job, so the result and the state are saved or lost
as one. A handler may commit earlier to keep a finished step; the step must
then be safe to find already done when the job is retried.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging_config import job_scope
from app.core.request_id import request_id_scope
from app.db.models import Job
from app.domain.statuses import JobErrorCode
from app.services.job_queue import RetryPolicy, claim_next_job, complete_job, fail_job

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class JobResult:
    prediction_id: uuid.UUID | None = None


class JobError(Exception):
    """A failure the handler recognised.

    ``code`` is stored in ``jobs.error_code`` and shown by the API, so it is a
    fixed code and never text taken from a document. ``retryable`` says
    whether another attempt can succeed: a timeout can, an unreadable file
    cannot.
    """

    def __init__(self, code: JobErrorCode, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


JobHandler = Callable[[AsyncSession, Job], Awaitable[JobResult]]


class Worker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        handlers: Mapping[str, JobHandler],
        policy: RetryPolicy,
        *,
        poll_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._handlers = dict(handlers)
        self._policy = policy
        self._poll_seconds = poll_seconds

    @property
    def job_types(self) -> tuple[str, ...]:
        return tuple(self._handlers)

    async def run_once(self) -> bool:
        """Take and process one job. False when there was nothing to take."""
        async with self._session_factory() as session:
            job = await claim_next_job(session, types=self.job_types, policy=self._policy)
        if job is None:
            return False
        await self._process(job)
        return True

    async def _process(self, job: Job) -> None:
        # Every line written while the job runs carries the job id and the id
        # of the HTTP request that created the job.
        with job_scope(job.id), request_id_scope(job.request_id):
            await self._run(job)

    async def _run(self, job: Job) -> None:
        started = time.perf_counter()
        fields = {"job_type": job.type, "attempt": job.attempts}
        logger.info(
            "job %s (%s) started, attempt %d of %d",
            job.id, job.type, job.attempts, self._policy.max_attempts,
            extra=fields,
        )

        async with self._session_factory() as session:
            try:
                result = await self._handlers[job.type](session, job)
                if await complete_job(session, job, prediction_id=result.prediction_id):
                    await session.commit()
                    outcome = "completed"
                else:
                    await session.rollback()
                    outcome = None
            except JobError as exc:
                await session.rollback()
                outcome = await self._record_failure(session, job, exc.code, retryable=exc.retryable)
            except Exception:
                # The traceback goes to the log; the job row gets a code only.
                logger.exception("job %s (%s) raised an unexpected error", job.id, job.type, extra=fields)
                await session.rollback()
                outcome = await self._record_failure(session, job, "INTERNAL_ERROR", retryable=True)

        elapsed_ms = (time.perf_counter() - started) * 1000
        fields["duration_ms"] = round(elapsed_ms, 1)
        if outcome is None:
            logger.warning(
                "job %s (%s): attempt %d ran past its lock and was taken over; its result is discarded (%.0f ms)",
                job.id, job.type, job.attempts, elapsed_ms,
                extra={**fields, "outcome": "discarded"},
            )
        else:
            logger.info(
                "job %s (%s) %s after attempt %d in %.0f ms",
                job.id, job.type, outcome, job.attempts, elapsed_ms,
                extra={**fields, "outcome": outcome},
            )

    async def _record_failure(
        self,
        session: AsyncSession,
        job: Job,
        code: JobErrorCode,
        *,
        retryable: bool,
    ) -> str | None:
        status = await fail_job(session, job, error_code=code, retryable=retryable, policy=self._policy)
        await session.commit()
        if status is None:
            return None
        return f"failed with {code}" if status == "failed" else f"failed with {code}, will be retried"

    async def run_forever(self, stop: asyncio.Event) -> None:
        """Process jobs until ``stop`` is set; a job in progress is finished first."""
        while not stop.is_set():
            try:
                worked = await self.run_once()
            except Exception:
                # Typically the database is unreachable. Keep the worker
                # alive and try again after the usual pause.
                logger.exception("the worker could not take or record a job")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self._poll_seconds)
                except TimeoutError:
                    pass
