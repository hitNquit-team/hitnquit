"""Demo web page: a resume goes in, the prediction and the people behind it come out.

A small local server next to the running stack. It serves the React app built
into ``frontend/dist`` (``npm run build`` in ``frontend/``), or, when it is not
built, the single-file page ``frontend/demo/index.html``, which also stays
at ``/classic``. It passes uploads to the product API::

    browser  ->  this server (127.0.0.1:8080)  ->  API (localhost:8000)

It is a presentation aid, not the product frontend. It exists because two
things the page needs have no API yet: sign-in and vacancies. The server signs
its own short-lived tokens, so the signing key never reaches the browser, and
creates a few demo vacancies in the database (fixed ids, safe to repeat). It
also reads the tenure of the matched employees, which the API does not return.
Anyone who can open the page acts as an HR manager of the demo organisation:
keep it on localhost.

Usage (from ``backend/``, stack running and seeded)::

    python -m scripts.demo_ui

``DATABASE_URL`` and ``AUTH_JWT_SECRET`` come from the environment. Those that
are not set are taken from ``infra/docker/.env``, the file the stack was
started with.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
import uvicorn
from dotenv import dotenv_values
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import aliased
from starlette.middleware.trustedhost import TrustedHostMiddleware

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.security import create_access_token
from app.db.models import Employee, ExitFeedback, Prediction, PredictionMatch, Resume, Vacancy
from app.schemas.prediction_examples import demo_uuid
from app.services.prediction_service import EARLY_EXIT_HORIZON_MONTHS
from scripts.demo_epic2 import (
    DEFAULT_RESUMES_DIR,
    EMPTY_TENANT_ID,
    EMPTY_VACANCY_ID,
    HISTORY_VACANCY_ID,
    prepare,
)
from scripts.demo_exits import (
    ExitForm,
    ExitNotPossible,
    current_employees,
    history,
    left_through_form,
    record_exit,
    recorded_exits,
    undo_exit,
)

REPO_DIR = Path(__file__).resolve().parents[2]
PAGE = REPO_DIR / "frontend" / "demo" / "index.html"
APP_DIR = REPO_DIR / "frontend" / "dist"
COMPOSE_ENV = REPO_DIR / "infra" / "docker" / ".env"

Company = Literal["history", "empty"]

# Rows written by scripts/demo_exit_reasons.py; the page labels them as invented.
INVENTED_REASONS_DATASET = "demo-invented-reasons"

# Positions that exist in the seeded history, so that a candidate is compared
# with people who held the same job. The first one is shared with demo_epic2.
VACANCIES: tuple[tuple[uuid.UUID, str, str], ...] = (
    (HISTORY_VACANCY_ID, "Sales Executive", "Sales"),
    (demo_uuid("e2c3"), "Laboratory Technician", "Research & Development"),
    (demo_uuid("e2c4"), "Healthcare Representative", "Research & Development"),
    (demo_uuid("e2c5"), "Human Resources", "Human Resources"),
)


@dataclass(frozen=True, slots=True)
class Sample:
    file: str
    label: str
    vacancy_id: uuid.UUID


# Synthetic resumes of the golden set, each with the vacancy that suits it.
SAMPLES: tuple[Sample, ...] = (
    Sample("r02_sales.pdf", "Менеджер з продажу", VACANCIES[0][0]),
    Sample("r05_laboratory.docx", "Лаборант", VACANCIES[1][0]),
    Sample("r03_healthcare.pdf", "Медичний працівник", VACANCIES[2][0]),
    Sample("r04_finance.docx", "Фінансовий контролер", VACANCIES[0][0]),
    Sample("r01_software.pdf", "Backend-розробник", VACANCIES[0][0]),
)
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@dataclass(slots=True)
class DemoState:
    """What the routes share; filled when the server starts."""

    api: httpx.AsyncClient
    sessions: Any
    secret: str
    history_tenant_id: uuid.UUID

    def tenant(self, company: Company) -> uuid.UUID:
        return self.history_tenant_id if company == "history" else EMPTY_TENANT_ID

    def headers(self, company: Company) -> dict[str, str]:
        token = create_access_token(
            secret=self.secret,
            subject="demo-ui",
            tenant_id=self.tenant(company),
            role="hr_manager",
            expires_in=timedelta(minutes=5),
        )
        return {"Authorization": f"Bearer {token}"}


def profile_line(profile_text: str | None, label: str) -> str | None:
    """Value of one ``Label: value`` line of a stored profile text."""
    for line in (profile_text or "").splitlines():
        name, separator, value = line.partition(": ")
        if separator and name == label:
            return value.strip() or None
    return None


async def matched_people(session: AsyncSession, prediction_id: uuid.UUID, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    """Everyone the prediction was calculated from, the most similar first."""
    candidate = aliased(Employee)
    profile_text = (
        select(Resume.profile_text)
        .where(Resume.employee_id == Employee.id)
        .order_by(Resume.created_at.desc(), Resume.id)
        .limit(1)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            PredictionMatch.similarity,
            PredictionMatch.matched_exit_reason,
            Employee.job_title,
            Employee.tenure_months,
            profile_text.label("profile_text"),
            left_through_form().label("through_form"),
        )
        .join(Prediction, Prediction.id == PredictionMatch.prediction_id)
        .join(Employee, Employee.id == PredictionMatch.matched_employee_id)
        .where(
            PredictionMatch.prediction_id == prediction_id,
            Prediction.employee_id.in_(select(candidate.id).where(candidate.tenant_id == tenant_id)),
            Employee.tenant_id == tenant_id,
        )
        .order_by(PredictionMatch.similarity.desc(), Employee.id)
    )
    return [
        {
            "job_title": row.job_title or profile_line(row.profile_text, "Position"),
            "department": profile_line(row.profile_text, "Department"),
            "experience": profile_line(row.profile_text, "Experience"),
            "education": profile_line(row.profile_text, "Education"),
            "tenure_months": row.tenure_months,
            "similarity": float(row.similarity),
            "exit_reason": row.matched_exit_reason,
            "through_form": row.through_form,
        }
        for row in rows
    ]


def summarize(people: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Plain facts behind the prediction, for the "why" lines of the page.

    Only counts what ``matched_people`` returned; the prediction itself is not
    recalculated here.
    """
    # The prediction leaves out people whose tenure is unknown, so does the summary.
    people = [person for person in people if person["tenure_months"] is not None]
    tenures = sorted(person["tenure_months"] for person in people)
    if not tenures:
        return None
    roles = Counter(
        (person["job_title"], person["department"]) for person in people if person["job_title"] or person["department"]
    )
    common_role = None
    if roles:
        # Most frequent first; the order of `people` (most similar first) breaks ties.
        (job_title, department), count = roles.most_common(1)[0]
        common_role = {"job_title": job_title, "department": department, "count": count}
    reasons = Counter(
        person["exit_reason"].strip() for person in people if person["exit_reason"] and person["exit_reason"].strip()
    )
    return {
        "count": len(tenures),
        "shortest": tenures[0],
        "longest": tenures[-1],
        "median": statistics.median(tenures),
        "early": sum(1 for months in tenures if months <= EARLY_EXIT_HORIZON_MONTHS),
        "common_role": common_role,
        "exit_reasons": [
            {"reason": reason, "count": count}
            for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
        ],
    }


async def add_vacancies(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    for vacancy_id, title, department in VACANCIES:
        await session.execute(
            insert(Vacancy)
            .values(id=vacancy_id, tenant_id=tenant_id, title=title, department=department)
            .on_conflict_do_nothing(index_elements=["id"])
        )
    await session.commit()


def passed_on(response: httpx.Response) -> Response:
    """Answer of the API, as it is."""
    return Response(response.content, response.status_code, media_type=response.headers.get("content-type"))


def create_app(
    *, database_url: str, secret: str, api_url: str, history_tenant: str, app_dir: Path = APP_DIR
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_async_engine(make_url(database_url).set(drivername="postgresql+asyncpg"), pool_pre_ping=True)
        async with httpx.AsyncClient(base_url=api_url, timeout=60) as api:
            async with AsyncSession(engine) as session:
                tenant_id = await prepare(session, history_tenant)
                await add_vacancies(session, tenant_id)
            app.state.demo = DemoState(api, lambda: AsyncSession(engine), secret, tenant_id)
            yield
        await engine.dispose()

    app = FastAPI(title="HitNquit demo page", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    # The page needs no sign-in, so a foreign site must not reach it through a
    # DNS name that points to 127.0.0.1.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.exception_handler(httpx.TransportError)
    async def api_is_down(_: Request, __: httpx.TransportError) -> JSONResponse:
        return JSONResponse({"error": {"code": "API_UNAVAILABLE"}}, status_code=502)

    @app.exception_handler(ExitNotPossible)
    async def exit_is_not_possible(_: Request, __: ExitNotPossible) -> JSONResponse:
        return JSONResponse({"error": {"code": "EXIT_NOT_POSSIBLE"}}, status_code=409)

    @app.get("/")
    async def page() -> FileResponse:
        built = app_dir / "index.html"
        return FileResponse(built if built.is_file() else PAGE, headers={"Cache-Control": "no-store"})

    @app.get("/classic")
    async def classic_page() -> FileResponse:
        return FileResponse(PAGE, headers={"Cache-Control": "no-store"})

    # File names of a build carry a hash of their content.
    app.mount("/assets", StaticFiles(directory=app_dir / "assets", check_dir=False), name="assets")

    @app.get("/demo/setup")
    async def setup(request: Request) -> dict[str, Any]:
        demo: DemoState = request.app.state.demo
        async with demo.sessions() as session:
            exited = await session.scalar(
                select(func.count())
                .select_from(Employee)
                .where(Employee.tenant_id == demo.history_tenant_id, Employee.status == "exited")
            )
            invented = await session.scalar(
                select(func.count())
                .select_from(ExitFeedback)
                .join(Employee, Employee.id == ExitFeedback.employee_id)
                .where(
                    Employee.tenant_id == demo.history_tenant_id,
                    ExitFeedback.source_dataset == INVENTED_REASONS_DATASET,
                )
            )
        return {
            "exited": exited,
            "invented_reasons": bool(invented),
            "vacancies": [
                {"id": str(vacancy_id), "title": title, "department": department}
                for vacancy_id, title, department in VACANCIES
            ],
            "samples": [
                {"file": sample.file, "label": sample.label, "vacancy_id": str(sample.vacancy_id)}
                for sample in SAMPLES
            ],
        }

    @app.get("/demo/samples/{name}")
    async def sample_file(name: str) -> FileResponse:
        path = sample_path(name)
        return FileResponse(path, media_type=MEDIA_TYPES[path.suffix], content_disposition_type="inline", filename=name)

    @app.post("/demo/uploads")
    async def upload(
        request: Request,
        vacancy_id: Annotated[uuid.UUID, Form()],
        company: Annotated[Company, Form()] = "history",
        sample: Annotated[str | None, Form()] = None,
        file: UploadFile | None = None,
    ) -> Response:
        demo: DemoState = request.app.state.demo
        if file is not None:
            content, suffix = await file.read(), ""
        elif sample:
            path = sample_path(sample)
            content, suffix = path.read_bytes(), path.suffix
        else:
            raise HTTPException(422, "Choose a sample or a file.")
        response = await demo.api.post(
            "/api/v1/resumes/upload",
            headers={**demo.headers(company), "Idempotency-Key": str(uuid.uuid4())},
            data={"vacancy_id": str(EMPTY_VACANCY_ID if company == "empty" else vacancy_id)},
            # The original name may hold the name of a person; the API does not need it.
            files={"file": ("resume" + suffix, content)},
        )
        return passed_on(response)

    @app.get("/demo/jobs/{job_id}")
    async def job_state(request: Request, job_id: uuid.UUID, company: Company = "history") -> Response:
        """The job, the profile as far as it is ready, the people behind the prediction and their summary."""
        demo: DemoState = request.app.state.demo
        headers = demo.headers(company)
        response = await demo.api.get(f"/api/v1/jobs/{job_id}", headers=headers)
        if response.status_code != 200:
            return passed_on(response)
        job = response.json()
        employee = await demo.api.get(f"/api/v1/employees/{job['employee_id']}", headers=headers)
        if employee.status_code != 200:
            return passed_on(employee)
        people: list[dict[str, Any]] = []
        if job["prediction"] is not None:
            async with demo.sessions() as session:
                people = await matched_people(
                    session, uuid.UUID(job["prediction"]["prediction_id"]), demo.tenant(company)
                )
        return JSONResponse({"job": job, "employee": employee.json(), "people": people, "summary": summarize(people)})

    @app.get("/demo/exits")
    async def exits(request: Request) -> dict[str, Any]:
        demo: DemoState = request.app.state.demo
        async with demo.sessions() as session:
            return {
                "employees": await current_employees(session, demo.history_tenant_id),
                "recorded": await recorded_exits(session, demo.history_tenant_id),
            }

    @app.get("/demo/history")
    async def exited_people(request: Request) -> dict[str, Any]:
        """Everyone who left, for the analytics tab. No names, no ids."""
        demo: DemoState = request.app.state.demo
        async with demo.sessions() as session:
            return {"people": await history(session, demo.history_tenant_id)}

    @app.post("/demo/exits", status_code=204)
    async def add_exit(request: Request, form: ExitForm) -> None:
        demo: DemoState = request.app.state.demo
        async with demo.sessions() as session:
            await record_exit(session, demo.history_tenant_id, form, today=date.today())
            await session.commit()

    @app.delete("/demo/exits/{employee_id}", status_code=204)
    async def remove_exit(request: Request, employee_id: uuid.UUID) -> None:
        demo: DemoState = request.app.state.demo
        async with demo.sessions() as session:
            await undo_exit(session, demo.history_tenant_id, employee_id)
            await session.commit()

    return app


def sample_path(name: str) -> Path:
    """Path of a listed sample; any other name is refused."""
    if name not in {sample.file for sample in SAMPLES}:
        raise HTTPException(404, "No such sample.")
    return DEFAULT_RESUMES_DIR / name


def settings_from_compose(values: dict[str, str | None]) -> dict[str, str]:
    """What a process on the host needs from the env file of the Compose stack."""
    found: dict[str, str] = {}
    if secret := values.get("AUTH_JWT_SECRET"):
        found["AUTH_JWT_SECRET"] = secret
    if url := values.get("DATABASE_URL"):
        # Inside Compose the database is `db:5432`; outside it is a published port.
        port = int(values.get("POSTGRES_PORT") or 5432)
        found["DATABASE_URL"] = make_url(url).set(host="localhost", port=port).render_as_string(hide_password=False)
    if tenant := values.get("SEED_TENANT_NAME"):
        found["SEED_TENANT_NAME"] = tenant
    return found


def demo_settings() -> dict[str, str]:
    """The environment, completed from the env file of the Compose stack."""
    return {**settings_from_compose(dotenv_values(COMPOSE_ENV)), **{k: v for k, v in os.environ.items() if v}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    args = parser.parse_args()

    settings = demo_settings()
    missing = [name for name in ("DATABASE_URL", "AUTH_JWT_SECRET") if not settings.get(name)]
    if missing:
        parser.error(f"{' and '.join(missing)} not set: export them or fill in {COMPOSE_ENV}")
    app = create_app(
        database_url=settings["DATABASE_URL"],
        secret=settings["AUTH_JWT_SECRET"],
        api_url=args.api_url,
        history_tenant=settings.get("SEED_TENANT_NAME", "Example organisation"),
    )
    print(f"Demo page: http://localhost:{args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
