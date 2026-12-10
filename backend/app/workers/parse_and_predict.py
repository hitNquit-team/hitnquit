"""The ``parse_and_predict`` job: resume file -> profile -> vector -> prediction.

Steps, in order:

1. **parse** - read the original from file storage and turn it into a
   ``parsed-profile-v1`` profile (Model 1);
2. **embed** - render the profile and its vacancy with the profile text
   template and turn the text into a vector;
3. **predict** - run Model 2 through ``create_prediction`` and store the
   prediction.

Repeating a job never makes a second resume or prediction:

* parse and embed write to the resume row of the job and are committed as
  they finish. A repeated attempt finds the step done (same parser version;
  same text, template and model) and skips it. Running it again anyway would
  write the same values to the same row;
* predict is not committed here. The worker commits it together with the
  "completed" state of the job, so a job that is not completed has no
  prediction, and a completed job is never taken again.

A prediction with status ``insufficient_data`` is a result, not a failure:
the job is completed and carries that prediction.

Nothing from the document reaches the log or the job row: failures are
reported as fixed codes and unexpected parser errors by their type only.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, Job, Resume, Vacancy
from app.schemas.profile import ParsedProfileV1
from app.services.embedding_service import EmbeddingService
from app.services.file_storage import FileNotFoundInStorageError, FileStorage
from app.services.prediction_service import (
    AuthorizedTenantContext,
    RetentionPredictor,
    TenantResourceNotFoundError,
    WeightedRetentionPredictor,
    create_prediction,
)
from app.services.profile_text import PROFILE_TEXT_VERSION, VacancyContext, build_candidate_profile_text
from app.services.resume_parser.errors import ResumeParsingError
from app.services.resume_parser.interface import ResumeParser
from app.services.resume_profiles import store_parsed_profile, stored_profile
from app.workers.runner import JobError, JobResult

logger = logging.getLogger(__name__)


@contextmanager
def _step(name: str) -> Iterator[dict[str, str]]:
    """Log how long a step took and how it ended.

    The block may set ``outcome`` in the yielded dict (``done`` by default,
    for example ``skipped``); a ``JobError`` is logged as ``failed`` with its
    code and raised on.
    """
    details = {"outcome": "done"}
    started = time.perf_counter()
    try:
        yield details
    except JobError as exc:
        details["outcome"] = "failed"
        details["error_code"] = exc.code
        raise
    except BaseException:
        details["outcome"] = "failed"
        raise
    finally:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.info(
            "step %s %s in %.0f ms",
            name,
            details["outcome"],
            duration_ms,
            extra={"step": name, "duration_ms": duration_ms, **details},
        )


@dataclass(frozen=True, slots=True)
class ParseAndPredict:
    """Handler of ``parse_and_predict`` jobs; see the module docstring."""

    storage: FileStorage
    parser: ResumeParser
    embeddings: EmbeddingService
    predictor_factory: Callable[[], RetentionPredictor] = WeightedRetentionPredictor

    async def __call__(self, session: AsyncSession, job: Job) -> JobResult:
        resume, vacancy = await self._load(session, job)
        with _step("parse") as step:
            profile = await self._parse(session, resume, step)
        with _step("embed") as step:
            await self._embed(session, resume, profile, vacancy, step)
        with _step("predict") as step:
            result = await self._predict(session, job, resume, vacancy, step)
        return result

    async def _load(self, session: AsyncSession, job: Job) -> tuple[Resume, Vacancy]:
        """Load the job's resume and vacancy, both from the job's own tenant."""
        resume = None
        vacancy = None
        if job.resume_id is not None and job.vacancy_id is not None:
            resume = await session.scalar(
                select(Resume)
                .join(Employee, Employee.id == Resume.employee_id)
                .where(Resume.id == job.resume_id, Employee.tenant_id == job.tenant_id)
            )
            vacancy = await session.scalar(
                select(Vacancy).where(Vacancy.id == job.vacancy_id, Vacancy.tenant_id == job.tenant_id)
            )
        if resume is None or vacancy is None or not resume.storage_key or not resume.mime_type:
            # The job was not created by an upload, or its rows are gone:
            # no later attempt can find them.
            logger.error("the job has no resume file or vacancy to work with")
            raise JobError("INTERNAL_ERROR", retryable=False)
        return resume, vacancy

    async def _parse(self, session: AsyncSession, resume: Resume, step: dict[str, str]) -> ParsedProfileV1:
        if resume.parser_version == self.parser.parser_version:
            profile = stored_profile(resume)
            if profile is not None:
                step["outcome"] = "skipped"
                return profile

        try:
            content = await self.storage.read(resume.storage_key)
        except FileNotFoundInStorageError as exc:
            # The row is committed only after the file is saved, so a missing
            # file means the storage is not reachable from this worker (for
            # example the volume is not mounted yet). Worth another attempt.
            logger.error("the resume file is not in file storage")
            raise JobError("INTERNAL_ERROR", retryable=True) from exc

        try:
            parsed = await asyncio.to_thread(self.parser.parse, content, mime_type=resume.mime_type)
        except ResumeParsingError as exc:
            raise JobError(exc.code, retryable=False) from exc
        except Exception as exc:
            # A defect of the parser on this document: the same input fails
            # the same way. The message may quote the document, so only the
            # type is logged.
            logger.error("the parser raised %s", type(exc).__name__)
            raise JobError("PARSING_FAILED", retryable=False) from None

        store_parsed_profile(resume, parsed.profile)
        await session.commit()
        return parsed.profile

    async def _embed(
        self,
        session: AsyncSession,
        resume: Resume,
        profile: ParsedProfileV1,
        vacancy: Vacancy,
        step: dict[str, str],
    ) -> None:
        try:
            text = build_candidate_profile_text(
                profile,
                VacancyContext(title=vacancy.title, department=vacancy.department, description=vacancy.description),
            )
        except ValueError as exc:
            # Nothing to describe the candidate with, or a vacancy without a
            # title: the same input gives the same answer on every attempt.
            logger.error("the profile text could not be built: %s", type(exc).__name__)
            raise JobError("EMBEDDING_FAILED", retryable=False) from None
        model_id = self.embeddings.model_id
        if (
            resume.embedding is not None
            and resume.profile_text == text
            and resume.profile_text_version == PROFILE_TEXT_VERSION
            and resume.embedding_model == model_id
        ):
            step["outcome"] = "skipped"
            return

        try:
            (vector,) = await asyncio.to_thread(self.embeddings.embed, [text])
        except Exception as exc:
            # Typically the model could not be loaded; that can pass.
            logger.error("the embedding service raised %s", type(exc).__name__)
            raise JobError("EMBEDDING_FAILED", retryable=True) from None

        resume.profile_text = text
        resume.profile_text_version = PROFILE_TEXT_VERSION
        resume.embedding = vector
        resume.embedding_model = model_id
        await session.commit()

    async def _predict(
        self,
        session: AsyncSession,
        job: Job,
        resume: Resume,
        vacancy: Vacancy,
        step: dict[str, str],
    ) -> JobResult:
        try:
            run = await create_prediction(
                session,
                auth_context=AuthorizedTenantContext(tenant_id=job.tenant_id),
                employee_id=resume.employee_id,
                resume_id=resume.id,
                vacancy_id=vacancy.id,
                predictor=self.predictor_factory(),
            )
        except (TenantResourceNotFoundError, ValueError) as exc:
            # The input itself is not acceptable to Model 2; it will not change.
            logger.error("Model 2 rejected the job's input: %s", type(exc).__name__)
            raise JobError("PREDICTION_FAILED", retryable=False) from exc
        except Exception as exc:
            # Typically the database. This step sees vectors and ids only, so
            # the traceback is safe to log.
            logger.exception("the prediction could not be calculated or saved")
            raise JobError("PREDICTION_FAILED", retryable=True) from exc

        step["prediction_status"] = run.status
        return JobResult(prediction_id=run.prediction.id)
