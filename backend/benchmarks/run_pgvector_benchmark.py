"""Measure tenant-scoped pgvector cosine-search latency."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import uuid
from pathlib import Path
from time import perf_counter

from sqlalchemy import bindparam, func, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.dialects.postgresql import UUID
from pgvector.sqlalchemy import Vector

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, ExitFeedback, Resume, Tenant
from app.services.similarity_search import find_similar_profiles


EF_SEARCH = 100
WARMUP_QUERIES = 20
MEASURED_QUERIES = 100
LATENCY_LIMIT_MS = 50.0
LIMIT = 10


def optimized_ann_statement(limit: int, candidate_limit: int):
    query_embedding = bindparam("query_embedding", type_=Vector(384))
    tenant_id_param = bindparam("tenant_id", type_=UUID(as_uuid=True))
    candidate_employee_param = bindparam(
        "candidate_employee_id", type_=UUID(as_uuid=True)
    )
    distance = Resume.embedding.cosine_distance(query_embedding)
    nearest = (
        select(
            Employee.id.label("employee_id"),
            Resume.id.label("resume_id"),
            Employee.tenure_months.label("tenure_months"),
            distance.label("distance"),
        )
        .join(Resume, Resume.employee_id == Employee.id)
        .where(
            Employee.tenant_id == tenant_id_param,
            Employee.id != candidate_employee_param,
            Employee.tenure_months.is_not(None),
            Employee.tenure_months >= 0,
            Resume.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(candidate_limit)
        .cte("nearest")
    )
    latest_feedback = (
        select(ExitFeedback.exit_reason.label("exit_reason"))
        .where(
            ExitFeedback.employee_id == nearest.c.employee_id,
            func.btrim(ExitFeedback.exit_reason) != "",
        )
        .order_by(ExitFeedback.submitted_at.desc(), ExitFeedback.id.desc())
        .limit(1)
        .lateral("latest_feedback")
    )
    return (
        select(
            nearest.c.employee_id,
            (1 - nearest.c.distance).label("similarity"),
            latest_feedback.c.exit_reason,
            nearest.c.tenure_months,
        )
        .select_from(nearest)
        .join(latest_feedback, true())
        .where(nearest.c.distance < 1)
        .order_by(
            nearest.c.distance,
            nearest.c.employee_id,
            nearest.c.resume_id,
        )
        .limit(limit)
    )


async def verify_hnsw_plan(
    session: AsyncSession,
    statement,
    params: dict,
) -> None:
    compiled = statement.compile()
    explain = text(
        "EXPLAIN " + str(statement)
    ).bindparams(
        bindparam("query_embedding", type_=Vector(384)),
        bindparam("tenant_id", type_=UUID(as_uuid=True)),
        bindparam("candidate_employee_id", type_=UUID(as_uuid=True)),
    )
    explain_params = dict(compiled.params)
    explain_params.update(params)
    result = await session.execute(explain, explain_params)
    plan = "\n".join(row[0] for row in result)
    if "ix_resumes_embedding_hnsw_cosine" not in plan:
        raise RuntimeError(
            "PostgreSQL did not select the HNSW index for the optimized benchmark "
            f"query. Query plan:\n{plan}"
        )


async def tenant_id_for_name(session: AsyncSession, tenant_name: str) -> uuid.UUID:
    tenant_id = await session.scalar(
        select(Tenant.id).where(Tenant.name == tenant_name)
    )
    if tenant_id is None:
        raise RuntimeError(f"Tenant not found: {tenant_name}")
    return tenant_id


async def candidate_embedding(
    session: AsyncSession,
    tenant_id: uuid.UUID,
) -> tuple[list[float], uuid.UUID]:
    result = await session.execute(
        select(Resume.embedding, Employee.id)
        .join(Employee, Employee.id == Resume.employee_id)
        .where(
            Employee.tenant_id == tenant_id,
            Resume.embedding.is_not(None),
        )
        .order_by(Employee.id)
        .limit(1)
    )
    row = result.first()
    if row is None:
        raise RuntimeError("No resume embedding found for benchmark tenant")
    embedding = row[0]
    if hasattr(embedding, "tolist"):
        embedding = embedding.tolist()
    return list(embedding), row[1]


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


async def run_benchmark(args: argparse.Namespace) -> dict:
    if "postgresql+psycopg2://" in args.database_url:
        database_url = args.database_url.replace(
            "postgresql+psycopg2://", "postgresql+asyncpg://"
        )
    elif "postgresql://" in args.database_url:
        database_url = args.database_url.replace(
            "postgresql://", "postgresql+asyncpg://", 1
        )
    else:
        database_url = args.database_url

    engine = create_async_engine(database_url, pool_pre_ping=True)
    async with AsyncSession(engine) as session:
        tenant_id = await tenant_id_for_name(session, args.tenant_name)
        embedding, candidate_employee_id = await candidate_embedding(session, tenant_id)

        await session.execute(text(f"SET hnsw.ef_search = {args.ef_search}"))
        await session.execute(text("SET hnsw.iterative_scan = 'strict_order'"))
        await session.execute(text("SET hnsw.max_scan_tuples = 20000"))
        await session.execute(text("SET LOCAL statement_timeout = '5000ms'"))

        optimized_statement = optimized_ann_statement(
            args.limit,
            max(args.limit * 10, args.ef_search),
        )
        optimized_params = {
            "query_embedding": embedding,
            "tenant_id": tenant_id,
            "candidate_employee_id": candidate_employee_id,
        }
        await verify_hnsw_plan(session, optimized_statement, optimized_params)

        async def execute_optimized() -> None:
            result = await session.execute(optimized_statement, optimized_params)
            if len(result.all()) < args.limit:
                raise RuntimeError(
                    "Optimized ANN query returned fewer results than requested; "
                    "increase the candidate pool or iterative-scan limit"
                )

        async def execute_existing_service() -> None:
            await find_similar_profiles(
                session=session,
                tenant_id=tenant_id,
                candidate_embedding=embedding,
                limit=args.limit,
                candidate_employee_id=candidate_employee_id,
            )

        for _ in range(args.warmup):
            await execute_optimized()
        for _ in range(args.warmup):
            await execute_existing_service()

        optimized_latencies_ms: list[float] = []
        for _ in range(args.queries):
            started = perf_counter()
            await execute_optimized()
            optimized_latencies_ms.append((perf_counter() - started) * 1000)

        existing_service_latencies_ms: list[float] = []
        for _ in range(args.queries):
            started = perf_counter()
            await execute_existing_service()
            existing_service_latencies_ms.append((perf_counter() - started) * 1000)

    await engine.dispose()

    p50 = percentile(optimized_latencies_ms, 0.50)
    p95 = percentile(optimized_latencies_ms, 0.95)
    average = statistics.fmean(optimized_latencies_ms)
    maximum = max(optimized_latencies_ms)
    baseline_p95 = percentile(existing_service_latencies_ms, 0.95)
    passed = p95 < LATENCY_LIMIT_MS

    return {
        "tenant_name": args.tenant_name,
        "tenant_id": str(tenant_id),
        "warmup_queries": args.warmup,
        "measured_queries": args.queries,
        "limit": args.limit,
        "ef_search": args.ef_search,
        "iterative_scan": "strict_order",
        "candidate_pool": max(args.limit * 10, args.ef_search),
        "hnsw_m": 16,
        "hnsw_ef_construction": 128,
        "optimized_query": "direct cosine-distance ordering with tenant filter and lateral latest feedback",
        "hnsw_index_used": True,
        "latency_ms": {
            "p50": round(p50, 3),
            "p95": round(p95, 3),
            "average": round(average, 3),
            "maximum": round(maximum, 3),
        },
        "existing_service_baseline_latency_ms": {
            "p50": round(percentile(existing_service_latencies_ms, 0.50), 3),
            "p95": round(baseline_p95, 3),
            "average": round(statistics.fmean(existing_service_latencies_ms), 3),
            "maximum": round(max(existing_service_latencies_ms), 3),
        },
        "threshold_ms": LATENCY_LIMIT_MS,
        "p95_pass": passed,
        "status": "PASS" if passed else "FAIL",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--tenant-name", default="benchmark-target")
    parser.add_argument("--tenant-id", help=argparse.SUPPRESS)
    parser.add_argument("--warmup", type=int, default=WARMUP_QUERIES)
    parser.add_argument("--queries", type=int, default=MEASURED_QUERIES)
    parser.add_argument("--limit", type=int, default=LIMIT)
    parser.add_argument("--ef-search", type=int, default=EF_SEARCH)
    args = parser.parse_args()

    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    if args.warmup < 0:
        parser.error("--warmup must be zero or greater")
    if args.queries <= 0:
        parser.error("--queries must be greater than zero")
    if args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.ef_search <= 0:
        parser.error("--ef-search must be greater than zero")

    report = asyncio.run(run_benchmark(args))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
