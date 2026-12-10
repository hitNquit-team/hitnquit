from __future__ import annotations

import math
import os
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, NoReturn

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

# The key must be in the environment before any application module reads the
# settings, and tests must never depend on (or learn) a developer's real key.
# 64+ characters, so the same key can also sign the HS512 token of a negative test.
TEST_JWT_SECRET = "test-only-signing-key-that-is-never-used-outside-of-the-pytest-suite"
os.environ["AUTH_JWT_SECRET"] = TEST_JWT_SECRET

from app.core.security import create_access_token  # noqa: E402
from app.db.models import Employee, ExitFeedback, Resume, Tenant, Vacancy  # noqa: E402
from app.services.similarity_search import SimilarProfile  # noqa: E402

EMBEDDING_DIMENSION = 384
_FIXTURE_NAMESPACE = uuid.UUID("c6d6c6d3-61db-4c0f-a0ca-5db6977fd1a7")
_FEEDBACK_SUBMITTED_AT = datetime(2025, 1, 1, tzinfo=timezone.utc)

# GitHub Actions (and most CI systems) set CI=true.
RUNNING_IN_CI = os.getenv("CI", "").strip().lower() in {"1", "true", "yes"}


def _stable_id(kind: str, key: str) -> uuid.UUID:
    return uuid.uuid5(_FIXTURE_NAMESPACE, f"{kind}:{key}")


def _skip_or_fail(reason: str) -> NoReturn:
    """Skip on a developer machine; fail in CI, where a skipped test proves nothing."""
    if RUNNING_IN_CI:
        pytest.fail(f"{reason} (skipping is not allowed in CI)", pytrace=False)
    pytest.skip(reason)


def _skipped_in_ci(config: pytest.Config) -> int:
    """Number of skipped tests when the run is not allowed to skip any."""
    if not RUNNING_IN_CI:
        return 0
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    return 0 if reporter is None else len(reporter.stats.get("skipped", []))


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    skipped = _skipped_in_ci(config)
    if skipped:
        terminalreporter.section("skipped tests are not allowed in CI", red=True, bold=True)
        terminalreporter.line(f"{skipped} test(s) were skipped, so this run is reported as failed.")


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail a CI run that skipped anything, whatever the reason for the skip."""
    if exitstatus == pytest.ExitCode.OK and _skipped_in_ci(session.config):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def tenant_ids() -> dict[str, uuid.UUID]:
    return {
        "local": uuid.UUID("00000000-0000-0000-0000-000000000101"),
        "other": uuid.UUID("00000000-0000-0000-0000-000000000102"),
    }


@pytest.fixture
def tenant_id(tenant_ids: dict[str, uuid.UUID]) -> uuid.UUID:
    return tenant_ids["local"]


@pytest.fixture
def other_tenant_id(tenant_ids: dict[str, uuid.UUID]) -> uuid.UUID:
    return tenant_ids["other"]


@pytest.fixture
def make_token() -> Callable[..., str]:
    """Issue an access token the way scripts/dev_token.py does."""

    def build(
        tenant_id: uuid.UUID,
        role: str = "hr_manager",
        *,
        expires_in: timedelta = timedelta(minutes=5),
        secret: str = TEST_JWT_SECRET,
        subject: str = "test-user",
    ) -> str:
        return create_access_token(
            secret=secret,
            subject=subject,
            tenant_id=tenant_id,
            role=role,
            expires_in=expires_in,
        )

    return build


@pytest.fixture
def auth_headers(make_token: Callable[..., str], tenant_id: uuid.UUID) -> Callable[..., dict[str, str]]:
    """Authorization header; by default an hr_manager of the local tenant."""

    def build(tenant: uuid.UUID | None = None, role: str = "hr_manager") -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(tenant or tenant_id, role)}"}

    return build


@pytest.fixture
def candidate_embedding() -> list[float]:
    return [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)


@pytest.fixture
def tenure_months() -> dict[str, int]:
    return {"early_exit": 6, "middle": 24, "long": 36}


@pytest.fixture
def cosine_similarity() -> Callable[[Sequence[float], Sequence[float]], float]:
    def calculate(left: Sequence[float], right: Sequence[float]) -> float:
        if len(left) != len(right):
            raise ValueError("vectors must have the same dimension")
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
        if left_norm == 0 or right_norm == 0:
            raise ValueError("cosine similarity is undefined for a zero vector")
        return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)

    return calculate


@pytest.fixture
def profile_factory() -> Callable[..., SimilarProfile]:
    def build(
        key: str,
        *,
        similarity: float,
        tenure: int | None,
        exit_reason: str = "resignation",
    ) -> SimilarProfile:
        return SimilarProfile(
            employee_id=_stable_id("profile", key),
            similarity=similarity,
            exit_reason=exit_reason,
            tenure_months=tenure,
        )

    return build


@pytest_asyncio.fixture
async def test_db_session() -> AsyncSession:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        _skip_or_fail("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    url = make_url(database_url).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(url)
    try:
        connection = await engine.connect()
    except (OSError, SQLAlchemyError) as exc:
        await engine.dispose()
        _skip_or_fail(f"test database is unavailable: {exc}")

    transaction = await connection.begin()
    session = AsyncSession(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        await session.close()
        if transaction.is_active:
            await transaction.rollback()
        await connection.close()
        await engine.dispose()


@pytest.fixture
def add_employee_profile(
    test_db_session: AsyncSession,
) -> Callable[..., Any]:
    async def add(
        *,
        key: str,
        tenant_id: uuid.UUID,
        embedding: Sequence[float] | None,
        tenure: int | None,
        exit_reason: str | None,
    ) -> uuid.UUID:
        employee_id = _stable_id("employee", key)
        test_db_session.add(
            Employee(
                id=employee_id,
                tenant_id=tenant_id,
                status="exited" if exit_reason is not None else "active",
                source_dataset="prediction-tests",
                source_record_id=key,
                tenure_months=tenure,
            )
        )
        if embedding is not None:
            test_db_session.add(
                Resume(
                    id=_stable_id("resume", key),
                    employee_id=employee_id,
                    embedding=list(embedding),
                )
            )
        if exit_reason is not None:
            test_db_session.add(
                ExitFeedback(
                    id=_stable_id("feedback", key),
                    employee_id=employee_id,
                    exit_reason=exit_reason,
                    source_dataset="prediction-tests",
                    source_record_id=key,
                    submitted_at=_FEEDBACK_SUBMITTED_AT,
                )
            )
        await test_db_session.flush()
        return employee_id

    return add


@pytest_asyncio.fixture
async def prediction_scenario(
    test_db_session: AsyncSession,
    tenant_ids: dict[str, uuid.UUID],
    candidate_embedding: list[float],
    add_employee_profile: Callable[..., Any],
) -> Callable[..., Any]:
    for key, tenant_id in tenant_ids.items():
        test_db_session.add(Tenant(id=tenant_id, name=f"Prediction test {key}"))
    await test_db_session.flush()

    vacancy_ids = {
        "vacancy_id": (_stable_id("vacancy", "local-1"), tenant_ids["local"]),
        "second_vacancy_id": (_stable_id("vacancy", "local-2"), tenant_ids["local"]),
        "other_vacancy_id": (_stable_id("vacancy", "other-1"), tenant_ids["other"]),
    }
    for key, (vacancy_id, tenant_id) in vacancy_ids.items():
        test_db_session.add(Vacancy(id=vacancy_id, tenant_id=tenant_id, title=f"Test vacancy {key}"))
    await test_db_session.flush()

    async def seed(history: Sequence[dict[str, Any]] | None = None) -> dict[str, Any]:
        candidate_id = _stable_id("employee", "candidate")
        resume_id = _stable_id("resume", "candidate")
        test_db_session.add(
            Employee(
                id=candidate_id,
                tenant_id=tenant_ids["local"],
                status="active",
                source_dataset="prediction-tests",
                source_record_id="candidate",
            )
        )
        test_db_session.add(
            Resume(
                id=resume_id,
                employee_id=candidate_id,
                embedding=candidate_embedding,
            )
        )
        await test_db_session.flush()

        if history is None:
            history = (
                {
                    "key": "history-early",
                    "embedding": candidate_embedding,
                    "tenure": 6,
                    "exit_reason": "relocation",
                },
                {
                    "key": "history-middle",
                    "embedding": [0.8, 0.6] + [0.0] * (EMBEDDING_DIMENSION - 2),
                    "tenure": 24,
                    "exit_reason": "management",
                },
                {
                    "key": "history-long",
                    "embedding": [0.6, 0.8] + [0.0] * (EMBEDDING_DIMENSION - 2),
                    "tenure": 36,
                    "exit_reason": "resignation",
                },
            )

        neighbor_ids = []
        for item in history:
            neighbor_ids.append(
                await add_employee_profile(
                    key=item["key"],
                    tenant_id=item.get("tenant_id", tenant_ids["local"]),
                    embedding=item["embedding"],
                    tenure=item["tenure"],
                    exit_reason=item["exit_reason"],
                )
            )

        # Keep the seeded rows when the code under test rolls its transaction
        # back, as a real request would find them: commit() only releases the
        # session's savepoint, and the fixture still rolls everything back.
        await test_db_session.commit()

        return {
            "tenant_id": tenant_ids["local"],
            "other_tenant_id": tenant_ids["other"],
            "candidate_id": candidate_id,
            "resume_id": resume_id,
            "candidate_embedding": candidate_embedding,
            "neighbor_ids": neighbor_ids,
            **{key: vacancy_id for key, (vacancy_id, _) in vacancy_ids.items()},
        }

    return seed


@asynccontextmanager
async def _api_client(
    session: AsyncSession,
    headers: dict[str, str] | None = None,
) -> AsyncIterator[AsyncClient]:
    """Client of the API whose requests run inside the test transaction."""
    from app.db.session import get_db
    from app.main import app

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers=headers,
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest_asyncio.fixture
async def api_client(
    test_db_session: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> AsyncClient:
    """Client authenticated as an hr_manager of the local tenant.

    Pass ``headers=auth_headers(other_tenant_id)`` to one request to act as
    somebody else.
    """
    async with _api_client(test_db_session, auth_headers()) as client:
        yield client


@pytest_asyncio.fixture
async def anonymous_client(test_db_session: AsyncSession) -> AsyncClient:
    """Client that sends no access token."""
    async with _api_client(test_db_session) as client:
        yield client
