"""The demo page server: what it serves without a stack and what it refuses."""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from scripts.demo_ui import (
    SAMPLES,
    VACANCIES,
    create_app,
    profile_line,
    sample_path,
    settings_from_compose,
    summarize,
)

SECRET = "demo-ui-test-key-that-must-not-reach-the-browser"


def client(host: str = "localhost") -> AsyncClient:
    # The transport does not run the lifespan, so nothing connects to a database.
    app = create_app(
        database_url="postgresql://unused@localhost/unused",
        secret=SECRET,
        api_url="http://localhost:1",
        history_tenant="unused",
    )
    return AsyncClient(transport=ASGITransport(app=app), base_url=f"http://{host}")


async def get(path: str, host: str = "localhost"):
    async with client(host) as http:
        return await http.get(path)


@pytest.mark.asyncio
async def test_page_is_served_without_the_signing_key() -> None:
    response = await get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert SECRET not in response.text


@pytest.mark.asyncio
async def test_foreign_host_name_is_refused() -> None:
    assert (await get("/", host="demo.example.com")).status_code == 400


@pytest.mark.asyncio
async def test_listed_samples_can_be_opened() -> None:
    for sample in SAMPLES:
        response = await get(f"/demo/samples/{sample.file}")
        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith("inline")


@pytest.mark.parametrize("name", ["r06_marketing.docx", "../../labels.json", "", "/etc/hosts"])
def test_unlisted_file_is_refused(name: str) -> None:
    with pytest.raises(HTTPException) as refused:
        sample_path(name)
    assert refused.value.status_code == 404


def test_every_sample_has_a_listed_vacancy() -> None:
    assert {sample.vacancy_id for sample in SAMPLES} <= {vacancy_id for vacancy_id, _, _ in VACANCIES}


def test_compose_settings_are_adapted_to_the_host() -> None:
    assert settings_from_compose(
        {
            "DATABASE_URL": "postgresql+asyncpg://postgres:p%40ss@db:5432/app_db",
            "POSTGRES_PORT": "5433",
            "AUTH_JWT_SECRET": "key",
            "SEED_TENANT_NAME": "Example organisation",
            "POSTGRES_PASSWORD": "p@ss",
        }
    ) == {
        "DATABASE_URL": "postgresql+asyncpg://postgres:p%40ss@localhost:5433/app_db",
        "AUTH_JWT_SECRET": "key",
        "SEED_TENANT_NAME": "Example organisation",
    }


def test_missing_compose_settings_are_left_out() -> None:
    assert settings_from_compose({"AUTH_JWT_SECRET": ""}) == {}


def test_profile_line() -> None:
    text = "Position: Sales Executive\nExperience: 5 years"
    assert profile_line(text, "Experience") == "5 years"
    assert profile_line(text, "Education") is None
    assert profile_line(None, "Position") is None


def person(tenure: int | None, title: str | None = "Sales Executive", department: str | None = "Sales",
           reason: str | None = None) -> dict:
    return {"job_title": title, "department": department, "tenure_months": tenure, "exit_reason": reason,
            "similarity": 0.8, "experience": None, "education": None}


def test_summary_counts_tenures_roles_and_reasons() -> None:
    summary = summarize(
        [
            person(6, reason="Better pay"),
            person(30, reason=" Relocation "),
            person(48, title="Sales Representative", reason="Better pay"),
            person(12, reason="  "),
            person(None),
        ]
    )
    assert summary == {
        "count": 4,
        "shortest": 6,
        "longest": 48,
        "median": 21,
        "early": 2,
        "common_role": {"job_title": "Sales Executive", "department": "Sales", "count": 3},
        "exit_reasons": [{"reason": "Better pay", "count": 2}, {"reason": "Relocation", "count": 1}],
    }


def test_summary_without_reasons_or_roles() -> None:
    summary = summarize([person(70, title=None, department=None), person(90, title=None, department=None)])
    assert summary is not None
    assert (summary["common_role"], summary["exit_reasons"], summary["early"]) == (None, [], 0)


def test_no_summary_without_tenures() -> None:
    assert summarize([]) is None
    assert summarize([person(None)]) is None
