"""Give the seeded leavers invented exit reasons, for a demonstration only.

None of the imported datasets says why people left, so ``likely_reason`` is
always empty on them. This script adds one reason per leaver to a local
database. The reasons are INVENTED: they follow simple rules over the known
columns (overtime, work-life balance, pay against the same job, tenure) plus a
fixed pseudo-random choice. They say nothing about real people and must not be
used to measure Model 2.

Every row is stored with ``source_dataset = 'demo-invented-reasons'``: the demo
page labels such reasons, and ``--remove`` deletes exactly these rows. People
who already have a reason are left alone. Repeating the command changes nothing.

Usage (from ``backend/``, stack running and seeded)::

    python -m scripts.demo_exit_reasons
    python -m scripts.demo_exit_reasons --remove
"""
from __future__ import annotations

import argparse
import asyncio
import random
import sys
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, ExitFeedback, Tenant
from app.domain.exit_reasons import ExitReason
from scripts.demo_ui import INVENTED_REASONS_DATASET, demo_settings

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def invented_reason(employee: Employee, typical_income: float | None) -> ExitReason:
    """A plausible reason for this person; the same one on every run."""
    weights = {
        ExitReason.MANAGEMENT: 1.0,
        ExitReason.WORK_ENVIRONMENT: 1.0,
        ExitReason.RELOCATION: 0.7,
        ExitReason.CAREER_CHANGE: 0.5,
        ExitReason.COMPENSATION: 0.7,
        ExitReason.CAREER_GROWTH: 0.5,
        ExitReason.WORK_LIFE_BALANCE: 0.3,
        ExitReason.JOB_FIT: 0.3,
    }
    if employee.overtime:
        weights[ExitReason.WORK_LIFE_BALANCE] += 2
        if employee.work_life_balance is not None and employee.work_life_balance <= 2:
            weights[ExitReason.WORK_LIFE_BALANCE] += 4
    if typical_income and employee.monthly_income and float(employee.monthly_income) < 0.9 * typical_income:
        weights[ExitReason.COMPENSATION] += 4
    if employee.tenure_months is not None:
        if employee.tenure_months >= 48:
            weights[ExitReason.CAREER_GROWTH] += 4
        elif employee.tenure_months <= 12:
            weights[ExitReason.JOB_FIT] += 3
            weights[ExitReason.MANAGEMENT] += 1
    choice = random.Random(f"{employee.source_dataset}:{employee.source_record_id}")
    return choice.choices(list(weights), list(weights.values()))[0]


async def add(session: AsyncSession, tenant_id: uuid.UUID) -> Counter[str]:
    known = select(ExitFeedback.employee_id).where(func.btrim(ExitFeedback.exit_reason) != "")
    leavers = list(
        await session.scalars(
            select(Employee).where(
                Employee.tenant_id == tenant_id, Employee.status == "exited", Employee.id.not_in(known)
            )
        )
    )
    incomes: dict[str | None, list[float]] = defaultdict(list)
    for employee in leavers:
        if employee.monthly_income:
            incomes[employee.job_title].append(float(employee.monthly_income))
    added: Counter[str] = Counter()
    for employee in leavers:
        pay = incomes.get(employee.job_title)
        reason = invented_reason(employee, median(pay) if pay else None)
        await session.execute(
            insert(ExitFeedback).values(
                id=uuid.uuid4(),
                employee_id=employee.id,
                exit_reason=reason.value,
                details={"invented": True},
                source_dataset=INVENTED_REASONS_DATASET,
                source_record_id=employee.source_record_id,
            )
        )
        added[reason.value] += 1
    return added


async def run(database_url: str, tenant_name: str, *, remove: bool) -> None:
    engine = create_async_engine(make_url(database_url).set(drivername="postgresql+asyncpg"))
    try:
        async with AsyncSession(engine) as session:
            tenant_id = await session.scalar(
                select(Tenant.id).where(Tenant.name == tenant_name).order_by(Tenant.created_at).limit(1)
            )
            if tenant_id is None:
                raise SystemExit(f"tenant {tenant_name!r} is not in the database: run the seed first")
            if remove:
                people = select(Employee.id).where(Employee.tenant_id == tenant_id)
                result = await session.execute(
                    delete(ExitFeedback).where(
                        ExitFeedback.source_dataset == INVENTED_REASONS_DATASET, ExitFeedback.employee_id.in_(people)
                    )
                )
                print(f"Removed {result.rowcount} invented reasons")
            else:
                added = await add(session, tenant_id)
                print(f"Added {added.total()} invented reasons")
                for reason, count in added.most_common():
                    print(f"  {reason}: {count}")
            await session.commit()
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remove", action="store_true", help="Delete the invented reasons.")
    args = parser.parse_args()
    settings = demo_settings()
    if not settings.get("DATABASE_URL"):
        parser.error("DATABASE_URL is not set")
    if make_url(settings["DATABASE_URL"]).host not in LOCAL_HOSTS:
        parser.error("invented reasons may only be written to a database on this computer")
    asyncio.run(
        run(settings["DATABASE_URL"], settings.get("SEED_TENANT_NAME", "Example organisation"), remove=args.remove)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
