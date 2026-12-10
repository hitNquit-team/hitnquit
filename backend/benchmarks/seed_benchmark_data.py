"""Deterministically seed synthetic tenant-scoped data for the pgvector benchmark.

The dataset gives ``find_similar_profiles()`` real filtering work: one large
target tenant, secondary tenants whose vectors share the same HNSW index, and
inside every tenant a fixed share of profiles the search must skip (still
employed, unknown tenure), profiles it must return without a reason (only a
blank exit reason), plus employees with a second resume and with an older
feedback row.

Every id, vector and timestamp is derived from ``SEED`` and the row index, so
two databases seeded with the same arguments hold identical rows and a second
run on the same database inserts nothing.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, ExitFeedback, Resume, Tenant

DIMENSION = 384
SEED = 20260402
DATASET = "pgvector-benchmark-v2"
TARGET_TENANT_NAME = "benchmark-target"
SECONDARY_TENANT_NAMES = ("benchmark-secondary-a", "benchmark-secondary-b")
NAMESPACE = uuid.UUID("8b7c3e16-b1e9-4a55-a5b4-f3e2d9047c61")
EMBEDDING_MODEL = "benchmark-deterministic-384-v1"
PARSER_VERSION = "benchmark-seed-v2"

DEFAULT_TARGET_TENANT_COUNT = 12_000
DEFAULT_SECONDARY_COUNT = 4_000
DEFAULT_BATCH_SIZE = 500
MINIMUM_ELIGIBLE_PROFILES = 10_000

_SECOND_RESUME_SEED_OFFSET = 500_000
_EXIT_REASONS = ("workload", "career_growth", "compensation", "management")
_LATEST_FEEDBACK_AT = datetime(2025, 3, 1, tzinfo=timezone.utc)
_OLDER_FEEDBACK_AT = datetime(2024, 3, 1, tzinfo=timezone.utc)


@dataclass(frozen=True, slots=True)
class ProfileShape:
    """What the seed creates for one employee index (the same in every tenant)."""

    has_feedback: bool
    blank_feedback: bool
    tenure_known: bool
    second_resume: bool
    older_feedback: bool

    @property
    def eligible(self) -> bool:
        """Whether the profile is meant to be a valid search neighbour.

        Such a profile has left the organisation (the seed gives exactly the
        employees with feedback the status ``exited``) and has a known tenure.
        The exit reason may be blank: the search does not require one.
        """
        return self.has_feedback and self.tenure_known


def profile_shape(index: int) -> ProfileShape:
    """Return the deterministic shape of employee ``index``: 88% are eligible."""
    return ProfileShape(
        has_feedback=index % 10 != 9,
        blank_feedback=index % 50 == 1,
        tenure_known=index % 50 != 0,
        second_resume=index % 20 == 5,
        older_feedback=index % 25 == 2,
    )


def eligible_profile_count(count: int) -> int:
    return sum(1 for index in range(count) if profile_shape(index).eligible)


def stable_uuid(kind: str, tenant_id: uuid.UUID, index: int) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}|{tenant_id}|{index}")


def normalized_vector(rng: random.Random) -> list[float]:
    vector = [rng.gauss(0.0, 1.0) for _ in range(DIMENSION)]
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


def find_or_create_tenant(session: Session, name: str) -> Tenant:
    tenant = session.scalar(select(Tenant).where(Tenant.name == name).order_by(Tenant.id).limit(1))
    if tenant is None:
        tenant = Tenant(id=uuid.uuid5(NAMESPACE, f"tenant|{name}"), name=name)
        session.add(tenant)
        session.flush()
    return tenant


def _tenant_rows(
    tenant: Tenant,
    start: int,
    stop: int,
    rng: random.Random,
    second_resume_rng: random.Random,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build employees, resumes and exit feedback for indexes ``start..stop - 1``."""
    employees: list[dict[str, Any]] = []
    resumes: list[dict[str, Any]] = []
    feedbacks: list[dict[str, Any]] = []

    for index in range(start, stop):
        shape = profile_shape(index)
        source_id = f"{DATASET}-{index:06d}"
        employee_id = stable_uuid("employee", tenant.id, index)

        employees.append({
            "id": employee_id,
            "tenant_id": tenant.id,
            "status": "exited" if shape.has_feedback else "active",
            "hire_date": date(2018 + (index % 6), 1 + (index % 12), 1),
            "exit_date": date(2024, 1 + (index % 12), 1) if shape.has_feedback else None,
            "source_dataset": DATASET,
            "source_record_id": source_id,
            "job_title": ("Engineer", "Analyst", "Manager", "Specialist")[index % 4],
            "overtime": index % 3 == 0,
            "monthly_income": 3000 + (index % 120) * 25,
            "work_life_balance": 1 + (index % 5),
            "tenure_months": 1 + (index * 7) % 180 if shape.tenure_known else None,
        })

        embeddings = [("resume", normalized_vector(rng))]
        if shape.second_resume:
            embeddings.append(("resume-2", normalized_vector(second_resume_rng)))
        for kind, embedding in embeddings:
            resumes.append({
                "id": stable_uuid(kind, tenant.id, index),
                "employee_id": employee_id,
                "parsed_skills": {
                    "benchmark_index": index,
                    "job_family": ("engineering", "analysis", "management", "operations")[index % 4],
                },
                "profile_text": f"Benchmark profile {index}",
                "embedding": embedding,
                "source_uri": f"synthetic://{DATASET}/{source_id}/{kind}",
                "parser_version": PARSER_VERSION,
                "embedding_model": EMBEDDING_MODEL,
            })

        if shape.has_feedback:
            feedbacks.append({
                "id": stable_uuid("feedback", tenant.id, index),
                "employee_id": employee_id,
                "exit_reason": "   " if shape.blank_feedback else _EXIT_REASONS[index % 4],
                "details": {"benchmark": True, "tenant": tenant.name},
                "source_dataset": DATASET,
                "source_record_id": source_id,
                "submitted_at": _LATEST_FEEDBACK_AT,
            })
        if shape.has_feedback and shape.older_feedback:
            feedbacks.append({
                "id": stable_uuid("feedback-older", tenant.id, index),
                "employee_id": employee_id,
                "exit_reason": _EXIT_REASONS[(index + 1) % 4],
                "details": {"benchmark": True, "tenant": tenant.name},
                "source_dataset": DATASET,
                "source_record_id": f"{source_id}-older",
                "submitted_at": _OLDER_FEEDBACK_AT,
            })

    return employees, resumes, feedbacks


def _batches(count: int, size: int) -> Iterator[tuple[int, int]]:
    for start in range(0, count, size):
        yield start, min(start + size, count)


def _dataset_row_counts(session: Session) -> dict[str, int]:
    employees = session.scalar(
        select(func.count()).select_from(Employee).where(Employee.source_dataset == DATASET)
    )
    resumes = session.scalar(
        select(func.count()).select_from(Resume).where(Resume.parser_version == PARSER_VERSION)
    )
    feedbacks = session.scalar(
        select(func.count()).select_from(ExitFeedback).where(ExitFeedback.source_dataset == DATASET)
    )
    return {"employees": employees or 0, "resumes": resumes or 0, "exit_feedbacks": feedbacks or 0}


def insert_tenant_data(
    session: Session,
    tenant: Tenant,
    count: int,
    seed_offset: int,
    batch_size: int,
) -> None:
    """Insert the tenant's rows batch by batch, skipping the ones already present.

    A batch commits its employees, resumes and feedback together, so a tenant
    that already has ``count`` employees of this dataset is complete and is
    left untouched without regenerating its vectors.
    """
    seeded_employees = session.scalar(
        select(func.count())
        .select_from(Employee)
        .where(Employee.tenant_id == tenant.id, Employee.source_dataset == DATASET)
    )
    if seeded_employees == count:
        return

    rng = random.Random(SEED + seed_offset)
    second_resume_rng = random.Random(SEED + _SECOND_RESUME_SEED_OFFSET + seed_offset)

    for start, stop in _batches(count, batch_size):
        employees, resumes, feedbacks = _tenant_rows(tenant, start, stop, rng, second_resume_rng)
        for model, rows in ((Employee, employees), (Resume, resumes), (ExitFeedback, feedbacks)):
            if rows:
                session.execute(insert(model).on_conflict_do_nothing(index_elements=["id"]), rows)
        session.commit()
        # Every resume is inserted into the HNSW index, which takes minutes for the whole dataset.
        print(f"seeded {tenant.name}: {stop:,} of {count:,} employees", file=sys.stderr, flush=True)


def sync_database_url(database_url: str) -> str:
    """The seed is synchronous: run it through psycopg2 whatever driver the URL names."""
    return make_url(database_url).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)


def seed_dataset(
    database_url: str,
    *,
    target_tenant_count: int = DEFAULT_TARGET_TENANT_COUNT,
    secondary_count: int = DEFAULT_SECONDARY_COUNT,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, Any]:
    """Create the benchmark tenants idempotently, then vacuum and analyze their tables."""
    if eligible_profile_count(target_tenant_count) < MINIMUM_ELIGIBLE_PROFILES:
        raise ValueError(
            f"target_tenant_count={target_tenant_count} yields "
            f"{eligible_profile_count(target_tenant_count)} eligible profiles; "
            f"at least {MINIMUM_ELIGIBLE_PROFILES} are required"
        )
    if secondary_count < 0:
        raise ValueError("secondary_count must be non-negative")
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero")

    per_tenant, remainder = divmod(secondary_count, len(SECONDARY_TENANT_NAMES))
    tenant_plan = [(TARGET_TENANT_NAME, target_tenant_count, 0)]
    tenant_plan += [
        (name, per_tenant + (1 if position < remainder else 0), 1000 + position)
        for position, name in enumerate(SECONDARY_TENANT_NAMES)
    ]

    engine = create_engine(sync_database_url(database_url))
    try:
        with Session(engine) as session:
            before = _dataset_row_counts(session)
            for name, count, seed_offset in tenant_plan:
                tenant = find_or_create_tenant(session, name)
                session.commit()
                insert_tenant_data(session, tenant, count, seed_offset, batch_size)
            after = _dataset_row_counts(session)

        created = {key: after[key] - before[key] for key in after}
        # A bulk load leaves the planner without statistics and the heap without
        # hint bits or a visibility map. Rolled-back test transactions leave
        # their vectors in the HNSW index, where scans have to step over them.
        # Autovacuum fixes both only later, so the benchmark would measure the
        # leftovers; hence on every run, not only after an insert.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text("VACUUM (ANALYZE) employees, resumes, exit_feedbacks"))
    finally:
        engine.dispose()

    return {
        "seed": SEED,
        "dimension": DIMENSION,
        "dataset": DATASET,
        "embedding_model": EMBEDDING_MODEL,
        "target_tenant": TARGET_TENANT_NAME,
        "target_tenant_count": target_tenant_count,
        "target_tenant_eligible": eligible_profile_count(target_tenant_count),
        "secondary_tenant_count": secondary_count,
        "created": created,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument(
        "--target-tenant-count",
        type=int,
        default=DEFAULT_TARGET_TENANT_COUNT,
        help="employees in the target tenant; 88%% of them are eligible profiles (default: %(default)s)",
    )
    parser.add_argument(
        "--secondary-count",
        type=int,
        default=DEFAULT_SECONDARY_COUNT,
        help="employees split between the secondary tenants (default: %(default)s)",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    args = parser.parse_args()

    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    try:
        summary = seed_dataset(
            args.database_url,
            target_tenant_count=args.target_tenant_count,
            secondary_count=args.secondary_count,
            batch_size=args.batch_size,
        )
    except ValueError as exc:
        parser.error(str(exc))

    print(json.dumps(summary, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
