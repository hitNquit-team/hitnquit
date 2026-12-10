"""Job handlers of this worker, by job type.

A worker takes only jobs it has a handler for, so a job type without one here
stays queued until a worker that can do it is deployed.
"""
from __future__ import annotations

from app.domain.statuses import JobType
from app.workers.runner import JobHandler

JOB_HANDLERS: dict[JobType, JobHandler] = {}
