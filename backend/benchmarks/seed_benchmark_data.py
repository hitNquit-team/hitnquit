"""Deterministically seed synthetic tenant-scoped data for pgvector benchmarking."""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import uuid
from datetime import date
from pathlib import Path
from typing import Iterable

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, ExitFeedback, Resume, Tenant


DIMENSION = 384
SEED = 20260402
DATASET = "pgvector-benchmark-v1"
TARGET_TENANT_NAME = "benchmark-target"
SECONDARY_TENANT_NAMES = ("benchmark-secondary-a", "benchmark-secondary-b")
NAMESPACE = uuid.UUID("8b7c3e16-b1e9-4a55-a5b4-f3e2d9047c61")
EMBEDDING_MODEL = "benchmark-deterministic-384-v1"


def stable_uuid(kind: str, tenant_id: uuid.UUID, index: int) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}|{tenant_id}|{index}")


def normalized_vector(rng: random.Random) -> list[float]:
    vector = [rng.gauss(0.0, 1.0) for _ in range(DIMENSION)]
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


def chunks(values: list[dict], size: int) -> Iterable[list[dict]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def find_or_create_tenant(session: Session, name: str) -> Tenant:
    tenant = session.scalar(select(Tenant).where(Tenant.name == name))
    if tenant is None:
        tenant = Tenant(name=name)
        session.add(tenant)
        session.flush()
    return tenant


def insert_tenant_data(
    session: Session,
    tenant: Tenant,
    count: int,
    rng: random.Random,
    batch_size: int,
) -> dict[str, int]:
    employees: list[dict] = []
    resumes: list[dict] = []
    feedbacks: list[dict] = []

    for index in range(count):
        source_id = f"{DATASET}-{index:06d}"
        employee_id = stable_uuid("employee", tenant.id, index)
        resume_id = stable_uuid("resume", tenant.id, index)
        vector = normalized_vector(rng)
        status = "exited" if index % 4 == 0 else "active"
        tenure_months = 6 + (index * 7) % 180

        employees.append({
            "id": employee_id,
            "tenant_id": tenant.id,
            "status": status,
            "hire_date": date(2018 + (index % 6), 1 + (index % 12), 1),
            "exit_date": date(2024, 1 + (index % 12), 1) if status == "exited" else None,
            "source_dataset": DATASET,
            "source_record_id": source_id,
            "job_title": ("Engineer", "Analyst", "Manager", "Specialist")[index % 4],
            "overtime": (index % 3 == 0),
            "monthly_income": 3000 + (index % 120) * 25,
            "work_life_balance": 1 + (index % 5),
            "tenure_months": tenure_months,
        })
        resumes.append({
            "id": resume_id,
            "employee_id": employee_id,
            "parsed_skills": {
                "benchmark_index": index,
                "job_family": ("engineering", "analysis", "management", "operations")[index % 4],
            },
            "profile_text": f"Benchmark profile {index}",
            "embedding": vector,
            "source_uri": f"synthetic://{DATASET}/{source_id}",
            "parser_version": "benchmark-seed-v1",
            "embedding_model": EMBEDDING_MODEL,
        })
        if index % 10 < 9:
            feedbacks.append({
                "id": stable_uuid("feedback", tenant.id, index),
                "employee_id": employee_id,
                "exit_reason": ("workload", "career_growth", "compensation", "management")[index % 4],
                "details": {"benchmark": True, "tenant": tenant.name},
                "source_dataset": DATASET,
                "source_record_id": source_id,
            })

    created = {"employees": 0, "resumes": 0, "exit_feedbacks": 0}

    for batch in chunks(employees, batch_size):
        statement = insert(Employee).values(batch).on_conflict_do_nothing(
            index_elements=["id"]
        )
        result = session.execute(statement)
        created["employees"] += result.rowcount or 0

    for batch in chunks(resumes, batch_size):
        statement = insert(Resume).values(batch).on_conflict_do_nothing(
            index_elements=["id"]
        )
        result = session.execute(statement)
        created["resumes"] += result.rowcount or 0

    for batch in chunks(feedbacks, batch_size):
        statement = insert(ExitFeedback).values(batch).on_conflict_do_nothing(
            index_elements=["id"]
        )
        result = session.execute(statement)
        created["exit_feedbacks"] += result.rowcount or 0

    session.commit()
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--target-tenant-count", type=int, default=10000)
    parser.add_argument("--secondary-count", type=int, default=2000)
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()

    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    if args.target_tenant_count < 10000:
        parser.error("--target-tenant-count must be at least 10000")
    if args.secondary_count < 0:
        parser.error("--secondary-count must be non-negative")
    if args.batch_size <= 0:
        parser.error("--batch-size must be greater than zero")

    database_url = args.database_url.replace(
        "postgresql+asyncpg://", "postgresql+psycopg2://"
    )
    engine = create_engine(database_url)
    totals = {"employees": 0, "resumes": 0, "exit_feedbacks": 0}

    with Session(engine) as session:
        target = find_or_create_tenant(session, TARGET_TENANT_NAME)
        session.commit()

        target_rng = random.Random(SEED)
        target_result = insert_tenant_data(
            session, target, args.target_tenant_count, target_rng, args.batch_size
        )
        for key in totals:
            totals[key] += target_result[key]

        remaining_per_tenant = (
            args.secondary_count // len(SECONDARY_TENANT_NAMES)
            if args.secondary_count
            else 0
        )
        remainder = args.secondary_count % len(SECONDARY_TENANT_NAMES)
        for tenant_index, tenant_name in enumerate(SECONDARY_TENANT_NAMES):
            tenant_count = remaining_per_tenant + (1 if tenant_index < remainder else 0)
            tenant = find_or_create_tenant(session, tenant_name)
            session.commit()
            tenant_rng = random.Random(SEED + 1000 + tenant_index)
            tenant_result = insert_tenant_data(
                session, tenant, tenant_count, tenant_rng, args.batch_size
            )
            for key in totals:
                totals[key] += tenant_result[key]

    print(json.dumps({
        "seed": SEED,
        "dimension": DIMENSION,
        "dataset": DATASET,
        "target_tenant": TARGET_TENANT_NAME,
        "target_tenant_count": args.target_tenant_count,
        "secondary_tenant_count": args.secondary_count,
        "created": totals,
        "embedding_model": EMBEDDING_MODEL,
    }, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
