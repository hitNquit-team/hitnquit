"""Benchmark ``find_similar_profiles()``, the search the API runs, on the seeded dataset.

One command measures everything the acceptance criterion asks for and prints a
Markdown block that can be pasted into docs/benchmarks/pgvector_10k_benchmark.md:

    python -m benchmarks.run_pgvector_benchmark --database-url postgresql+asyncpg://... --seed

* latency of the service call from Python (SQLAlchemy + asyncpg): p50 / p95 / p99;
* recall@K of the service result against the exact search;
* database time of the very statement the service runs, from
  ``EXPLAIN (ANALYZE, BUFFERS)``, so that it can be told apart from client time.

The output is plain ASCII, so it survives any console code page.

Exit code: 0 when both thresholds are met, 1 when one is missed, 2 when the
tenant is too small for the acceptance criterion or the run failed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from time import perf_counter
from typing import Any, Sequence

from sqlalchemy import event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ClauseElement, Executable

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, Resume, Tenant
from app.services import similarity_search
from app.services.similarity_search import (
    apply_scan_settings,
    candidate_pool_size,
    eligibility_conditions,
    find_similar_profiles,
    search_statement,
)
from benchmarks.seed_benchmark_data import MINIMUM_ELIGIBLE_PROFILES, TARGET_TENANT_NAME, seed_dataset

LATENCY_LIMIT_MS = 50.0
RECALL_LIMIT = 0.95
HNSW_INDEX_NAME = "ix_resumes_embedding_hnsw_cosine"

DEFAULT_LIMIT = 10
DEFAULT_WARMUP = 50
DEFAULT_QUERIES = 500
DEFAULT_QUERY_VECTORS = 200
DEFAULT_EXPLAIN_SAMPLES = 50
MINIMUM_QUERIES = 200
MINIMUM_QUERY_VECTORS = 100
ROUND_TRIP_SAMPLES = 200

# What the search runs with: read inside a transaction, after the service has
# applied its own settings, so the report shows effective values.
_SEARCH_SETTINGS = (
    "hnsw.ef_search",
    "hnsw.iterative_scan",
    "hnsw.max_scan_tuples",
    "hnsw.scan_mem_multiplier",
    "plan_cache_mode",
    "work_mem",
)
_SERVER_SETTINGS = (
    "shared_buffers",
    "effective_cache_size",
    "max_parallel_workers_per_gather",
    "jit",
    "random_page_cost",
)
_VECTOR_LITERAL = re.compile(r"'\[[^']*\]'")


@dataclass(frozen=True, slots=True)
class Query:
    """A stored profile used as the candidate: its vector, how the vector was made, its employee id."""

    employee_id: uuid.UUID
    embedding: list[float]
    profile_text_version: str | None
    embedding_model: str | None


class explain(Executable, ClauseElement):
    """``EXPLAIN (<options>) <statement>`` that keeps the statement's own bind parameters."""

    inherit_cache = False

    def __init__(self, statement: ClauseElement, options: str) -> None:
        self.statement = statement
        self.options = options


@compiles(explain, "postgresql")
def _compile_explain(element: explain, compiler: Any, **kw: Any) -> str:
    return f"EXPLAIN ({element.options}) {compiler.process(element.statement, **kw)}"


class StatementCounter:
    """Counts statements sent to the database, to see which calls needed the exact fallback."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.count = 0
        event.listen(engine.sync_engine, "before_cursor_execute", self._on_execute)

    def _on_execute(self, *_: Any) -> None:
        self.count += 1


def percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarize(values: Sequence[float]) -> dict[str, float]:
    return {
        "p50": round(percentile(values, 0.50), 3),
        "p95": round(percentile(values, 0.95), 3),
        "p99": round(percentile(values, 0.99), 3),
        "mean": round(statistics.fmean(values), 3),
        "max": round(max(values), 3),
    }


def async_database_url(database_url: str) -> str:
    return make_url(database_url).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)


def search_parameters(tenant_id: uuid.UUID, query: Query, limit: int) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id,
        "query_embedding": query.embedding,
        "result_limit": limit,
        "candidate_employee_id": query.employee_id,
        **vector_origin(query),
    }


def vector_origin(query: Query) -> dict[str, str | None]:
    """The template and the model of the query vector; the search only meets history made the same way."""
    return {"profile_text_version": query.profile_text_version, "embedding_model": query.embedding_model}


def statement_variant(query: Query) -> dict[str, bool]:
    """The flags of ``search_statement`` that ``find_similar_profiles()`` derives for this query."""
    return {
        "exclude_candidate": True,
        "known_template": query.profile_text_version is not None,
        "known_model": query.embedding_model is not None,
    }


def cpu_model() -> str:
    system = platform.system()
    try:
        if system == "Windows":
            import winreg

            key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        if system == "Linux":
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
        if system == "Darwin":
            command = ["sysctl", "-n", "machdep.cpu.brand_string"]
            return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return platform.processor() or platform.machine()


def client_environment() -> dict[str, Any]:
    return {
        "cpu": cpu_model(),
        "logical_cpus": os.cpu_count(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "sqlalchemy": metadata.version("sqlalchemy"),
        "asyncpg": metadata.version("asyncpg"),
        "pgvector_python": metadata.version("pgvector"),
    }


async def server_environment(session: AsyncSession) -> dict[str, Any]:
    version = await session.scalar(text("SELECT version()"))
    pgvector = await session.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    settings = {
        name: await session.scalar(text("SELECT current_setting(:name, true)"), {"name": name})
        for name in _SERVER_SETTINGS
    }
    await session.rollback()
    return {"postgresql": version, "pgvector": pgvector, "settings": settings}


async def dataset_summary(session: AsyncSession, tenant_id: uuid.UUID, query: Query) -> dict[str, Any]:
    in_tenant = Employee.tenant_id == tenant_id
    resumes_of_employees = select(func.count()).select_from(Resume).join(Employee, Employee.id == Resume.employee_id)
    summary = {
        "tenant_employees": await session.scalar(select(func.count()).select_from(Employee).where(in_tenant)),
        "tenant_resumes": await session.scalar(resumes_of_employees.where(in_tenant)),
        "tenant_eligible_profiles": await session.scalar(
            select(func.count(func.distinct(Employee.id)))
            .select_from(Resume)
            .join(Employee, Employee.id == Resume.employee_id)
            .where(
                in_tenant,
                *eligibility_conditions(
                    known_template=query.profile_text_version is not None,
                    known_model=query.embedding_model is not None,
                ),
            ),
            vector_origin(query),
        ),
        "other_tenant_resumes": await session.scalar(resumes_of_employees.where(Employee.tenant_id != tenant_id)),
        "indexed_resumes": await session.scalar(
            select(func.count()).select_from(Resume).where(Resume.embedding.is_not(None))
        ),
        "index_definition": await session.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"), {"name": HNSW_INDEX_NAME}
        ),
        "index_size": await session.scalar(
            text("SELECT pg_size_pretty(pg_relation_size(to_regclass(:name)))"), {"name": HNSW_INDEX_NAME}
        ),
    }
    await session.rollback()
    return summary


async def load_queries(session: AsyncSession, tenant_id: uuid.UUID, count: int) -> list[Query]:
    """Pick ``count`` stored profiles of the tenant, evenly spaced in source order."""
    employee_ids = (
        await session.scalars(
            select(Employee.id)
            .join(Resume, Resume.employee_id == Employee.id)
            .where(Employee.tenant_id == tenant_id, Resume.embedding.is_not(None))
            .group_by(Employee.id, Employee.source_record_id)
            .order_by(Employee.source_record_id, Employee.id)
        )
    ).all()
    if len(employee_ids) < count:
        raise RuntimeError(f"the tenant has {len(employee_ids)} profiles with an embedding; {count} are needed")
    chosen = [employee_ids[position * len(employee_ids) // count] for position in range(count)]

    rows = await session.execute(
        select(Resume.employee_id, Resume.embedding, Resume.profile_text_version, Resume.embedding_model)
        .where(Resume.employee_id.in_(chosen), Resume.embedding.is_not(None))
        .order_by(Resume.employee_id, Resume.id)
    )
    first_resume: dict[uuid.UUID, Query] = {}
    for employee_id, embedding, profile_text_version, embedding_model in rows:
        first_resume.setdefault(
            employee_id,
            Query(
                employee_id=employee_id,
                embedding=list(embedding),
                profile_text_version=profile_text_version,
                embedding_model=embedding_model,
            ),
        )
    await session.rollback()
    return [first_resume[employee_id] for employee_id in chosen]


async def effective_search_settings(session: AsyncSession, pool: int) -> dict[str, Any]:
    await apply_scan_settings(session, pool)
    settings = {
        name: await session.scalar(text("SELECT current_setting(:name, true)"), {"name": name})
        for name in _SEARCH_SETTINGS
    }
    await session.rollback()
    return settings


async def measure_round_trip(session: AsyncSession) -> list[float]:
    """Time ``SELECT 1``: what one statement costs on the client and the wire."""
    statement = text("SELECT 1")
    samples: list[float] = []
    for position in range(ROUND_TRIP_SAMPLES + 20):
        started = perf_counter()
        await session.execute(statement)
        if position >= 20:
            samples.append((perf_counter() - started) * 1000)
    await session.rollback()
    return samples


async def measure_service(
    session: AsyncSession,
    counter: StatementCounter,
    tenant_id: uuid.UUID,
    queries: Sequence[Query],
    *,
    limit: int,
    warmup: int,
    measured: int,
) -> tuple[list[float], int]:
    """Time ``find_similar_profiles()``; every call runs in its own transaction.

    The transaction is opened before the clock starts, as in the API, where the
    candidate's resume is loaded first; the rollback is outside the clock too.
    """
    open_transaction = text("SELECT 1")
    latencies: list[float] = []
    fallbacks = 0
    for position in range(warmup + measured):
        query = queries[position % len(queries)]
        await session.execute(open_transaction)
        counter.count = 0
        started = perf_counter()
        await find_similar_profiles(
            session,
            tenant_id=tenant_id,
            candidate_embedding=query.embedding,
            limit=limit,
            candidate_employee_id=query.employee_id,
            **vector_origin(query),
        )
        elapsed = (perf_counter() - started) * 1000
        await session.rollback()
        if position >= warmup:
            latencies.append(elapsed)
            # settings + index-assisted search; a third statement is the exact scan
            fallbacks += counter.count > 2
    return latencies, fallbacks


async def measure_recall(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    queries: Sequence[Query],
    *,
    limit: int,
) -> dict[str, Any]:
    """Compare the service result with the exact statement for every query vector."""
    # Every query vector comes from the same dataset, hence from one template and model.
    exact_statement = search_statement(approximate=False, **statement_variant(queries[0]))
    recalls: list[float] = []
    identical = 0
    exact_latencies: list[float] = []
    for query in queries:
        found = await find_similar_profiles(
            session,
            tenant_id=tenant_id,
            candidate_embedding=query.embedding,
            limit=limit,
            candidate_employee_id=query.employee_id,
            **vector_origin(query),
        )
        await session.rollback()

        await apply_scan_settings(session, candidate_pool_size(limit))
        started = perf_counter()
        result = await session.execute(exact_statement, search_parameters(tenant_id, query, limit))
        exact_ids = [row.employee_id for row in result.all()]
        exact_latencies.append((perf_counter() - started) * 1000)
        await session.rollback()

        found_ids = [profile.employee_id for profile in found]
        if not exact_ids:
            raise RuntimeError("the exact search returned no neighbours; recall is undefined")
        recalls.append(len(set(exact_ids) & set(found_ids)) / len(exact_ids))
        identical += found_ids == exact_ids
    return {
        "query_vectors": len(queries),
        "mean": round(statistics.fmean(recalls), 4),
        "min": round(min(recalls), 4),
        "identical_results": identical,
        "exact_statement_latency_ms": summarize(exact_latencies),
    }


def _plan_nodes(node: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = [node]
    for child in node.get("Plans", []):
        nodes.extend(_plan_nodes(child))
    return nodes


async def measure_database_time(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    queries: Sequence[Query],
    *,
    limit: int,
) -> dict[str, Any]:
    """EXPLAIN (ANALYZE, BUFFERS) the statement the service runs, with its settings."""
    pool = candidate_pool_size(limit)
    statement = explain(
        search_statement(approximate=True, **statement_variant(queries[0])), "ANALYZE, BUFFERS, FORMAT JSON"
    )
    planning: list[float] = []
    execution: list[float] = []
    total: list[float] = []
    buffers_hit: list[int] = []
    buffers_read: list[int] = []
    hnsw_plans = 0
    for query in queries:
        await apply_scan_settings(session, pool)
        raw = await session.scalar(statement, {**search_parameters(tenant_id, query, limit), "pool": pool})
        await session.rollback()
        plan = (json.loads(raw) if isinstance(raw, str) else raw)[0]
        planning.append(plan["Planning Time"])
        execution.append(plan["Execution Time"])
        total.append(plan["Planning Time"] + plan["Execution Time"])
        buffers_hit.append(plan["Plan"].get("Shared Hit Blocks", 0))
        buffers_read.append(plan["Plan"].get("Shared Read Blocks", 0))
        hnsw_plans += any(node.get("Index Name") == HNSW_INDEX_NAME for node in _plan_nodes(plan["Plan"]))
    return {
        "samples": len(queries),
        "planning_ms": summarize(planning),
        "execution_ms": summarize(execution),
        "total_ms": summarize(total),
        "shared_buffers_hit_mean": round(statistics.fmean(buffers_hit), 1),
        "shared_buffers_read_mean": round(statistics.fmean(buffers_read), 1),
        "plans_using_hnsw_index": hnsw_plans,
    }


async def sample_plan(session: AsyncSession, tenant_id: uuid.UUID, query: Query, *, limit: int) -> str:
    pool = candidate_pool_size(limit)
    await apply_scan_settings(session, pool)
    statement = explain(search_statement(approximate=True, **statement_variant(query)), "ANALYZE, BUFFERS")
    result = await session.execute(statement, {**search_parameters(tenant_id, query, limit), "pool": pool})
    lines = [_VECTOR_LITERAL.sub("'[...]'", row[0]) for row in result]
    await session.rollback()
    return "\n".join(lines)


async def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    limit = args.limit
    pool = candidate_pool_size(limit)
    engine = create_async_engine(async_database_url(args.database_url))
    counter = StatementCounter(engine)
    try:
        async with AsyncSession(engine) as session:
            tenant_id = await session.scalar(
                select(Tenant.id).where(Tenant.name == args.tenant_name).order_by(Tenant.id).limit(1)
            )
            if tenant_id is None:
                raise RuntimeError(f"tenant {args.tenant_name!r} not found; run with --seed to create the dataset")
            server = await server_environment(session)
            queries = await load_queries(session, tenant_id, args.query_vectors)
            dataset = await dataset_summary(session, tenant_id, queries[0])

            print("measuring the service call ...", file=sys.stderr)
            latencies, fallbacks = await measure_service(
                session, counter, tenant_id, queries, limit=limit, warmup=args.warmup, measured=args.queries
            )
            round_trip = await measure_round_trip(session)
            print("measuring recall against the exact search ...", file=sys.stderr)
            recall = await measure_recall(session, tenant_id, queries, limit=limit)
            print("measuring database time with EXPLAIN (ANALYZE, BUFFERS) ...", file=sys.stderr)
            database = await measure_database_time(session, tenant_id, queries[: args.explain_samples], limit=limit)
            plan = await sample_plan(session, tenant_id, queries[0], limit=limit)
            search_settings = await effective_search_settings(session, pool)
    finally:
        await engine.dispose()

    latency = summarize(latencies)
    acceptance_applies = dataset["tenant_eligible_profiles"] >= MINIMUM_ELIGIBLE_PROFILES
    latency_pass = latency["p95"] < LATENCY_LIMIT_MS
    recall_pass = recall["mean"] >= RECALL_LIMIT
    if not acceptance_applies:
        status = "NOT APPLICABLE"
    else:
        status = "PASS" if latency_pass and recall_pass else "FAIL"

    return {
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "status": status,
        "latency_pass": latency_pass,
        "recall_pass": recall_pass,
        "tenant_name": args.tenant_name,
        "limit": limit,
        "candidate_pool": pool,
        "ef_search_override": args.ef_search,
        "warmup_queries": args.warmup,
        "measured_queries": args.queries,
        "exact_fallbacks": fallbacks,
        "latency_ms": latency,
        "round_trip_ms": summarize(round_trip),
        "recall": recall,
        "database": database,
        "dataset": dataset,
        "search_settings": search_settings,
        "server": server,
        "client": client_environment(),
        "sample_plan": plan,
    }


def _row(*cells: Any) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _ms(value: float) -> str:
    return f"{value:.2f}"


def render_markdown(report: dict[str, Any]) -> str:
    latency = report["latency_ms"]
    recall = report["recall"]
    database = report["database"]
    dataset = report["dataset"]
    settings = report["search_settings"]
    server = report["server"]
    client = report["client"]
    round_trip = report["round_trip_ms"]
    exact = recall["exact_statement_latency_ms"]
    limit = report["limit"]

    if report["status"] == "NOT APPLICABLE":
        verdict = (
            f"**NOT APPLICABLE**: the tenant has {dataset['tenant_eligible_profiles']:,} eligible profiles, "
            f"the acceptance criterion needs {MINIMUM_ELIGIBLE_PROFILES:,}; the numbers are informative."
        )
    else:
        verdict = (
            f"**{report['status']}**: p95 {_ms(latency['p95'])} ms "
            f"({'<' if report['latency_pass'] else '>='} {LATENCY_LIMIT_MS:g} ms), "
            f"recall@{limit} {recall['mean']:.4f} "
            f"({'>=' if report['recall_pass'] else '<'} {RECALL_LIMIT:g})."
        )
    ef_search = settings["hnsw.ef_search"]
    if report["ef_search_override"] is not None:
        ef_search = f"{ef_search} (overridden with --ef-search; not the service default)"

    lines = [
        f"### `find_similar_profiles()` on `{report['tenant_name']}`, {report['measured_at']}",
        "",
        verdict,
        "",
        _row("Latency of the service call (Python, SQLAlchemy + asyncpg)", "ms"),
        _row("---", "---:"),
        _row("p50", _ms(latency["p50"])),
        _row("p95", _ms(latency["p95"])),
        _row("p99", _ms(latency["p99"])),
        _row("mean", _ms(latency["mean"])),
        _row("max", _ms(latency["max"])),
        "",
        f"{report['measured_queries']} timed calls after {report['warmup_queries']} warm-up calls, "
        f"cycling over {recall['query_vectors']} query vectors; "
        f"{report['exact_fallbacks']} of them needed the exact fallback.",
        "",
        _row(f"Recall@{limit} against the exact search", "value"),
        _row("---", "---:"),
        _row("query vectors", recall["query_vectors"]),
        _row(f"mean recall@{limit}", f"{recall['mean']:.4f}"),
        _row(f"minimum recall@{limit}", f"{recall['min']:.4f}"),
        _row(
            "identical result (same employees, same order)",
            f"{recall['identical_results']} of {recall['query_vectors']}",
        ),
        "",
        _row("Where the time goes", "p50, ms", "p95, ms"),
        _row("---", "---:", "---:"),
        _row("service call, client side", _ms(latency["p50"]), _ms(latency["p95"])),
        _row("database: planning", _ms(database["planning_ms"]["p50"]), _ms(database["planning_ms"]["p95"])),
        _row("database: execution", _ms(database["execution_ms"]["p50"]), _ms(database["execution_ms"]["p95"])),
        _row("database: planning + execution", _ms(database["total_ms"]["p50"]), _ms(database["total_ms"]["p95"])),
        _row("one round trip (`SELECT 1`), client side", _ms(round_trip["p50"]), _ms(round_trip["p95"])),
        _row("exact statement (fallback path), client side", _ms(exact["p50"]), _ms(exact["p95"])),
        "",
        f"Database time is `EXPLAIN (ANALYZE, BUFFERS)` of the statement the service runs, over "
        f"{database['samples']} query vectors: {database['plans_using_hnsw_index']} of {database['samples']} plans "
        f"use `{HNSW_INDEX_NAME}`; {database['shared_buffers_hit_mean']:g} shared buffers hit and "
        f"{database['shared_buffers_read_mean']:g} read per query on average. A service call is two round trips "
        f"(settings, search): client time is the service call minus the database time, "
        f"{_ms(latency['p50'] - database['total_ms']['p50'])} ms at p50.",
        "",
        _row("Dataset and search configuration", "value"),
        _row("---", "---"),
        _row("employees / resumes in the tenant", f"{dataset['tenant_employees']:,} / {dataset['tenant_resumes']:,}"),
        _row("eligible profiles in the tenant", f"{dataset['tenant_eligible_profiles']:,}"),
        _row("resumes of other tenants in the same index", f"{dataset['other_tenant_resumes']:,}"),
        _row("vectors in the index, all tenants", f"{dataset['indexed_resumes']:,}"),
        _row("index", f"`{dataset['index_definition']}` ({dataset['index_size']})"),
        _row("limit (K) / candidate pool", f"{limit} / {report['candidate_pool']}"),
        _row("`hnsw.ef_search`", ef_search),
        _row("`hnsw.iterative_scan`", settings["hnsw.iterative_scan"]),
        _row("`hnsw.max_scan_tuples` / `hnsw.scan_mem_multiplier`",
             f"{settings['hnsw.max_scan_tuples']} / {settings['hnsw.scan_mem_multiplier']}"),
        _row("`plan_cache_mode` / `work_mem`", f"{settings['plan_cache_mode']} / {settings['work_mem']}"),
        "",
        _row("Environment", "value"),
        _row("---", "---"),
        _row("benchmark host CPU", f"{client['cpu']} ({client['logical_cpus']} logical CPUs)"),
        _row("benchmark host OS", client["os"]),
        _row("Python / SQLAlchemy / asyncpg / pgvector-python",
             f"{client['python']} / {client['sqlalchemy']} / {client['asyncpg']} / {client['pgvector_python']}"),
        _row("PostgreSQL", server["postgresql"]),
        _row("pgvector extension", server["pgvector"]),
        _row("server settings", ", ".join(f"`{name}` = {value}" for name, value in server["settings"].items())),
        "",
        "Plan of one service statement:",
        "",
        "```text",
        report["sample_plan"],
        "```",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--tenant-name", default=TARGET_TENANT_NAME)
    parser.add_argument(
        "--seed",
        action="store_true",
        help="first create the benchmark dataset if it is missing and VACUUM (ANALYZE) its tables",
    )
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP, help="untimed calls before the measurement")
    parser.add_argument("--queries", type=int, default=DEFAULT_QUERIES, help="timed service calls")
    parser.add_argument("--query-vectors", type=int, default=DEFAULT_QUERY_VECTORS,
                        help="stored profiles used as candidates, for timing and for recall")
    parser.add_argument("--explain-samples", type=int, default=DEFAULT_EXPLAIN_SAMPLES,
                        help="query vectors explained with EXPLAIN (ANALYZE, BUFFERS)")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="K: neighbours requested per call")
    parser.add_argument("--ef-search", type=int, default=None,
                        help="override the service's hnsw.ef_search for an experiment")
    parser.add_argument("--json", action="store_true", help="print the raw report as JSON instead of Markdown")
    args = parser.parse_args()

    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    if args.warmup < 0:
        parser.error("--warmup must be zero or greater")
    if args.queries < MINIMUM_QUERIES:
        parser.error(f"--queries must be at least {MINIMUM_QUERIES}")
    if args.query_vectors < MINIMUM_QUERY_VECTORS:
        parser.error(f"--query-vectors must be at least {MINIMUM_QUERY_VECTORS}")
    if not 1 <= args.explain_samples <= args.query_vectors:
        parser.error("--explain-samples must be between 1 and --query-vectors")
    if args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.ef_search is not None:
        if not 1 <= args.ef_search <= similarity_search.HNSW_MAX_EF_SEARCH:
            parser.error(f"--ef-search must be between 1 and {similarity_search.HNSW_MAX_EF_SEARCH}")
        similarity_search.HNSW_EF_SEARCH = args.ef_search

    if args.seed:
        print("seeding the benchmark dataset (complete tenants are skipped), then vacuuming ...", file=sys.stderr)
        print(json.dumps(seed_dataset(args.database_url), ensure_ascii=True), file=sys.stderr)

    try:
        report = asyncio.run(run_benchmark(args))
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=True, indent=2) if args.json else render_markdown(report))
    return {"PASS": 0, "FAIL": 1}.get(report["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
