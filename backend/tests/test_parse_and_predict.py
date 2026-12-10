"""The parse_and_predict job: file -> profile -> vector -> prediction, run by the worker.

The parser and the embedding model are replaced by deterministic stand-ins;
the queue, the worker, file storage, Model 2 and the database are real.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.logging_config import current_job_id
from app.core.request_id import current_request_id
from app.db.models import Employee, ExitFeedback, Job, Prediction, PredictionMatch, Resume, Vacancy
from app.schemas.profile import ParsedEducationV1, ParsedProfileV1, ParsedRoleV1, ParsedSoftSkillV1
from app.services.embedding_service import EmbeddingError, HashingEmbeddingService
from app.services.file_storage import LocalFileStorage, resume_storage_key
from app.services.job_queue import RetryPolicy, enqueue_job
from app.services.profile_text import (
    PROFILE_TEXT_VERSION,
    HistoricalHiringRecord,
    build_historical_profile_text,
)
from app.services.resume_parser.errors import ParsingFailedError, UnreadableDocumentError
from app.services.resume_parser.interface import MIME_PDF, ParsedResume
from app.services.resume_profiles import stored_profile
from app.workers.parse_and_predict import ParseAndPredict
from app.workers.runner import Worker
from tests.conftest import make_pdf

POLICY = RetryPolicy(max_attempts=3, base_delay=timedelta(0), lock_for=timedelta(minutes=10))
PARSER_VERSION = "stand-in-parser-v1"
SECRET_TEXT = "Jane Doe, jane@example.test, +380 50 000 00 00"

PROFILE = ParsedProfileV1(
    parser_version=PARSER_VERSION,
    headline="Account Manager",
    hard_skills=["CRM", "Excel", "Negotiation"],
    soft_skills=[ParsedSoftSkillV1(skill="Communication", evidence="Presented results to clients")],
    roles=[
        ParsedRoleV1(title="Account Manager", duration_months=30, is_current=True),
        ParsedRoleV1(title="Sales Assistant", duration_months=18),
    ],
    total_experience_months=48,
    education=[ParsedEducationV1(level="bachelor", field="Marketing")],
)


@dataclass
class StandInParser:
    """Returns a fixed profile, or raises what it was told to."""

    error: Exception | None = None
    parser_version: str = PARSER_VERSION
    calls: int = 0
    seen: list[tuple[bytes, str]] = field(default_factory=list)
    context: list[tuple[str | None, str | None]] = field(default_factory=list)

    def parse(self, content: bytes, *, mime_type: str) -> ParsedResume:
        self.calls += 1
        self.seen.append((content, mime_type))
        self.context.append((current_job_id(), current_request_id()))
        if self.error is not None:
            raise self.error
        return ParsedResume(profile=PROFILE, sanitized_text="[NAME] Account Manager")


class CountingEmbeddings(HashingEmbeddingService):
    """The test embedding service; fails the first ``failures`` calls."""

    def __init__(self, failures: int = 0) -> None:
        super().__init__()
        self.failures = failures
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        if self.calls <= self.failures:
            raise EmbeddingError(f"model is not available ({SECRET_TEXT})")
        return super().embed(texts)


@dataclass
class Pipeline:
    db: object
    storage: LocalFileStorage
    tenant_id: uuid.UUID
    vacancy_id: uuid.UUID
    job_type: str

    async def add_history(self, count: int) -> None:
        """Exited employees whose profiles resemble the candidate's."""
        embeddings = HashingEmbeddingService()
        async with self.db.session_factory() as session:
            for index in range(count):
                text = build_historical_profile_text(
                    HistoricalHiringRecord(
                        position="Sales Executive",
                        department="Sales",
                        prior_experience_months=12 * (index + 2),
                        education_level="bachelor",
                        education_field="Marketing",
                    )
                )
                employee = Employee(
                    id=uuid.uuid4(),
                    tenant_id=self.tenant_id,
                    status="exited",
                    source_dataset="test-history",
                    source_record_id=str(index),
                    tenure_months=6 * (index + 1),
                )
                session.add(employee)
                await session.flush()
                session.add(
                    Resume(
                        employee_id=employee.id,
                        profile_text=text,
                        profile_text_version=PROFILE_TEXT_VERSION,
                        embedding=embeddings.embed([text])[0],
                        embedding_model=embeddings.model_id,
                        parser_version="hr-seed-v2",
                    )
                )
                session.add(
                    ExitFeedback(
                        employee_id=employee.id,
                        exit_reason="relocation",
                        source_dataset="test-history",
                        source_record_id=str(index),
                    )
                )
            await session.commit()

    async def upload(self, *, request_id: uuid.UUID | None = None, save_file: bool = True) -> Job:
        """What the upload endpoint leaves behind: candidate, resume, file and queued job."""
        content = make_pdf(SECRET_TEXT.encode())
        async with self.db.session_factory() as session:
            employee = Employee(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                status="candidate",
                source_dataset="resume-upload",
                source_record_id=str(uuid.uuid4()),
            )
            session.add(employee)
            await session.flush()
            resume = Resume(
                id=uuid.uuid4(),
                employee_id=employee.id,
                processing_status="pending",
                mime_type=MIME_PDF,
            )
            resume.storage_key = resume_storage_key(self.tenant_id, resume.id)
            session.add(resume)
            await session.flush()
            if save_file:
                await self.storage.save(resume.storage_key, content)
            job = await enqueue_job(
                session,
                tenant_id=self.tenant_id,
                job_type=self.job_type,
                resume_id=resume.id,
                vacancy_id=self.vacancy_id,
                request_id=request_id,
            )
            await session.commit()
            return job

    def worker(self, parser: StandInParser, embeddings: HashingEmbeddingService, **changes: object) -> Worker:
        handler = ParseAndPredict(storage=self.storage, parser=parser, embeddings=embeddings, **changes)
        return Worker(self.db.session_factory, {self.job_type: handler}, POLICY, poll_seconds=0.01)

    async def job(self, job_id: uuid.UUID) -> Job:
        async with self.db.session_factory() as session:
            return await session.get(Job, job_id)

    async def resume(self, job: Job) -> Resume:
        async with self.db.session_factory() as session:
            return await session.get(Resume, job.resume_id)

    async def predictions(self) -> list[Prediction]:
        async with self.db.session_factory() as session:
            result = await session.scalars(
                select(Prediction)
                .join(Employee, Employee.id == Prediction.employee_id)
                .where(Employee.tenant_id == self.tenant_id)
            )
            return list(result)

    async def count(self, model: type, *conditions: object) -> int:
        async with self.db.session_factory() as session:
            statement = select(func.count()).select_from(model)
            if model is not Employee:
                statement = statement.join(Employee, Employee.id == model.employee_id)
            return await session.scalar(statement.where(Employee.tenant_id == self.tenant_id, *conditions))


@pytest_asyncio.fixture
async def pipeline(committed_db, tmp_path) -> Pipeline:
    tenant_id = await committed_db.new_tenant()
    async with committed_db.session_factory() as session:
        vacancy = Vacancy(tenant_id=tenant_id, title="Sales Executive", department="Sales")
        session.add(vacancy)
        await session.commit()
    return Pipeline(
        db=committed_db,
        storage=LocalFileStorage(tmp_path / "storage"),
        tenant_id=tenant_id,
        vacancy_id=vacancy.id,
        # A type of its own, so the worker of a test takes only that test's jobs.
        job_type=f"test-{uuid.uuid4()}",
    )


@pytest.mark.asyncio
async def test_uploaded_resume_becomes_a_profile_a_vector_and_a_prediction(pipeline) -> None:
    await pipeline.add_history(4)
    job = await pipeline.upload()
    parser, embeddings = StandInParser(), CountingEmbeddings()

    assert await pipeline.worker(parser, embeddings).run_once() is True

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 1, None)
    assert stored.finished_at is not None

    # The parser received the stored original and the type detected at upload.
    assert parser.seen == [(make_pdf(SECRET_TEXT.encode()), MIME_PDF)]

    resume = await pipeline.resume(job)
    assert resume.processing_status == "completed"
    assert stored_profile(resume) == PROFILE
    assert resume.parser_version == PARSER_VERSION
    assert resume.profile_text_version == PROFILE_TEXT_VERSION
    assert resume.embedding_model == embeddings.model_id
    assert len(resume.embedding) == embeddings.dimension
    assert list(resume.embedding) == pytest.approx(embeddings.embed([resume.profile_text])[0], abs=1e-6)
    # The text that is vectorized: the vacancy and the profile, nothing personal.
    assert resume.profile_text.splitlines()[:2] == ["Position: Sales Executive", "Department: Sales"]
    assert "CRM" in resume.profile_text
    assert "Jane" not in resume.profile_text and "@" not in resume.profile_text

    (prediction,) = await pipeline.predictions()
    assert stored.prediction_id == prediction.id
    assert (prediction.employee_id, prediction.resume_id) == (resume.employee_id, resume.id)
    assert prediction.vacancy_id == pipeline.vacancy_id
    assert prediction.evidence["status"] == "completed"
    assert prediction.predicted_tenure is not None and prediction.risk_score is not None
    async with pipeline.db.session_factory() as session:
        matches = await session.scalar(
            select(func.count()).select_from(PredictionMatch).where(PredictionMatch.prediction_id == prediction.id)
        )
    assert matches == 4

    # The person stays a candidate; nothing was duplicated.
    assert await pipeline.count(Employee, Employee.status == "candidate") == 1
    assert await pipeline.count(Resume, Resume.storage_key.is_not(None)) == 1


@pytest.mark.asyncio
async def test_too_little_history_completes_the_job_with_an_insufficient_data_prediction(pipeline) -> None:
    await pipeline.add_history(2)
    job = await pipeline.upload()

    await pipeline.worker(StandInParser(), CountingEmbeddings()).run_once()

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.error_code) == ("completed", None)
    (prediction,) = await pipeline.predictions()
    assert stored.prediction_id == prediction.id
    assert prediction.evidence["status"] == "insufficient_data"
    assert (prediction.predicted_tenure, prediction.risk_score, prediction.confidence) == (None, None, None)
    assert (await pipeline.resume(job)).processing_status == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [
        pytest.param(UnreadableDocumentError("no text layer"), "UNREADABLE_DOCUMENT", id="unreadable"),
        pytest.param(ParsingFailedError("not a resume"), "PARSING_FAILED", id="not_a_resume"),
        pytest.param(RuntimeError(f"cannot read: {SECRET_TEXT}"), "PARSING_FAILED", id="parser_defect"),
    ],
)
async def test_document_the_parser_rejects_fails_the_job_at_once_with_its_code(
    pipeline, caplog, error, code
) -> None:
    await pipeline.add_history(4)
    job = await pipeline.upload()
    parser = StandInParser(error=error)
    embeddings = CountingEmbeddings()
    worker = pipeline.worker(parser, embeddings)

    with caplog.at_level(logging.DEBUG):
        assert await worker.run_once() is True
        assert await worker.run_once() is False

    stored = await pipeline.job(job.id)
    # Another attempt would read the same document: there is none.
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 1, code)
    assert stored.prediction_id is None
    assert (parser.calls, embeddings.calls) == (1, 0)

    resume = await pipeline.resume(job)
    assert resume.processing_status == "failed"
    assert (resume.parsed_skills, resume.embedding, resume.profile_text) == (None, None, None)
    assert await pipeline.predictions() == []
    # Whatever the parser said about the document stays out of the log.
    assert "Jane" not in caplog.text and "jane@example.test" not in caplog.text


@pytest.mark.asyncio
async def test_failed_embedding_is_retried_without_parsing_again(pipeline, caplog) -> None:
    await pipeline.add_history(4)
    job = await pipeline.upload()
    parser, embeddings = StandInParser(), CountingEmbeddings(failures=1)
    worker = pipeline.worker(parser, embeddings)

    with caplog.at_level(logging.DEBUG):
        assert await worker.run_once() is True
        after_first = await pipeline.job(job.id)
        assert (after_first.status, after_first.attempts, after_first.error_code) == ("queued", 1, "EMBEDDING_FAILED")
        # The finished step is kept.
        assert stored_profile(await pipeline.resume(job)) == PROFILE

        assert await worker.run_once() is True

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 2, None)
    assert (parser.calls, embeddings.calls) == (1, 2)
    assert len(await pipeline.predictions()) == 1
    assert "Jane" not in caplog.text


@pytest.mark.asyncio
async def test_embedding_that_never_works_fails_the_job_after_the_last_attempt(pipeline) -> None:
    job = await pipeline.upload()
    worker = pipeline.worker(StandInParser(), CountingEmbeddings(failures=99))

    for _ in range(POLICY.max_attempts):
        assert await worker.run_once() is True
    assert await worker.run_once() is False

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "EMBEDDING_FAILED")
    assert await pipeline.predictions() == []
    assert (await pipeline.resume(job)).processing_status == "failed"


@pytest.mark.asyncio
async def test_repeating_a_job_after_a_crash_duplicates_nothing(pipeline) -> None:
    """The worker dies after the prediction is calculated but before the job is completed."""
    await pipeline.add_history(4)
    job = await pipeline.upload()
    parser, embeddings = StandInParser(), CountingEmbeddings()
    crashes = iter([True, False])

    class CrashingOnce:
        def __init__(self) -> None:
            self.handler = ParseAndPredict(storage=pipeline.storage, parser=parser, embeddings=embeddings)

        async def __call__(self, session, claimed):
            result = await self.handler(session, claimed)
            if next(crashes):
                raise RuntimeError("the worker process was killed")
            return result

    worker = Worker(pipeline.db.session_factory, {pipeline.job_type: CrashingOnce()}, POLICY, poll_seconds=0.01)

    assert await worker.run_once() is True
    interrupted = await pipeline.job(job.id)
    assert (interrupted.status, interrupted.attempts) == ("queued", 1)
    # The prediction of the interrupted attempt was never committed.
    assert await pipeline.predictions() == []

    assert await worker.run_once() is True

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("completed", 2, None)
    # Parse and embed found their work done; predict ran again from nothing.
    assert (parser.calls, embeddings.calls) == (1, 1)
    (prediction,) = await pipeline.predictions()
    assert stored.prediction_id == prediction.id
    assert await pipeline.count(Employee, Employee.status == "candidate") == 1
    assert await pipeline.count(Resume, Resume.storage_key.is_not(None)) == 1
    assert await pipeline.count(Prediction) == 1


@pytest.mark.asyncio
async def test_result_does_not_depend_on_how_many_attempts_it_took(pipeline) -> None:
    await pipeline.add_history(5)
    direct = await pipeline.upload()
    retried = await pipeline.upload()

    await pipeline.worker(StandInParser(), CountingEmbeddings()).run_once()
    flaky = pipeline.worker(StandInParser(), CountingEmbeddings(failures=1))
    await flaky.run_once()
    await flaky.run_once()

    first, second = await pipeline.resume(direct), await pipeline.resume(retried)
    assert first.profile_text == second.profile_text
    assert list(first.embedding) == list(second.embedding)
    predictions = {prediction.resume_id: prediction for prediction in await pipeline.predictions()}
    assert len(predictions) == 2
    for name in ("predicted_tenure", "risk_score", "confidence", "likely_reason"):
        assert getattr(predictions[first.id], name) == getattr(predictions[second.id], name)


@pytest.mark.asyncio
async def test_prediction_that_cannot_be_calculated_fails_with_prediction_failed(pipeline) -> None:
    await pipeline.add_history(4)
    job = await pipeline.upload()

    class BrokenPredictor:
        async def predict(self, *, candidate_embedding, neighbors):
            raise ValueError("no usable neighbours")

    worker = pipeline.worker(StandInParser(), CountingEmbeddings(), predictor_factory=BrokenPredictor)
    for _ in range(POLICY.max_attempts):
        await worker.run_once()

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "PREDICTION_FAILED")
    assert await pipeline.predictions() == []
    # The earlier steps are kept: the profile is still readable.
    assert stored_profile(await pipeline.resume(job)) == PROFILE


@pytest.mark.asyncio
async def test_missing_file_is_retried_and_then_reported_as_an_internal_error(pipeline) -> None:
    job = await pipeline.upload(save_file=False)
    parser = StandInParser()
    worker = pipeline.worker(parser, CountingEmbeddings())

    await worker.run_once()
    assert ((await pipeline.job(job.id)).status, parser.calls) == ("queued", 0)
    for _ in range(POLICY.max_attempts - 1):
        await worker.run_once()

    stored = await pipeline.job(job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 3, "INTERNAL_ERROR")


@pytest.mark.asyncio
async def test_job_never_reads_a_resume_or_vacancy_of_another_tenant(pipeline) -> None:
    other_tenant = await pipeline.db.new_tenant()
    foreign_job = await pipeline.upload()
    async with pipeline.db.session_factory() as session:
        # A job row that names another tenant's resume and vacancy.
        row = await session.get(Job, foreign_job.id)
        row.tenant_id = other_tenant
        await session.commit()
    parser = StandInParser()

    await pipeline.worker(parser, CountingEmbeddings()).run_once()

    stored = await pipeline.job(foreign_job.id)
    assert (stored.status, stored.attempts, stored.error_code) == ("failed", 1, "INTERNAL_ERROR")
    assert parser.calls == 0
    assert await pipeline.predictions() == []


@pytest.mark.asyncio
async def test_every_step_is_logged_with_its_duration_job_and_request(pipeline, caplog) -> None:
    await pipeline.add_history(4)
    request_id = uuid.uuid4()
    job = await pipeline.upload(request_id=request_id)
    parser = StandInParser()

    with caplog.at_level(logging.INFO):
        await pipeline.worker(parser, CountingEmbeddings()).run_once()

    # Code that runs inside a step sees both ids, so its log lines carry them.
    assert parser.context == [(str(job.id), str(request_id))]

    steps = {record.step: record for record in caplog.records if getattr(record, "step", None)}
    assert set(steps) == {"parse", "embed", "predict"}
    for record in steps.values():
        assert record.outcome == "done"
        assert isinstance(record.duration_ms, float) and record.duration_ms >= 0
    assert steps["predict"].prediction_status == "completed"

    finished = [record for record in caplog.records if getattr(record, "outcome", None) == "completed"]
    assert len(finished) == 1
    assert (finished[0].job_type, finished[0].attempt) == (pipeline.job_type, 1)
    assert finished[0].duration_ms >= max(record.duration_ms for record in steps.values())
    # Outside the job the ids are gone.
    assert (current_job_id(), current_request_id()) == (None, None)


@pytest.mark.asyncio
async def test_skipped_steps_are_logged_as_skipped(pipeline, caplog) -> None:
    await pipeline.add_history(4)
    await pipeline.upload()
    worker = pipeline.worker(StandInParser(), CountingEmbeddings(), predictor_factory=_FailsOnce())

    with caplog.at_level(logging.INFO):
        await worker.run_once()
        caplog.clear()
        await worker.run_once()

    outcomes = {record.step: record.outcome for record in caplog.records if getattr(record, "step", None)}
    assert outcomes == {"parse": "skipped", "embed": "skipped", "predict": "done"}


class _FailsOnce:
    """Predictor factory whose first predictor cannot calculate anything."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self):
        from app.services.prediction_service import WeightedRetentionPredictor

        self.calls += 1
        if self.calls == 1:
            class Broken:
                async def predict(self, *, candidate_embedding, neighbors):
                    raise ValueError("first attempt")

            return Broken()
        return WeightedRetentionPredictor()
