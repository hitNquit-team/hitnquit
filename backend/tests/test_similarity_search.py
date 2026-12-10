from __future__ import annotations

import math
import os
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ClauseElement, Executable

from app.db.models import Employee, ExitFeedback, Resume, Tenant
from app.services import similarity_search
from app.services.similarity_search import (
    HNSW_EF_SEARCH,
    _needs_exact_search,
    apply_scan_settings,
    candidate_pool_size,
    find_similar_profiles,
    search_statement,
)

EMBEDDING_DIMENSION = 384
TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
OTHER_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")
CANDIDATE_ID = uuid.UUID("00000000-0000-0000-0000-000000000010")
HNSW_INDEX_NAME = "ix_resumes_embedding_hnsw_cosine"
# More rows than one index pass yields (hnsw.ef_search) and than the candidate pool holds.
CROWD = HNSW_EF_SEARCH + 50
_SEARCH_STATEMENT_MARKER = "WITH nearest AS MATERIALIZED"


def _vector(first: float, second: float = 0.0) -> list[float]:
    return [first, second] + [0.0] * (EMBEDDING_DIMENSION - 2)


def _vector_with_similarity(similarity: float) -> list[float]:
    """A unit vector whose cosine similarity to ``_vector(1.0)`` is ``similarity``."""
    return _vector(similarity, math.sqrt(1.0 - similarity * similarity))


def _descending(highest: float, count: int, step: float = 0.001) -> list[float]:
    """``count`` distinct similarities going down from ``highest``."""
    return [highest - step * position for position in range(count)]


class _Explain(Executable, ClauseElement):
    """``EXPLAIN <statement>`` that keeps the statement's own bind parameters."""

    inherit_cache = False

    def __init__(self, statement: ClauseElement) -> None:
        self.statement = statement


@compiles(_Explain, "postgresql")
def _compile_explain(element: _Explain, compiler: Any, **kw: Any) -> str:
    return f"EXPLAIN {compiler.process(element.statement, **kw)}"


class SimilaritySearchIntegrationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        database_url = os.getenv("TEST_DATABASE_URL")
        if not database_url:
            self.skipTest("TEST_DATABASE_URL is required for PostgreSQL integration tests")
        database_url = make_url(database_url).set(drivername="postgresql+asyncpg")

        self.engine = create_async_engine(database_url)
        try:
            async with self.engine.connect():
                pass
        except (OSError, SQLAlchemyError) as exc:
            await self.engine.dispose()
            self.skipTest(f"test database is unavailable: {exc}")

        self.session = AsyncSession(self.engine)
        await self.session.begin()
        self.session.add_all(
            [
                Tenant(id=TENANT_ID, name="Tenant A"),
                Tenant(id=OTHER_TENANT_ID, name="Tenant B"),
            ]
        )
        await self.session.flush()
        await self._add_employee(
            CANDIDATE_ID,
            TENANT_ID,
            _vector(1.0),
            feedback_reason=None,
        )

    async def asyncTearDown(self) -> None:
        if hasattr(self, "session"):
            await self.session.rollback()
        if hasattr(self, "engine"):
            await self.engine.dispose()

    async def _add_employee(
        self,
        employee_id: uuid.UUID,
        tenant_id: uuid.UUID,
        embedding: list[float] | None,
        feedback_reason: str | None,
        submitted_at: datetime | None = None,
        tenure_months: int | None = 12,
        status: str | None = None,
    ) -> None:
        self.session.add(
            Employee(
                id=employee_id,
                tenant_id=tenant_id,
                # Without a recorded reason the person counts as still employed.
                status=status or ("exited" if (feedback_reason or "").strip() else "active"),
                source_dataset="test",
                source_record_id=str(employee_id),
                tenure_months=tenure_months,
            )
        )
        if embedding is not None:
            self.session.add(
                Resume(
                    id=uuid.uuid5(employee_id, "resume"),
                    employee_id=employee_id,
                    embedding=embedding,
                )
            )
        if feedback_reason is not None:
            self.session.add(
                ExitFeedback(
                    id=uuid.uuid5(employee_id, "feedback"),
                    employee_id=employee_id,
                    exit_reason=feedback_reason,
                    source_dataset="test",
                    source_record_id=str(employee_id),
                    submitted_at=submitted_at,
                )
            )
        await self.session.flush()

    async def test_returns_at_most_k_sorted_and_excludes_ineligible_profiles(self) -> None:
        eligible_high = uuid.UUID("00000000-0000-0000-0000-000000000011")
        eligible_low = uuid.UUID("00000000-0000-0000-0000-000000000012")
        other_tenant = uuid.UUID("00000000-0000-0000-0000-000000000013")
        no_embedding = uuid.UUID("00000000-0000-0000-0000-000000000014")
        no_feedback = uuid.UUID("00000000-0000-0000-0000-000000000015")
        blank_feedback = uuid.UUID("00000000-0000-0000-0000-000000000016")

        await self._add_employee(eligible_high, TENANT_ID, _vector(1.0), "resignation")
        await self._add_employee(eligible_low, TENANT_ID, _vector(0.8, 0.6), "relocation")
        await self._add_employee(other_tenant, OTHER_TENANT_ID, _vector(1.0), "other")
        await self._add_employee(no_embedding, TENANT_ID, None, "missing profile")
        await self._add_employee(no_feedback, TENANT_ID, _vector(1.0), None)
        await self._add_employee(blank_feedback, TENANT_ID, _vector(1.0), "   ")

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=2,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([eligible_high, eligible_low], [result.employee_id for result in results])
        self.assertEqual(2, len(results))
        self.assertGreaterEqual(results[0].similarity, results[1].similarity)
        self.assertEqual(["resignation", "relocation"], [result.exit_reason for result in results])

    async def test_excludes_zero_and_negative_similarity(self) -> None:
        zero_similarity = uuid.UUID("00000000-0000-0000-0000-000000000021")
        negative_similarity = uuid.UUID("00000000-0000-0000-0000-000000000022")

        await self._add_employee(zero_similarity, TENANT_ID, _vector(0.0, 1.0), "orthogonal")
        await self._add_employee(negative_similarity, TENANT_ID, _vector(-1.0), "opposite")

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([], results)

    async def test_equal_similarity_uses_employee_id_as_tiebreaker(self) -> None:
        first = uuid.UUID("00000000-0000-0000-0000-000000000031")
        second = uuid.UUID("00000000-0000-0000-0000-000000000032")

        await self._add_employee(second, TENANT_ID, _vector(1.0), "second")
        await self._add_employee(first, TENANT_ID, _vector(1.0), "first")

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([first, second], [result.employee_id for result in results])

    async def test_returns_fewer_than_k_without_padding(self) -> None:
        only_match = uuid.UUID("00000000-0000-0000-0000-000000000041")
        await self._add_employee(only_match, TENANT_ID, _vector(1.0), "only match")

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=5,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([only_match], [result.employee_id for result in results])

    async def test_excludes_missing_tenure_before_applying_limit(self) -> None:
        missing_tenure = uuid.UUID("00000000-0000-0000-0000-000000000045")
        valid_match = uuid.UUID("00000000-0000-0000-0000-000000000046")
        await self._add_employee(
            missing_tenure,
            TENANT_ID,
            _vector(1.0),
            "missing tenure",
            tenure_months=None,
        )
        await self._add_employee(
            valid_match,
            TENANT_ID,
            _vector(0.9, 0.435889894),
            "valid match",
            tenure_months=18,
        )

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=1,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([valid_match], [result.employee_id for result in results])

    async def test_returns_each_employee_once_when_multiple_resumes_match(self) -> None:
        employee_id = uuid.UUID("00000000-0000-0000-0000-000000000051")
        await self._add_employee(employee_id, TENANT_ID, _vector(1.0), "one employee")
        self.session.add(
            Resume(
                id=uuid.uuid4(),
                employee_id=employee_id,
                embedding=_vector(0.8, 0.6),
            )
        )
        await self.session.flush()

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([employee_id], [result.employee_id for result in results])

    async def test_rejects_empty_embedding_and_nonpositive_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "candidate_embedding"):
            await find_similar_profiles(
                self.session,
                tenant_id=TENANT_ID,
                candidate_embedding=[],
            )

        with self.assertRaisesRegex(ValueError, "zero vector"):
            await find_similar_profiles(
                self.session,
                tenant_id=TENANT_ID,
                candidate_embedding=[0.0] * EMBEDDING_DIMENSION,
            )

        with self.assertRaisesRegex(ValueError, "limit"):
            await find_similar_profiles(
                self.session,
                tenant_id=TENANT_ID,
                candidate_embedding=_vector(1.0),
                limit=0,
            )

    async def test_uses_latest_feedback_with_id_tiebreaker(self) -> None:
        employee_id = uuid.UUID("00000000-0000-0000-0000-000000000071")
        older_id = uuid.UUID("00000000-0000-0000-0000-000000000072")
        tie_lower_id = uuid.UUID("00000000-0000-0000-0000-000000000073")
        tie_higher_id = uuid.UUID("00000000-0000-0000-0000-000000000074")
        older_submitted_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
        tie_submitted_at = datetime(2025, 1, 2, tzinfo=timezone.utc)

        await self._add_employee(
            employee_id,
            TENANT_ID,
            _vector(1.0),
            None,
            status="exited",
        )
        self.session.add_all(
            [
                ExitFeedback(
                    id=older_id,
                    employee_id=employee_id,
                    exit_reason="older",
                    source_dataset="test",
                    source_record_id="older",
                    submitted_at=older_submitted_at,
                ),
                ExitFeedback(
                    id=tie_lower_id,
                    employee_id=employee_id,
                    exit_reason="tie lower id",
                    source_dataset="test",
                    source_record_id="tie lower id",
                    submitted_at=tie_submitted_at,
                ),
                ExitFeedback(
                    id=tie_higher_id,
                    employee_id=employee_id,
                    exit_reason="tie higher id",
                    source_dataset="test",
                    source_record_id="tie higher id",
                    submitted_at=tie_submitted_at,
                ),
            ]
        )
        await self.session.flush()

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual(1, len(results))
        self.assertEqual("tie higher id", results[0].exit_reason)

    async def test_uses_latest_valid_feedback_when_newer_feedback_is_invalid(
        self,
    ) -> None:
        employee_id = uuid.UUID("00000000-0000-0000-0000-000000000074")
        await self._add_employee(
            employee_id,
            TENANT_ID,
            _vector(1.0),
            "valid older feedback",
            submitted_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        )
        self.session.add_all(
            [
                ExitFeedback(
                    id=uuid.UUID("00000000-0000-0000-0000-000000000075"),
                    employee_id=employee_id,
                    exit_reason="   ",
                    source_dataset="test",
                    source_record_id="blank",
                    submitted_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                ExitFeedback(
                    id=uuid.UUID("00000000-0000-0000-0000-000000000076"),
                    employee_id=employee_id,
                    exit_reason=None,
                    source_dataset="test",
                    source_record_id="null",
                    submitted_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        await self.session.flush()

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual(1, len(results))
        self.assertEqual("valid older feedback", results[0].exit_reason)

    async def test_excludes_stored_zero_vectors(self) -> None:
        zero_vector_employee = uuid.UUID("00000000-0000-0000-0000-000000000061")
        valid_employee = uuid.UUID("00000000-0000-0000-0000-000000000062")

        await self._add_employee(
            zero_vector_employee,
            TENANT_ID,
            [0.0] * EMBEDDING_DIMENSION,
            "invalid embedding",
        )
        await self._add_employee(
            valid_employee,
            TENANT_ID,
            _vector(1.0),
            "valid embedding",
        )

        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual(
            [valid_employee],
            [result.employee_id for result in results],
        )

    # --- index-assisted search -------------------------------------------------
    #
    # A tenant of a few test rows is read exactly, through ix_employees_tenant_id.
    # The tests below make the planner order by the HNSW index instead, as it
    # does for a tenant that owns a large share of the table, and check that the
    # approximate, tenant-agnostic index never changes what the search returns.

    async def _add_profiles(
        self,
        tenant_id: uuid.UUID,
        similarities: Sequence[float],
        *,
        group: str,
        feedback_reason: str | None = "reason",
        tenure_months: int | None = 12,
    ) -> list[uuid.UUID]:
        """Add one employee with one resume per similarity to ``_vector(1.0)``."""
        employee_ids = [uuid.uuid5(tenant_id, f"{group}-{position}") for position in range(len(similarities))]
        for employee_id, similarity in zip(employee_ids, similarities, strict=True):
            self.session.add(
                Employee(
                    id=employee_id,
                    tenant_id=tenant_id,
                    status="exited" if (feedback_reason or "").strip() else "active",
                    source_dataset="test",
                    source_record_id=str(employee_id),
                    tenure_months=tenure_months,
                )
            )
            self.session.add(
                Resume(
                    id=uuid.uuid5(employee_id, "resume"),
                    employee_id=employee_id,
                    embedding=_vector_with_similarity(similarity),
                )
            )
            if feedback_reason is not None:
                self.session.add(
                    ExitFeedback(
                        id=uuid.uuid5(employee_id, "feedback"),
                        employee_id=employee_id,
                        exit_reason=feedback_reason,
                        source_dataset="test",
                        source_record_id=str(employee_id),
                    )
                )
        await self.session.flush()
        return employee_ids

    async def _order_by_index(self) -> None:
        """Make an explicit sort prohibitively expensive for the rest of the transaction."""
        await self.session.execute(text("SET LOCAL enable_sort = off"))

    def _search_parameters(self, limit: int) -> dict[str, Any]:
        return {
            "tenant_id": TENANT_ID,
            "query_embedding": _vector(1.0),
            "result_limit": limit,
            "candidate_employee_id": CANDIDATE_ID,
            "profile_text_version": None,
            "embedding_model": None,
            "pool": candidate_pool_size(limit),
        }

    async def _assert_search_reads_hnsw_index(self, limit: int) -> None:
        await apply_scan_settings(self.session, candidate_pool_size(limit))
        statement = _Explain(search_statement(approximate=True, exclude_candidate=True))
        result = await self.session.execute(statement, self._search_parameters(limit))
        plan = "\n".join(row[0] for row in result)
        self.assertIn(f"Index Scan using {HNSW_INDEX_NAME}", plan)

    async def _index_assisted_employee_ids(self, limit: int) -> list[uuid.UUID]:
        """What the index-assisted statement returns on its own, without the exact fallback."""
        await apply_scan_settings(self.session, candidate_pool_size(limit))
        result = await self.session.execute(
            search_statement(approximate=True, exclude_candidate=True),
            self._search_parameters(limit),
        )
        return [row.employee_id for row in result]

    async def _search(self, limit: int) -> list[uuid.UUID]:
        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=limit,
            candidate_employee_id=CANDIDATE_ID,
        )
        return [result.employee_id for result in results]

    @contextmanager
    def _search_statements(self) -> Iterator[list[str]]:
        """Collect the search statements sent to the database: one, or two with the exact fallback."""
        statements: list[str] = []

        def record(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
            if _SEARCH_STATEMENT_MARKER in statement:
                statements.append(statement)

        event.listen(self.engine.sync_engine, "before_cursor_execute", record)
        try:
            yield statements
        finally:
            event.remove(self.engine.sync_engine, "before_cursor_execute", record)

    async def _has_iterative_scans(self) -> bool:
        version = await self.session.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
        major, minor = (int(part) for part in version.split(".")[:2])
        return (major, minor) >= (0, 8)

    async def test_index_search_passes_over_closer_profiles_of_other_tenants(self) -> None:
        await self._add_profiles(OTHER_TENANT_ID, _descending(0.999, CROWD, step=0.0005), group="foreign")
        local = await self._add_profiles(TENANT_ID, _descending(0.9, 45), group="local")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        with self._search_statements() as statements:
            found = await self._search(limit=10)

        self.assertEqual(local[:10], found)
        if await self._has_iterative_scans():
            self.assertEqual(1, len(statements), "the index scan alone must fill the result")

    async def test_index_search_passes_over_closer_ineligible_profiles(self) -> None:
        crowd = CROWD // 3
        await self._add_profiles(
            TENANT_ID, _descending(0.999, crowd, step=0.0005), group="no-feedback", feedback_reason=None
        )
        await self._add_profiles(
            TENANT_ID, _descending(0.974, crowd, step=0.0005), group="blank-feedback", feedback_reason="  "
        )
        await self._add_profiles(
            TENANT_ID, _descending(0.949, crowd, step=0.0005), group="no-tenure", tenure_months=None
        )
        eligible = await self._add_profiles(TENANT_ID, _descending(0.9, 45), group="eligible")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        with self._search_statements() as statements:
            found = await self._search(limit=10)

        self.assertEqual(eligible[:10], found)
        if await self._has_iterative_scans():
            self.assertEqual(1, len(statements), "the index scan alone must fill the result")

    async def test_exact_search_takes_over_when_the_index_scan_stops_early(self) -> None:
        # Without iterative scans (pgvector before 0.8.0) the index yields its
        # hnsw.ef_search nearest rows and stops: here all of them are foreign.
        await self._add_profiles(OTHER_TENANT_ID, _descending(0.999, CROWD, step=0.0005), group="foreign")
        local = await self._add_profiles(TENANT_ID, _descending(0.9, 45), group="local")
        await self._order_by_index()

        with patch.object(similarity_search, "HNSW_ITERATIVE_SCAN", "off"):
            await self._assert_search_reads_hnsw_index(limit=10)
            self.assertEqual([], await self._index_assisted_employee_ids(limit=10))
            with self._search_statements() as statements:
                found = await self._search(limit=10)

        self.assertEqual(local[:10], found)
        self.assertEqual(2, len(statements))

    async def test_many_resumes_of_one_employee_do_not_shorten_the_result(self) -> None:
        prolific = uuid.UUID("00000000-0000-0000-0000-000000000081")
        await self._add_employee(prolific, TENANT_ID, _vector_with_similarity(0.99), "many resumes")
        # More resumes of one employee than the candidate pool holds, all closer than anyone else's.
        self.session.add_all(
            [
                Resume(id=uuid.uuid4(), employee_id=prolific, embedding=_vector_with_similarity(similarity))
                for similarity in _descending(0.989, candidate_pool_size(10) + 20, step=0.0005)
            ]
        )
        others = await self._add_profiles(TENANT_ID, _descending(0.9, 9), group="others")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        # The whole pool goes to one employee. Without iterative scans the index
        # may yield nothing live at all: entries of rolled-back rows are nearest.
        index_assisted = await self._index_assisted_employee_ids(limit=10)
        if await self._has_iterative_scans():
            self.assertEqual([prolific], index_assisted)
        else:
            self.assertIn(index_assisted, ([prolific], []))
        results = await find_similar_profiles(
            self.session,
            tenant_id=TENANT_ID,
            candidate_embedding=_vector(1.0),
            limit=10,
            candidate_employee_id=CANDIDATE_ID,
        )

        self.assertEqual([prolific, *others], [result.employee_id for result in results])
        self.assertAlmostEqual(0.99, results[0].similarity, places=5)

    async def test_tie_wider_than_the_candidate_pool_is_broken_by_employee_id(self) -> None:
        tied = await self._add_profiles(TENANT_ID, [0.8] * (candidate_pool_size(10) + 20), group="tied")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        with self._search_statements() as statements:
            found = await self._search(limit=10)

        self.assertEqual(sorted(tied)[:10], found)
        self.assertEqual(2, len(statements), "a tie at the edge of the pool needs the exact search")

    async def test_small_tenant_gets_all_of_its_profiles_from_the_index_path(self) -> None:
        await self._add_profiles(OTHER_TENANT_ID, _descending(0.999, CROWD, step=0.0005), group="foreign")
        local = await self._add_profiles(TENANT_ID, _descending(0.9, 3), group="local")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        self.assertEqual(local, await self._search(limit=10))

    async def test_index_path_returns_nothing_for_a_tenant_without_profiles(self) -> None:
        await self._add_profiles(OTHER_TENANT_ID, _descending(0.999, CROWD, step=0.0005), group="foreign")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=10)

        self.assertEqual([], await self._index_assisted_employee_ids(limit=10))
        self.assertEqual([], await self._search(limit=10))

    async def test_repeated_index_searches_return_identical_rows(self) -> None:
        await self._add_profiles(OTHER_TENANT_ID, _descending(0.999, CROWD, step=0.0005), group="foreign")
        # Pairs of equally similar profiles: the order inside a pair is by employee id.
        similarities = [similarity for similarity in _descending(0.9, 30) for _ in range(2)]
        local = await self._add_profiles(TENANT_ID, similarities, group="local")
        await self._order_by_index()
        await self._assert_search_reads_hnsw_index(limit=7)
        expected = [
            employee_id
            for first, second in zip(local[0::2], local[1::2], strict=True)
            for employee_id in sorted((first, second))
        ][:7]

        calls = [
            await find_similar_profiles(
                self.session,
                tenant_id=TENANT_ID,
                candidate_embedding=_vector(1.0),
                limit=7,
                candidate_employee_id=CANDIDATE_ID,
            )
            for _ in range(3)
        ]

        self.assertEqual(expected, [result.employee_id for result in calls[0]])
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0], calls[2])

    async def test_scan_settings_end_with_the_transaction(self) -> None:
        names = ["hnsw.ef_search", "hnsw.iterative_scan", "plan_cache_mode"]
        read_settings = text("SELECT name, setting, reset_val FROM pg_settings WHERE name = ANY(:names)")
        backend_pid = text("SELECT pg_backend_pid()")
        # One pooled connection, so the next transaction is served by the same backend.
        engine = create_async_engine(self.engine.url, pool_size=1, max_overflow=0)
        try:
            async with AsyncSession(engine) as session:
                for end_transaction in (session.commit, session.rollback):
                    # In the first pass the search is the first statement of a new
                    # connection, before the backend has loaded pgvector.
                    await find_similar_profiles(session, tenant_id=TENANT_ID, candidate_embedding=_vector(1.0))
                    inside = {row.name: row.setting for row in await session.execute(read_settings, {"names": names})}
                    backend_inside = await session.scalar(backend_pid)
                    await end_transaction()

                    after = (await session.execute(read_settings, {"names": names})).all()
                    backend_after = await session.scalar(backend_pid)
                    await session.rollback()

                    self.assertEqual(str(HNSW_EF_SEARCH), inside["hnsw.ef_search"])
                    self.assertEqual("force_custom_plan", inside["plan_cache_mode"])
                    if "hnsw.iterative_scan" in inside:
                        self.assertEqual("relaxed_order", inside["hnsw.iterative_scan"])
                    self.assertEqual(backend_inside, backend_after)
                    self.assertEqual(len(inside), len(after))
                    for row in after:
                        self.assertEqual(row.reset_val, row.setting, row.name)
        finally:
            await engine.dispose()


def _result_rows(similarities: Sequence[float], *, pool_floor: float) -> list[Any]:
    return [SimpleNamespace(similarity=similarity, pool_floor=pool_floor) for similarity in similarities]


class ExactSearchDecisionTests(TestCase):
    def test_result_shorter_than_limit_needs_exact_search(self) -> None:
        self.assertTrue(_needs_exact_search([], limit=1))
        self.assertTrue(_needs_exact_search(_result_rows([0.9, 0.8], pool_floor=0.1), limit=3))

    def test_full_result_above_the_pool_floor_is_accepted(self) -> None:
        self.assertFalse(_needs_exact_search(_result_rows([0.9, 0.8, 0.7], pool_floor=0.6), limit=3))

    def test_last_row_tied_with_the_pool_floor_needs_exact_search(self) -> None:
        self.assertTrue(_needs_exact_search(_result_rows([0.9, 0.7, 0.7], pool_floor=0.7), limit=3))

    def test_candidate_pool_is_twice_the_limit_with_a_minimum(self) -> None:
        self.assertEqual(20, candidate_pool_size(1))
        self.assertEqual(20, candidate_pool_size(10))
        self.assertEqual(50, candidate_pool_size(25))
