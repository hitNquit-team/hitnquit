"""Background jobs: the state of resume processing."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedRoute, get_tenant_context
from app.api.v1.predictions import AUTH_ERROR_RESPONSES, to_prediction_response
from app.core.errors import NotFoundError
from app.db.models import Job
from app.db.session import get_db
from app.schemas.errors import ErrorResponse
from app.schemas.jobs import JOB_RESPONSE_EXAMPLES, JobResponse
from app.services.job_queue import get_tenant_job
from app.services.prediction_service import AuthorizedTenantContext

INGESTION_TAG = "Resume ingestion"

router = APIRouter(prefix="/jobs", tags=[INGESTION_TAG], route_class=AuthenticatedRoute)


def to_job_response(job: Job) -> JobResponse:
    """Build the public DTO of a job.

    The error code is shown only for a failed job and the prediction only for
    a completed one, whatever intermediate values the row holds.
    """
    prediction = job.prediction if job.status == "completed" else None
    return JobResponse(
        job_id=job.id,
        type=job.type,
        status=job.status,
        employee_id=None if job.resume is None else job.resume.employee_id,
        vacancy_id=job.vacancy_id,
        attempts=job.attempts,
        error_code=job.error_code if job.status == "failed" else None,
        prediction=None if prediction is None else to_prediction_response(prediction),
        created_at=job.created_at,
        updated_at=job.updated_at,
        finished_at=job.finished_at,
    )


@router.get(
    "/{job_id}",
    response_model=JobResponse,
    summary="Read the state of a job of the caller's tenant",
    response_description="The job; with its prediction when completed, with an error code when failed.",
    responses={
        200: {"content": {"application/json": {"examples": JOB_RESPONSE_EXAMPLES}}},
        **AUTH_ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "NOT_FOUND: the job does not exist or belongs to another tenant.",
        },
        422: {
            "model": ErrorResponse,
            "description": "VALIDATION_ERROR: job_id is not a UUID.",
        },
    },
)
async def get_job(
    job_id: uuid.UUID,
    tenant: AuthorizedTenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> JobResponse:
    """Poll this endpoint after an upload until the status is completed or failed."""
    job = await get_tenant_job(db, tenant_id=tenant.tenant_id, job_id=job_id)
    if job is None:
        raise NotFoundError("Job not found for the authorized tenant.")
    return to_job_response(job)
