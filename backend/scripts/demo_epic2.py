"""Demo of Epic 2: three resumes through the API, from upload to prediction.

The script drives a running stack (API, worker, database with the seeded HR
history) the way a client would and prints what the demo session shows:

1. three resumes uploaded for a vacancy of the organisation that has history:
   the job, the profile after parsing and the prediction with its evidence;
2. a repeated upload with the same Idempotency-Key: the same job, nothing new;
3. an organisation without history: the job completes with insufficient_data;
4. another organisation asking for those records: 404; no token: 401.

Organisations and vacancies have no API yet, so the script creates the two
vacancies and the empty organisation in the database (fixed ids, safe to
repeat). Everything else goes through HTTP.

Usage (from ``backend/``, stack running and seeded, see docs/ingestion/RUNBOOK.md)::

    python -m scripts.demo_epic2 --report ../docs/EPIC2_DEMO.md

``DATABASE_URL`` and ``AUTH_JWT_SECRET`` are read from the environment or
``backend/.env``; ``--history-tenant`` defaults to ``SEED_TENANT_NAME``.
The resumes are the synthetic documents of ``tests/golden/resumes/dev``.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.models import Tenant, Vacancy
from app.schemas.employees import EmployeeProfileResponse
from app.schemas.jobs import JobResponse, ResumeUploadAccepted
from app.schemas.prediction_examples import demo_uuid

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RESUMES_DIR = BACKEND_DIR / "tests" / "golden" / "resumes" / "dev"
RESUMES = ("r02_sales.pdf", "r04_finance.docx", "r01_software.pdf")
VACANCY = {"title": "Sales Executive", "department": "Sales"}

EMPTY_TENANT_ID = demo_uuid("e200")
EMPTY_TENANT_NAME = "demo-epic2-no-history"
HISTORY_VACANCY_ID = demo_uuid("e2c1")
EMPTY_VACANCY_ID = demo_uuid("e2c2")

JOB_TIMEOUT_SECONDS = 120
MINIMUM_NEIGHBORS = 3


@dataclass
class Run:
    """What the demo printed and which of its checks held."""

    lines: list[str] = field(default_factory=list)
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    def say(self, line: str = "") -> None:
        print(line)
        self.lines.append(line)

    def check(self, title: str, passed: bool, got: Any = "") -> None:
        self.checks.append((title, passed, str(got)))
        self.say(f"  [{'PASS' if passed else 'FAIL'}] {title}" + (f" — {got}" if got != "" else ""))

    @property
    def passed(self) -> bool:
        return all(passed for _, passed, _ in self.checks)


@dataclass
class Demo:
    client: httpx.AsyncClient
    secret: str
    run: Run

    def headers(self, tenant_id: uuid.UUID, role: str = "hr_manager") -> dict[str, str]:
        token = create_access_token(
            secret=self.secret,
            subject="demo-epic2",
            tenant_id=tenant_id,
            role=role,
            expires_in=timedelta(minutes=30),
        )
        return {"Authorization": f"Bearer {token}"}

    async def upload(self, tenant_id: uuid.UUID, vacancy_id: uuid.UUID, path: Path, key: str) -> httpx.Response:
        return await self.client.post(
            "/api/v1/resumes/upload",
            headers={**self.headers(tenant_id), "Idempotency-Key": key},
            data={"vacancy_id": str(vacancy_id)},
            # The API keeps neither the name nor the extension of the file.
            files={"file": ("resume" + path.suffix, path.read_bytes())},
        )

    async def wait_for_job(self, tenant_id: uuid.UUID, job_id: uuid.UUID) -> JobResponse:
        deadline = time.monotonic() + JOB_TIMEOUT_SECONDS
        while True:
            response = await self.client.get(f"/api/v1/jobs/{job_id}", headers=self.headers(tenant_id, "viewer"))
            response.raise_for_status()
            job = JobResponse.model_validate(response.json())
            if job.status in {"completed", "failed"}:
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(f"job {job_id} is still {job.status} after {JOB_TIMEOUT_SECONDS} s")
            await asyncio.sleep(0.3)


async def prepare(session: AsyncSession, history_tenant_name: str) -> uuid.UUID:
    """Create what has no API: the empty organisation and one vacancy for each of the two."""
    history_tenant_id = await session.scalar(
        select(Tenant.id).where(Tenant.name == history_tenant_name).order_by(Tenant.created_at).limit(1)
    )
    if history_tenant_id is None:
        raise SystemExit(f"tenant {history_tenant_name!r} is not in the database: run the seed first")

    await session.execute(
        insert(Tenant).values(id=EMPTY_TENANT_ID, name=EMPTY_TENANT_NAME).on_conflict_do_nothing(index_elements=["id"])
    )
    for vacancy_id, tenant_id in ((HISTORY_VACANCY_ID, history_tenant_id), (EMPTY_VACANCY_ID, EMPTY_TENANT_ID)):
        await session.execute(
            insert(Vacancy)
            .values(id=vacancy_id, tenant_id=tenant_id, **VACANCY)
            .on_conflict_do_nothing(index_elements=["id"])
        )
    await session.commit()
    return history_tenant_id


def _months(months: int | None) -> str:
    return "?" if months is None else f"{months} міс."


async def show_resume(demo: Demo, tenant_id: uuid.UUID, path: Path) -> dict[str, Any] | None:
    """Upload one resume and show its job, profile and prediction."""
    run = demo.run
    run.say(f"### Резюме `{path.name}`")
    run.say()
    key = str(uuid.uuid4())
    started = time.perf_counter()
    response = await demo.upload(tenant_id, HISTORY_VACANCY_ID, path, key)
    upload_ms = (time.perf_counter() - started) * 1000
    run.check("Завантаження прийнято: 202", response.status_code == 202, f"{response.status_code}, {upload_ms:.0f} мс")
    if response.status_code != 202:
        run.say(f"  {response.text}")
        return None
    accepted = ResumeUploadAccepted.model_validate(response.json())

    job = await demo.wait_for_job(tenant_id, accepted.job_id)
    seconds = time.perf_counter() - started
    run.check(
        "Задача завершена: completed",
        job.status == "completed",
        f"{job.status}, спроб {job.attempts}, {seconds:.1f} с від завантаження",
    )
    if job.status != "completed" or job.prediction is None:
        run.say(f"  error_code: {job.error_code}")
        return None

    response = await demo.client.get(
        f"/api/v1/employees/{accepted.employee_id}", headers=demo.headers(tenant_id, "viewer")
    )
    profile = EmployeeProfileResponse.model_validate(response.json())
    parsed = profile.profile
    run.check("Профіль після розбору збережено", parsed is not None and bool(parsed.hard_skills))
    if parsed is not None:
        run.say()
        run.say(f"- Профіль: `{parsed.schema_version}`, парсер `{profile.parser_version}`")
        run.say(f"- Заголовок: {parsed.headline or '—'}")
        run.say(f"- Hard skills ({len(parsed.hard_skills)}): {', '.join(parsed.hard_skills)}")
        soft = ", ".join(item.skill for item in parsed.soft_skills) or "—"
        run.say(f"- Soft skills: {soft}")
        roles = "; ".join(f"{role.title} ({_months(role.duration_months)})" for role in parsed.roles)
        run.say(f"- Ролі: {roles}")
        run.say(f"- Досвід загалом: {_months(parsed.total_experience_months)}")
        run.say(f"- Шаблон тексту `{profile.profile_text_version}`, модель `{profile.embedding_model}`")
        run.say()

    prediction = job.prediction
    neighbors = prediction.evidence.neighbors
    run.check(
        f"Прогноз completed щонайменше з {MINIMUM_NEIGHBORS} сусідами",
        prediction.status == "completed" and len(neighbors) >= MINIMUM_NEIGHBORS,
        f"{prediction.status}, сусідів у evidence: {len(neighbors)}",
    )
    run.say()
    run.say(
        f"- Прогноз: стаж {prediction.predicted_tenure} міс., ризик раннього звільнення "
        f"{prediction.risk_score}, впевненість {prediction.confidence}, "
        f"ймовірна причина: {prediction.likely_reason or 'немає в історії'}"
    )
    run.say(f"- Модель `{prediction.evidence.model_version}`, evidence `{prediction.evidence.schema_version}`")
    run.say("- Найближчі історичні профілі:")
    run.say()
    run.say("  | № | Працівник | Схожість | Причина виходу |")
    run.say("  |---:|---|---:|---|")
    for neighbor in neighbors:
        run.say(
            f"  | {neighbor.rank} | `{neighbor.employee_id}` | {neighbor.similarity:.4f} "
            f"| {neighbor.matched_exit_reason or '—'} |"
        )
    run.say()
    return {"key": key, "accepted": accepted, "job": job, "path": path}


async def show_idempotency(demo: Demo, tenant_id: uuid.UUID, first: dict[str, Any]) -> None:
    run = demo.run
    run.say("### Повтор завантаження з тим самим Idempotency-Key")
    run.say()
    replay = await demo.upload(tenant_id, HISTORY_VACANCY_ID, first["path"], first["key"])
    same = replay.status_code == 202 and replay.json().get("job_id") == str(first["accepted"].job_id)
    run.check("Повтор повертає ту саму задачу", same, replay.json().get("job_id"))
    job = await demo.wait_for_job(tenant_id, first["accepted"].job_id)
    run.check("Задачу не виконано вдруге", job.attempts == first["job"].attempts, f"спроб {job.attempts}")
    run.say()


async def show_no_history(demo: Demo, path: Path) -> None:
    run = demo.run
    run.say("### Організація без історії")
    run.say()
    response = await demo.upload(EMPTY_TENANT_ID, EMPTY_VACANCY_ID, path, str(uuid.uuid4()))
    run.check("Завантаження прийнято: 202", response.status_code == 202, response.status_code)
    if response.status_code != 202:
        return
    job = await demo.wait_for_job(EMPTY_TENANT_ID, uuid.UUID(response.json()["job_id"]))
    prediction = job.prediction
    run.check("Задача завершена без помилки", (job.status, job.error_code) == ("completed", None), job.status)
    run.check(
        "Прогноз insufficient_data, метрики не вигадано",
        prediction is not None
        and prediction.status == "insufficient_data"
        and (prediction.predicted_tenure, prediction.risk_score, prediction.confidence) == (None, None, None),
        None if prediction is None else prediction.status,
    )
    run.say()


async def show_access_control(demo: Demo, tenant_id: uuid.UUID, first: dict[str, Any]) -> None:
    run = demo.run
    run.say("### Чужа організація і запит без токена")
    run.say()
    job: JobResponse = first["job"]
    paths = {
        "задача": f"/api/v1/jobs/{job.job_id}",
        "профіль": f"/api/v1/employees/{first['accepted'].employee_id}",
        "прогноз": f"/api/v1/predictions/{job.prediction.prediction_id}",
    }
    outsider = demo.headers(EMPTY_TENANT_ID, "admin")
    for name, path in paths.items():
        own = await demo.client.get(path, headers=demo.headers(tenant_id, "viewer"))
        foreign = await demo.client.get(path, headers=outsider)
        code = foreign.json().get("error", {}).get("code")
        run.check(
            f"{name}: власник 200, чужа організація 404",
            (own.status_code, foreign.status_code, code) == (200, 404, "NOT_FOUND"),
            f"{own.status_code} / {foreign.status_code} {code}",
        )
    anonymous = await demo.client.get(paths["задача"])
    run.check("Без токена: 401", anonymous.status_code == 401, anonymous.status_code)
    upload = await demo.client.post(
        "/api/v1/resumes/upload",
        headers=demo.headers(tenant_id, "viewer"),
        data={"vacancy_id": str(HISTORY_VACANCY_ID)},
        files={"file": ("resume.pdf", first["path"].read_bytes())},
    )
    run.check("Роль viewer не може завантажувати: 403", upload.status_code == 403, upload.status_code)
    foreign_vacancy = await demo.upload(EMPTY_TENANT_ID, HISTORY_VACANCY_ID, first["path"], str(uuid.uuid4()))
    run.check("Чужа вакансія: 404", foreign_vacancy.status_code == 404, foreign_vacancy.status_code)
    run.say()


def render_report(run: Run, facts: dict[str, str]) -> str:
    passed = sum(1 for _, ok, _ in run.checks if ok)
    lines = [
        "# Epic 2: запис демонстрації",
        "",
        "Згенеровано `python -m scripts.demo_epic2 --report ../docs/EPIC2_DEMO.md`. Резюме синтетичні",
        "(`backend/tests/golden/resumes/dev`), історія — з HR-датасетів після `seed`.",
        "",
        "| Параметр | Значення |",
        "|---|---|",
        *(f"| {name} | {value} |" for name, value in facts.items()),
        f"| Результат | **{passed}/{len(run.checks)} перевірок — {'PASS' if run.passed else 'FAIL'}** |",
        "",
        *run.lines,
    ]
    return "\n".join(lines).rstrip() + "\n"


async def main_async(args: argparse.Namespace) -> int:
    run = Run()
    url = make_url(args.database_url).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as session:
            tenant_id = await prepare(session, args.history_tenant)
            revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
            history = await session.execute(
                text(
                    "SELECT count(*) FILTER (WHERE status = 'exited'), count(*) FROM employees "
                    "WHERE tenant_id = :tenant AND status <> 'candidate'"
                ),
                {"tenant": tenant_id},
            )
            exited, total = history.one()
    finally:
        await engine.dispose()

    facts = {
        "Дата запуску (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "API": args.api_url,
        "Alembic revision": str(revision),
        "Організація з історією": f"{args.history_tenant}: {total} профілів, з них {exited} звільнених",
        "Вакансія": f"{VACANCY['title']}, {VACANCY['department']}",
    }
    async with httpx.AsyncClient(base_url=args.api_url, timeout=60) as client:
        health = await client.get("/health")
        if health.status_code != 200:
            raise SystemExit(f"{args.api_url}/health answered {health.status_code}")
        demo = Demo(client=client, secret=args.jwt_secret, run=run)

        run.say("## 1. Три резюме: задача, профіль, прогноз")
        run.say()
        shown = [await show_resume(demo, tenant_id, args.resumes_dir / name) for name in RESUMES]
        first = next((item for item in shown if item is not None), None)

        run.say("## 2. Ідемпотентність, брак історії, ізоляція")
        run.say()
        if first is None:
            run.check("Є завершена задача для наступних кроків", False)
        else:
            await show_idempotency(demo, tenant_id, first)
            await show_no_history(demo, args.resumes_dir / RESUMES[1])
            await show_access_control(demo, tenant_id, first)

    passed = sum(1 for _, ok, _ in run.checks if ok)
    print(f"Result: {passed}/{len(run.checks)} checks passed — {'PASS' if run.passed else 'FAIL'}")
    if args.report:
        report = Path(args.report)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(render_report(run, facts), encoding="utf-8")
        print(f"Report written to {report}")
    return 0 if run.passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    parser.add_argument(
        "--history-tenant",
        default=os.getenv("SEED_TENANT_NAME", "Example organisation"),
        help="Name of the organisation the seed filled with history.",
    )
    parser.add_argument("--resumes-dir", type=Path, default=DEFAULT_RESUMES_DIR)
    parser.add_argument("--report", help="Write a Markdown report to this path.")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    # The output is not ASCII. A redirected Windows console uses a legacy code
    # page that cannot encode all of it; lose a character, not the run.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    try:
        # Read from the environment or backend/.env, never from the command
        # line, so the key does not end up in the shell history.
        args.jwt_secret = get_settings().require_auth_jwt_secret()
    except RuntimeError as exc:
        parser.error(str(exc))
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
