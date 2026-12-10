"""Fixtures of the end-to-end suite: a running stack, its database, tokens.

The suite drives a real docker-compose stack (db, web, worker) through the
public API. See README.md in this directory for how to start one.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from app.core.security import create_access_token

GOLDEN_RESUMES = Path(__file__).resolve().parents[1] / "tests" / "golden" / "resumes"
TERMINAL_STATUSES = {"completed", "failed"}


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        pytest.exit(f"{name} is not set; see backend/e2e/README.md", returncode=2)
    return value


@dataclass
class Stack:
    """The running system, as a client and an operator see it."""

    client: httpx.Client
    engine: Engine
    secret: str
    compose: list[str] | None

    # -- access ------------------------------------------------------------
    def headers(self, tenant_id: uuid.UUID, role: str = "hr_manager") -> dict[str, str]:
        token = create_access_token(
            secret=self.secret,
            subject="e2e",
            tenant_id=tenant_id,
            role=role,
            expires_in=timedelta(minutes=30),
        )
        return {"Authorization": f"Bearer {token}"}

    # -- data that has no API ------------------------------------------------
    def scalar(self, sql: str, **parameters: object) -> object:
        with self.engine.begin() as connection:
            return connection.execute(text(sql), parameters).scalar()

    def execute(self, sql: str, **parameters: object) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(sql), parameters)

    def new_tenant(self) -> uuid.UUID:
        tenant_id = uuid.uuid4()
        self.execute("INSERT INTO tenants (id, name) VALUES (:id, :name)", id=tenant_id, name=f"e2e {tenant_id}")
        return tenant_id

    def new_vacancy(self, tenant_id: uuid.UUID, title: str = "Sales Executive", department: str = "Sales") -> uuid.UUID:
        vacancy_id = uuid.uuid4()
        self.execute(
            "INSERT INTO vacancies (id, tenant_id, title, department) VALUES (:id, :tenant, :title, :department)",
            id=vacancy_id, tenant=tenant_id, title=title, department=department,
        )
        return vacancy_id

    def counts(self, tenant_id: uuid.UUID) -> dict[str, int]:
        """Rows of the tenant in every table the flow writes to."""
        queries = {
            "employees": "SELECT count(*) FROM employees WHERE tenant_id = :t AND status = 'candidate'",
            "resumes": "SELECT count(*) FROM resumes r JOIN employees e ON e.id = r.employee_id "
                       "WHERE e.tenant_id = :t AND r.storage_key IS NOT NULL",
            "jobs": "SELECT count(*) FROM jobs WHERE tenant_id = :t",
            "predictions": "SELECT count(*) FROM predictions p JOIN employees e ON e.id = p.employee_id "
                           "WHERE e.tenant_id = :t",
        }
        return {name: int(self.scalar(sql, t=tenant_id)) for name, sql in queries.items()}

    # -- the flow ------------------------------------------------------------
    def upload(
        self,
        tenant_id: uuid.UUID,
        vacancy_id: uuid.UUID,
        path: Path,
        *,
        key: str | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        headers = self.headers(tenant_id)
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.client.post(
            "/api/v1/resumes/upload",
            headers=headers,
            data={"vacancy_id": str(vacancy_id)},
            # The stored name must never matter; send one that would be personal.
            files={"file": ("Jane Doe CV" + path.suffix, path.read_bytes() if content is None else content)},
        )

    def job(self, tenant_id: uuid.UUID, job_id: str) -> dict:
        response = self.client.get(f"/api/v1/jobs/{job_id}", headers=self.headers(tenant_id, "viewer"))
        assert response.status_code == 200, response.text
        return response.json()

    def wait_for_job(self, tenant_id: uuid.UUID, job_id: str, *, timeout: float = 90.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            job = self.job(tenant_id, job_id)
            if job["status"] in TERMINAL_STATUSES:
                return job
            if time.monotonic() > deadline:
                raise AssertionError(f"job {job_id} is still {job['status']} after {timeout:.0f} s")
            time.sleep(0.2)

    # -- operating the stack ---------------------------------------------------
    def compose_run(self, *arguments: str) -> None:
        assert self.compose is not None
        subprocess.run([*self.compose, *arguments], check=True, capture_output=True, timeout=180)


@pytest.fixture(scope="session")
def stack() -> Iterator[Stack]:
    base_url = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
    database_url = make_url(_required("E2E_DATABASE_URL")).set(drivername="postgresql+psycopg2")
    compose = shlex.split(os.environ["E2E_COMPOSE"]) if os.environ.get("E2E_COMPOSE", "").strip() else None

    engine = create_engine(database_url)
    with httpx.Client(base_url=base_url, timeout=60) as client:
        try:
            health = client.get("/health")
        except httpx.HTTPError as exc:
            pytest.exit(f"the stack does not answer at {base_url}: {exc}", returncode=2)
        if health.status_code != 200:
            pytest.exit(f"{base_url}/health answered {health.status_code}", returncode=2)
        yield Stack(client=client, engine=engine, secret=_required("AUTH_JWT_SECRET"), compose=compose)
    engine.dispose()


@pytest.fixture(scope="session")
def history_tenant(stack: Stack) -> uuid.UUID:
    """The tenant the seed filled with the real HR datasets."""
    name = os.environ.get("E2E_HISTORY_TENANT", "Example organisation")
    tenant_id = stack.scalar("SELECT id FROM tenants WHERE name = :name ORDER BY created_at LIMIT 1", name=name)
    if tenant_id is None:
        pytest.exit(f"tenant {name!r} is not in the database; run the seed first (backend/e2e/README.md)", returncode=2)
    return uuid.UUID(str(tenant_id))


@pytest.fixture(scope="session")
def history_vacancy(stack: Stack, history_tenant: uuid.UUID) -> uuid.UUID:
    return stack.new_vacancy(history_tenant)


@pytest.fixture
def empty_tenant(stack: Stack) -> uuid.UUID:
    """A new organisation with a vacancy and no history at all."""
    return stack.new_tenant()


@pytest.fixture(scope="session")
def golden() -> Callable[[str], Path]:
    def find(relative: str) -> Path:
        path = GOLDEN_RESUMES / relative
        assert path.is_file(), f"golden document {relative} is missing"
        return path

    return find
