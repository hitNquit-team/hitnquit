"""Tenant-scoped nearest-profile search for Model 2.

``find_similar_profiles`` first asks PostgreSQL for the nearest eligible
resumes in the order of the pgvector HNSW index (``ORDER BY embedding <=> :q
LIMIT :pool``) and ranks that small candidate pool. The index is approximate
and shared by all tenants, so its answer is accepted only if it has ``limit``
rows and no tie at its lower edge; otherwise the same statement runs again
without the index ordering, as an exact scan of the tenant.

Both statements are built by ``search_statement`` from one set of conditions.
The tenant filter, the eligibility rules and the result order therefore never
depend on which of them produced the rows, or on the plan PostgreSQL chose.

pgvector versions: iterative index scans (0.8.0+) let the index keep returning
rows until the pool is filled with rows that pass the filters. On 0.5.0-0.7.x
the index returns at most ``hnsw.ef_search`` rows; whenever the filters leave
fewer than ``limit`` of them the exact scan takes over, so the result is
complete and only slower.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Sequence

from sqlalchemy import ColumnElement, Integer, Select, String, bindparam, func, select, text, true
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, ExitFeedback, Resume

# Size of the HNSW candidate list (pgvector default: 40). Large enough for the
# first index pass to fill the candidate pool of a default search; measured
# recall@10 is in docs/benchmarks/pgvector_10k_benchmark.md.
HNSW_EF_SEARCH = 100
# Upper bound pgvector accepts for hnsw.ef_search.
HNSW_MAX_EF_SEARCH = 1000
# With iterative scans the index keeps yielding rows until the candidate pool
# is filled with rows that pass the filters. In relaxed order it also yields a
# row it finds late although a farther one is already out, where strict order
# drops it; the statement sorts the pool itself, so that is recall for free
# (0.96 against 0.90 for a tenant holding an eighth of the benchmark index).
HNSW_ITERATIVE_SCAN = "relaxed_order"
# The index is asked for more resumes than ``limit`` because several of the
# nearest ones can belong to one employee or tie with the last returned one.
# Not for many more: a tenant that owns a small share of the index pays for
# every extra pool row with a proportionally longer index scan.
CANDIDATE_POOL_FACTOR = 2
MINIMUM_CANDIDATE_POOL = 20

# Transaction-scoped (is_local = true), so nothing outlives the caller's
# transaction or reaches the next user of a pooled connection.
# - plan_cache_mode: the statement is prepared once per connection; a generic
#   plan ignores the tenant's size and can walk the whole index for a tenant
#   that has a handful of profiles.
# - hnsw.iterative_scan: exists since pgvector 0.8.0; setting an unknown
#   hnsw.* parameter is an error, hence the version check.
_SCAN_SETTINGS = text(
    """
    SELECT
        set_config('plan_cache_mode', 'force_custom_plan', true),
        set_config('hnsw.ef_search', :ef_search, true),
        CASE
            WHEN (
                SELECT CAST(regexp_match(extversion, '^(\\d+)\\.(\\d+)') AS integer[]) >= ARRAY[0, 8]
                FROM pg_extension
                WHERE extname = 'vector'
            )
            THEN set_config('hnsw.iterative_scan', :iterative_scan, true)
        END
    """
)


@dataclass(frozen=True, slots=True)
class SimilarProfile:
    employee_id: uuid.UUID
    similarity: float
    # None when the employee left without a recorded reason.
    exit_reason: str | None
    tenure_months: int | None


def candidate_pool_size(limit: int) -> int:
    """How many nearest eligible resumes the index is asked for."""
    return max(limit * CANDIDATE_POOL_FACTOR, MINIMUM_CANDIDATE_POOL)


def _has_exit_reason() -> ColumnElement[bool]:
    return func.btrim(ExitFeedback.exit_reason) != ""


def _made_the_same_way(column: Any, parameter: str, *, known: bool) -> ColumnElement[bool]:
    """NULL-safe equality of ``column`` and the candidate's value.

    Written as ``column = :value`` or ``column IS NULL`` and not as ``IS NOT
    DISTINCT FROM``: PostgreSQL has no statistics for the latter, takes almost
    no row to match and then prefers a sequential scan to the HNSW index
    (measured: p95 129 ms against 28 ms on the benchmark dataset).
    """
    if known:
        return column == bindparam(parameter, type_=String)
    return column.is_(None)


def eligibility_conditions(
    *,
    known_template: bool = False,
    known_model: bool = False,
) -> tuple[ColumnElement[bool], ...]:
    """Which stored profiles may serve as historical neighbours.

    This is the only definition of eligibility: the index-assisted and the
    exact statement are both built from it.

    A neighbour has left the organisation with a known tenure, and its vector
    was produced the same way as the candidate's: from the same profile text
    template by the same embedding model. Vectors of different templates or
    models are not comparable, so they never meet in one search. With
    ``known_template`` / ``known_model`` the value is the bind parameter
    ``profile_text_version`` / ``embedding_model``; without, the candidate has
    none on record and only meets history that has none either. An exit reason
    is not required; the employee's status says that they left.
    """
    return (
        Employee.status == "exited",
        Resume.embedding.is_not(None),
        func.vector_norm(Resume.embedding) != 0,
        Employee.tenure_months.is_not(None),
        Employee.tenure_months >= 0,
        _made_the_same_way(Resume.profile_text_version, "profile_text_version", known=known_template),
        _made_the_same_way(Resume.embedding_model, "embedding_model", known=known_model),
    )


@lru_cache(maxsize=None)
def search_statement(
    *,
    approximate: bool,
    exclude_candidate: bool,
    known_template: bool = False,
    known_model: bool = False,
) -> Select[Any]:
    """Build the search statement; ``approximate`` adds the HNSW index ordering.

    Bind parameters: ``tenant_id``, ``query_embedding``, ``result_limit``,
    ``profile_text_version`` (with ``known_template``), ``embedding_model``
    (with ``known_model``), ``candidate_employee_id`` (with
    ``exclude_candidate``) and ``pool`` (with ``approximate``). The
    approximate statement also returns ``pool_floor``, the lowest similarity
    in the candidate pool, which ``find_similar_profiles`` needs to judge the
    result.

    The statement is public so that the benchmark can EXPLAIN exactly what
    the API runs.
    """
    distance = Resume.embedding.cosine_distance(bindparam("query_embedding", type_=Resume.embedding.type))
    eligible_resumes = (
        select(
            Resume.id.label("resume_id"),
            Employee.id.label("employee_id"),
            Employee.tenure_months.label("tenure_months"),
            (1 - distance).label("similarity"),
        )
        .select_from(Resume)
        .join(Employee, Employee.id == Resume.employee_id)
        .where(
            Employee.tenant_id == bindparam("tenant_id"),
            *eligibility_conditions(known_template=known_template, known_model=known_model),
        )
    )
    if exclude_candidate:
        eligible_resumes = eligible_resumes.where(Employee.id != bindparam("candidate_employee_id"))
    if approximate:
        # Only a bare distance operator in ascending order can be served by
        # the HNSW index. The filters above are applied to the rows it yields.
        eligible_resumes = eligible_resumes.order_by(distance).limit(bindparam("pool", type_=Integer))

    # MATERIALIZED fixes the pool before anything else looks at it: the rows
    # of a relaxed-order scan are ranked below, and ``similarity > 0`` stays out
    # of the index scan, where a distance filter would make an iterative scan
    # read on to its limits whenever fewer than ``pool`` rows qualify (pgvector
    # 1.0 upgrade notes).
    nearest = eligible_resumes.cte("nearest").prefix_with("MATERIALIZED")

    profile_rank = (
        func.row_number()
        .over(
            partition_by=nearest.c.employee_id,
            order_by=(nearest.c.similarity.desc(), nearest.c.resume_id.asc()),
        )
        .label("profile_rank")
    )
    ranked = (
        select(nearest.c.employee_id, nearest.c.tenure_months, nearest.c.similarity, profile_rank)
        .where(nearest.c.similarity > 0)
        .subquery("ranked")
    )
    top = (
        select(ranked.c.employee_id, ranked.c.tenure_months, ranked.c.similarity)
        .where(ranked.c.profile_rank == 1)
        .order_by(ranked.c.similarity.desc(), ranked.c.employee_id.asc())
        .limit(bindparam("result_limit", type_=Integer))
        .subquery("top")
    )
    latest_feedback = (
        select(ExitFeedback.exit_reason)
        .where(ExitFeedback.employee_id == top.c.employee_id, _has_exit_reason())
        .order_by(ExitFeedback.submitted_at.desc(), ExitFeedback.id.desc())
        .limit(1)
        .lateral("latest_feedback")
    )

    columns: list[ColumnElement[Any]] = [
        top.c.employee_id,
        top.c.similarity,
        latest_feedback.c.exit_reason,
        top.c.tenure_months,
    ]
    if approximate:
        columns.append(select(func.min(nearest.c.similarity)).scalar_subquery().label("pool_floor"))
    return (
        select(*columns)
        .select_from(top)
        # Outer join: a neighbour without a recorded reason is still returned.
        .outerjoin(latest_feedback, true())
        .order_by(top.c.similarity.desc(), top.c.employee_id.asc())
    )


async def apply_scan_settings(session: AsyncSession, pool: int) -> None:
    """Set the planner and pgvector parameters of the search for this transaction.

    They stay in effect until the caller's transaction (or savepoint) ends and
    are gone afterwards, whether it commits or rolls back.
    """
    ef_search = min(max(HNSW_EF_SEARCH, pool), HNSW_MAX_EF_SEARCH)
    await session.execute(_SCAN_SETTINGS, {"ef_search": str(ef_search), "iterative_scan": HNSW_ITERATIVE_SCAN})


def _needs_exact_search(rows: Sequence[Row[Any]], *, limit: int) -> bool:
    """Whether an index-assisted result may be incomplete or mis-ordered.

    Fewer rows than requested: the index scan may have given up (scan limits,
    no iterative scans) or lost its nearest rows to the filters or to several
    resumes of one employee, so the tenant may still have more.

    The last returned row is as similar as the farthest row of the candidate
    pool: profiles the index did not yield can tie with it, and which of the
    tied ones the index yields first is arbitrary, while the contract is
    ``employee_id`` order. Otherwise the profiles the index has not yielded
    are, as far as an approximate index can tell, less similar than the last
    returned one.
    """
    if len(rows) < limit:
        return True
    boundary = rows[-1]
    return boundary.pool_floor >= boundary.similarity


async def find_similar_profiles(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    candidate_embedding: Sequence[float],
    limit: int = 10,
    candidate_employee_id: uuid.UUID | None = None,
    *,
    profile_text_version: str | None = None,
    embedding_model: str | None = None,
) -> list[SimilarProfile]:
    """Return the deterministic, tenant-scoped nearest historical profiles.

    At most ``limit`` employees of ``tenant_id``, one row per employee (its
    best-matching resume), ordered by ``similarity DESC, employee_id ASC``.
    If the tenant has at least ``limit`` eligible profiles with a positive
    similarity, ``limit`` rows are returned.

    ``profile_text_version`` and ``embedding_model`` describe how the
    candidate's vector was produced; only history produced the same way is
    searched (see ``eligibility_conditions``).
    """
    if len(candidate_embedding) == 0:
        raise ValueError("candidate_embedding must not be empty")
    if not any(value != 0 for value in candidate_embedding):
        raise ValueError("candidate_embedding must not be a zero vector")
    if limit <= 0:
        raise ValueError("limit must be greater than zero")

    variant = {
        "exclude_candidate": candidate_employee_id is not None,
        "known_template": profile_text_version is not None,
        "known_model": embedding_model is not None,
    }
    # A statement reads only the parameters its variant has; the rest is ignored.
    parameters: dict[str, Any] = {
        "tenant_id": tenant_id,
        "query_embedding": list(candidate_embedding),
        "result_limit": limit,
        "candidate_employee_id": candidate_employee_id,
        "profile_text_version": profile_text_version,
        "embedding_model": embedding_model,
    }

    pool = candidate_pool_size(limit)
    await apply_scan_settings(session, pool)
    result = await session.execute(
        search_statement(approximate=True, **variant),
        {**parameters, "pool": pool},
    )
    rows = result.all()
    if _needs_exact_search(rows, limit=limit):
        result = await session.execute(
            search_statement(approximate=False, **variant),
            parameters,
        )
        rows = result.all()

    return [
        SimilarProfile(
            employee_id=row.employee_id,
            similarity=float(row.similarity),
            exit_reason=row.exit_reason,
            tenure_months=row.tenure_months,
        )
        for row in rows
    ]
