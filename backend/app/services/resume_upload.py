"""Accept an uploaded resume: store the original and queue its processing.

One upload creates a candidate (``employees``), its resume record (``resumes``,
status ``pending``) and a ``parse_and_predict`` job in one transaction, plus
the original file in the file storage. Nothing is parsed here.
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, Job, Resume
from app.domain.statuses import JobStatus
from app.services.file_storage import FileStorage, resume_storage_key
from app.services.job_queue import enqueue_job, find_job_by_idempotency_key
from app.services.prediction_service import AuthorizedTenantContext, require_tenant_vacancy
from app.services.resume_files import ResumeMimeType

logger = logging.getLogger(__name__)

# employees.source_dataset of a candidate created by an upload; the record id
# is the id of the resume, which keeps (tenant, dataset, record) unique.
UPLOAD_SOURCE_DATASET = "resume-upload"


class IdempotencyKeyReusedError(Exception):
    """The Idempotency-Key belongs to an earlier upload of another file or vacancy."""


@dataclass(frozen=True, slots=True)
class AcceptedUpload:
    job_id: uuid.UUID
    employee_id: uuid.UUID
    status: JobStatus
    # False when the request repeated an earlier one and nothing was created.
    created: bool


def _replayed(job: Job, *, file_sha256: str, vacancy_id: uuid.UUID) -> AcceptedUpload:
    resume = job.resume
    if resume is None or resume.file_sha256 != file_sha256 or job.vacancy_id != vacancy_id:
        raise IdempotencyKeyReusedError
    return AcceptedUpload(job_id=job.id, employee_id=resume.employee_id, status=job.status, created=False)


async def accept_resume_upload(
    session: AsyncSession,
    storage: FileStorage,
    *,
    auth_context: AuthorizedTenantContext,
    vacancy_id: uuid.UUID,
    data: bytes,
    mime_type: ResumeMimeType,
    idempotency_key: str | None = None,
    request_id: uuid.UUID | None = None,
) -> AcceptedUpload:
    """Store the upload and queue it, or return the job of the request it repeats.

    Commits on success. Raises ``TenantResourceNotFoundError`` when the vacancy
    is not the caller's and ``IdempotencyKeyReusedError`` when the key was used
    for a different upload.
    """
    tenant_id = auth_context.tenant_id
    file_sha256 = hashlib.sha256(data).hexdigest()

    if idempotency_key is not None:
        earlier = await find_job_by_idempotency_key(session, tenant_id=tenant_id, idempotency_key=idempotency_key)
        if earlier is not None:
            return _replayed(earlier, file_sha256=file_sha256, vacancy_id=vacancy_id)

    await require_tenant_vacancy(session, auth_context=auth_context, vacancy_id=vacancy_id)

    employee_id = uuid.uuid4()
    resume_id = uuid.uuid4()
    storage_key = resume_storage_key(tenant_id, resume_id)
    try:
        session.add(
            Employee(
                id=employee_id,
                tenant_id=tenant_id,
                status="candidate",
                source_dataset=UPLOAD_SOURCE_DATASET,
                source_record_id=str(resume_id),
            )
        )
        await session.flush()
        session.add(
            Resume(
                id=resume_id,
                employee_id=employee_id,
                processing_status="pending",
                mime_type=mime_type,
                file_sha256=file_sha256,
                storage_key=storage_key,
            )
        )
        await session.flush()
        job = await enqueue_job(
            session,
            tenant_id=tenant_id,
            job_type="parse_and_predict",
            resume_id=resume_id,
            vacancy_id=vacancy_id,
            idempotency_key=idempotency_key,
            request_id=request_id,
        )
    except IntegrityError:
        await session.rollback()
        # A concurrent request with the same key was committed first: this
        # request is its repetition.
        earlier = None
        if idempotency_key is not None:
            earlier = await find_job_by_idempotency_key(session, tenant_id=tenant_id, idempotency_key=idempotency_key)
        if earlier is None:
            raise
        return _replayed(earlier, file_sha256=file_sha256, vacancy_id=vacancy_id)

    # The file is written before the commit, so a committed job always has its
    # file. If the commit fails the file is removed again. That includes the
    # rare case where the outcome is unknown (the connection is lost after
    # PostgreSQL applied the commit): a resume without an owner must not stay
    # on disk, and such a job ends as failed instead of running.
    await storage.save(storage_key, data)
    try:
        await session.commit()
    except BaseException:
        try:
            await storage.delete(storage_key)
        except OSError:
            logger.warning("could not remove the stored file of a failed upload (resume %s)", resume_id)
        raise

    return AcceptedUpload(job_id=job.id, employee_id=employee_id, status="queued", created=True)
