"""Resume upload: accept a file, store it and queue its processing."""
from __future__ import annotations

import logging
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WRITE_ROLES, AuthenticatedRoute, get_tenant_context, require_role
from app.api.v1.jobs import INGESTION_TAG
from app.api.v1.predictions import AUTH_ERROR_RESPONSES, FORBIDDEN_RESPONSE
from app.core.config import Settings, get_settings
from app.core.errors import (
    ConflictError,
    InvalidRequestError,
    NotFoundError,
    PayloadTooLargeError,
    PersistenceError,
    UnsupportedMediaTypeError,
)
from app.core.request_id import request_id_of
from app.db.session import get_db
from app.schemas.errors import ErrorResponse
from app.schemas.jobs import UPLOAD_ACCEPTED_EXAMPLE, ResumeUploadAccepted
from app.services.file_storage import FileStorage, get_file_storage
from app.services.prediction_service import AuthorizedTenantContext, TenantResourceNotFoundError
from app.services.resume_files import UnsupportedResumeFile, detect_resume_type
from app.services.resume_upload import IdempotencyKeyReusedError, accept_resume_upload

logger = logging.getLogger(__name__)

# What a client may send as an Idempotency-Key: a UUID fits, a sentence does not.
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"

UPLOAD_DESCRIPTION = """
Accept a resume for a vacancy and answer at once; the resume is parsed and the
prediction is made by a background job.

1. The file must be a PDF or DOCX document of at most 5 MB. Its type is
   decided by its content, not by its name or declared type.
2. `vacancy_id` must be a vacancy of the caller's tenant; otherwise 404.
3. A candidate (`employee_id`), its resume record and a `parse_and_predict`
   job are created in one transaction. The original file goes to the file
   storage and is never returned by the API; its name is not stored.
4. The answer is `202` with the `job_id`. Poll `GET /api/v1/jobs/{job_id}`
   (also given in the `Location` header) for the result.

**Idempotency.** Send an `Idempotency-Key` header (for example a UUID) to make
a retry safe: repeating the request with the same key returns the same
`job_id` and creates nothing. The same key with another file or vacancy is
answered with 409. Without the header every request creates a new candidate.

Roles `admin` and `hr_manager` may upload.
"""

router = APIRouter(prefix="/resumes", tags=[INGESTION_TAG], route_class=AuthenticatedRoute)


def _error(description: str) -> dict[str, object]:
    return {"model": ErrorResponse, "description": description}


@router.post(
    "/upload",
    status_code=202,
    response_model=ResumeUploadAccepted,
    summary="Upload a resume and queue its processing",
    description=UPLOAD_DESCRIPTION,
    response_description="The upload was stored and a job was queued (or found, for a repeated request).",
    dependencies=[Depends(require_role(*WRITE_ROLES))],
    responses={
        202: {
            "content": {"application/json": {"example": UPLOAD_ACCEPTED_EXAMPLE}},
            "headers": {
                "Location": {
                    "description": "Path of the job to poll.",
                    "schema": {"type": "string", "example": "/api/v1/jobs/de000000-0000-4000-8000-00000000d001"},
                },
            },
        },
        **AUTH_ERROR_RESPONSES,
        **FORBIDDEN_RESPONSE,
        404: _error("NOT_FOUND: the vacancy does not exist for the caller's tenant. Nothing is stored."),
        409: _error("CONFLICT: the Idempotency-Key was already used for another file or vacancy."),
        413: _error("PAYLOAD_TOO_LARGE: the file is larger than 5 MB. Nothing is stored."),
        415: _error("UNSUPPORTED_MEDIA_TYPE: the content is not a PDF or DOCX document. Nothing is stored."),
        422: _error(
            "VALIDATION_ERROR: the file or vacancy_id is missing, the file is "
            "empty, vacancy_id is not a UUID or the Idempotency-Key is malformed."
        ),
        503: _error("PERSISTENCE_ERROR: the upload could not be saved; nothing was stored."),
    },
)
async def upload_resume(
    request: Request,
    response: Response,
    file: Annotated[
        UploadFile,
        File(description="The resume: a PDF or DOCX document, at most 5 MB."),
    ],
    vacancy_id: Annotated[
        uuid.UUID,
        Form(description="Vacancy of the caller's tenant the candidate is evaluated for."),
    ],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            pattern=IDEMPOTENCY_KEY_PATTERN,
            description=(
                "Optional key that makes a retry safe: 1 to 128 letters, "
                "digits or the characters . _ : -. A UUID is a good choice."
            ),
        ),
    ] = None,
    tenant: AuthorizedTenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
    settings: Settings = Depends(get_settings),
) -> ResumeUploadAccepted:
    """Store the original, create the candidate and queue a parse_and_predict job."""
    started = time.perf_counter()
    limit = settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLargeError(f"The file is larger than {limit} bytes.")
    if not data:
        raise InvalidRequestError("The file is empty.")
    try:
        mime_type = detect_resume_type(data)
    except UnsupportedResumeFile as exc:
        raise UnsupportedMediaTypeError(str(exc)) from exc

    try:
        accepted = await accept_resume_upload(
            db,
            storage,
            auth_context=tenant,
            vacancy_id=vacancy_id,
            data=data,
            mime_type=mime_type,
            idempotency_key=idempotency_key,
            request_id=uuid.UUID(request_id_of(request)),
        )
    except TenantResourceNotFoundError as exc:
        await db.rollback()
        raise NotFoundError(str(exc)) from exc
    except IdempotencyKeyReusedError as exc:
        await db.rollback()
        raise ConflictError("The Idempotency-Key was already used for a different upload.") from exc
    except (SQLAlchemyError, OSError) as exc:
        await db.rollback()
        raise PersistenceError("The upload could not be saved.") from exc

    # Ids only: neither the file name nor anything from the document is logged.
    outcome = "accepted" if accepted.created else "repeated"
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    logger.info(
        "resume upload %s: job %s for employee %s in %.0f ms",
        outcome,
        accepted.job_id,
        accepted.employee_id,
        duration_ms,
        extra={
            "step": "upload",
            "outcome": outcome,
            "duration_ms": duration_ms,
            "job_id": str(accepted.job_id),
            "employee_id": str(accepted.employee_id),
            "size_bytes": len(data),
        },
    )
    response.headers["Location"] = f"/api/v1/jobs/{accepted.job_id}"
    return ResumeUploadAccepted(
        job_id=accepted.job_id,
        employee_id=accepted.employee_id,
        status=accepted.status,
    )
