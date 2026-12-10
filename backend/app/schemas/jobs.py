"""DTOs of resume ingestion: the accepted upload and the job that processes it."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from typing_extensions import TypeAliasType

from app.domain import statuses
from app.domain.statuses import JobType
from app.schemas.prediction import Model2PredictionResponse
from app.schemas.prediction_examples import COMPLETED_RESPONSE_EXAMPLE, demo_uuid

JOB_STATUS_DESCRIPTION = (
    "queued: waiting for a worker (also between two attempts). "
    "processing: a worker is running it. "
    "completed: finished; `prediction` holds the result, which may itself "
    "have the status insufficient_data. "
    "failed: every attempt failed; `error_code` says why."
)


# Named aliases, so that OpenAPI has one JobStatus and one JobErrorCode schema
# that every response refers to, and generated clients get one type for each.
JobStatus = TypeAliasType("JobStatus", statuses.JobStatus)
JobErrorCode = TypeAliasType("JobErrorCode", statuses.JobErrorCode)


class ResumeUploadAccepted(BaseModel):
    """The upload was stored and its processing was queued."""

    job_id: uuid.UUID = Field(description="Job to poll with GET /api/v1/jobs/{job_id}.")
    employee_id: uuid.UUID = Field(description="Candidate created for this resume.")
    status: JobStatus = Field(
        description=(
            "Status of the job at the moment of the answer: queued for a new "
            "upload; whatever the job has reached for a repeated request."
        ),
    )


class JobResponse(BaseModel):
    """State of a background job of the caller's tenant."""

    job_id: uuid.UUID
    type: JobType = Field(description="What the job does. parse_and_predict: parse a resume and predict retention.")
    status: JobStatus = Field(description=JOB_STATUS_DESCRIPTION)
    employee_id: uuid.UUID | None = Field(description="Candidate the job is about.")
    vacancy_id: uuid.UUID | None = Field(description="Vacancy the candidate is evaluated for.")
    attempts: int = Field(ge=0, description="How many times a worker has started the job.")
    error_code: JobErrorCode | None = Field(
        description=(
            "Set only when status is failed. UNREADABLE_DOCUMENT: no text "
            "could be read from the file (empty, corrupt, protected, or a "
            "scan without a text layer). PARSING_FAILED: the text is not a "
            "resume the parser can turn into a profile. EMBEDDING_FAILED: the "
            "profile could not be vectorized. PREDICTION_FAILED: Model 2 "
            "could not calculate or save a prediction. INTERNAL_ERROR: "
            "unexpected failure on every attempt. WORKER_TIMEOUT: the worker "
            "stopped answering on every attempt. A code, never a message: "
            "the details are in the worker log under the job id."
        ),
    )
    prediction: Model2PredictionResponse | None = Field(
        description="Set only when status is completed: the prediction the job produced.",
    )
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = Field(description="When the job reached completed or failed.")


# --------------------------------------------------------------------------
# OpenAPI examples
# --------------------------------------------------------------------------

_JOB_ID = demo_uuid("d001")
_EMPLOYEE_ID = demo_uuid("a150")
_VACANCY_ID = demo_uuid("c001")
_CREATED_AT = "2027-01-15T10:00:00Z"

UPLOAD_ACCEPTED_EXAMPLE: dict[str, Any] = {
    "job_id": str(_JOB_ID),
    "employee_id": str(_EMPLOYEE_ID),
    "status": "queued",
}


def _job_example(status: str, **changes: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "job_id": str(_JOB_ID),
        "type": "parse_and_predict",
        "status": status,
        "employee_id": str(_EMPLOYEE_ID),
        "vacancy_id": str(_VACANCY_ID),
        "attempts": 1,
        "error_code": None,
        "prediction": None,
        "created_at": _CREATED_AT,
        "updated_at": "2027-01-15T10:00:04Z",
        "finished_at": None,
    }
    job.update(changes)
    return job


JOB_RESPONSE_EXAMPLES: dict[str, dict[str, Any]] = {
    "queued": {
        "summary": "Waiting for a worker",
        "value": _job_example("queued", attempts=0, updated_at=_CREATED_AT),
    },
    "processing": {
        "summary": "A worker is running the job",
        "value": _job_example("processing"),
    },
    "completed": {
        "summary": "Finished: the prediction is attached",
        "value": _job_example(
            "completed",
            prediction=COMPLETED_RESPONSE_EXAMPLE,
            finished_at="2027-01-15T10:00:04Z",
        ),
    },
    "failed": {
        "summary": "Failed: the file has no readable text (for example a scan)",
        "value": _job_example(
            "failed",
            error_code="UNREADABLE_DOCUMENT",
            updated_at="2027-01-15T10:00:01Z",
            finished_at="2027-01-15T10:00:01Z",
        ),
    },
}
