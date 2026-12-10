"""Reproducible end-to-end demo of the Model 2 prototype (EP-01, ticket 06).

The script prepares a small, fixed dataset for two organisations, calls the
running HTTP API and checks the agreed contract:

1. completed prediction with enough history (organisation A);
2. insufficient_data without invented metrics (organisation B);
3. tenant isolation (a more similar profile of B never reaches A; a token of
   one organisation gets 404 for every record of the other);
4. persisted, immutable prediction history with supporting matches;
5. the shared validation error envelope;
6. access control (no token: 401; a read-only role may not create: 403).

Expected metrics are recalculated independently from the documented formulas
(docs/model2/CONTRACT.md), not taken from the service code.

Usage (from ``backend/``, with the API running on port 8000)::

    python -m scripts.demo_model2 \
        --database-url postgresql+asyncpg://postgres:postgres@localhost:5432/app_db \
        --report ../docs/model2/demo_run.md

The script signs its own short-lived access tokens, so ``AUTH_JWT_SECRET``
must have the value the API was started with (environment or ``backend/.env``).

The dataset uses stable IDs and is upserted, so the script can be rerun. Each
run adds new prediction records, as the history is append-only by design.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.models import Employee, ExitFeedback, Prediction, PredictionMatch, Resume, Tenant, Vacancy
from app.schemas.errors import ErrorResponse
from app.schemas.prediction import (
    EMBEDDING_DIMENSION,
    Model2PredictionResponse,
)
from app.schemas.prediction_examples import (
    DEMO_CANDIDATE_A_EMPLOYEE_ID,
    DEMO_CANDIDATE_B_EMPLOYEE_ID,
    DEMO_TENANT_A_ID,
    DEMO_TENANT_A_NAME,
    DEMO_TENANT_B_ID,
    DEMO_TENANT_B_NAME,
    DEMO_VACANCY_A1_ID,
    DEMO_VACANCY_A2_ID,
    DEMO_VACANCY_B1_ID,
    demo_uuid,
)

DATASET = "demo-model2"
FEEDBACK_SUBMITTED_AT = datetime(2025, 1, 1, tzinfo=timezone.utc)
PREDICTION_PATH = "/api/v1/predictions/test-model2"
TOKEN_LIFETIME = timedelta(minutes=10)

# (id, tenant, title). A vacancy belongs to one organisation.
VACANCIES: tuple[tuple[uuid.UUID, uuid.UUID, str], ...] = (
    (DEMO_VACANCY_A1_ID, DEMO_TENANT_A_ID, "Demo vacancy A-1"),
    (DEMO_VACANCY_A2_ID, DEMO_TENANT_A_ID, "Demo vacancy A-2"),
    (DEMO_VACANCY_B1_ID, DEMO_TENANT_B_ID, "Demo vacancy B-1"),
)

# Contract constants as documented in docs/model2/CONTRACT.md. They are
# repeated here on purpose: the demo checks the documentation, not the code.
MINIMUM_NEIGHBORS = 3
NEIGHBOR_LIMIT = 10
EVIDENCE_MATCHES = 5
EARLY_EXIT_MONTHS = 12
MODEL_VERSION = "weighted-neighbors-v2"
TOLERANCE = 1e-4


@dataclass(frozen=True)
class DemoProfile:
    tenant: str  # "a" or "b"
    number: int  # 0 is the candidate
    components: dict[int, float]
    tenure_months: int | None
    exit_reason: str | None
    note: str
    status: str = "exited"

    @property
    def employee_id(self) -> uuid.UUID:
        return demo_uuid(f"{self.tenant}1{self.number:02d}")

    @property
    def resume_id(self) -> uuid.UUID:
        return demo_uuid(f"{self.tenant}2{self.number:02d}")

    @property
    def feedback_id(self) -> uuid.UUID:
        return demo_uuid(f"{self.tenant}3{self.number:02d}")

    @property
    def tenant_id(self) -> uuid.UUID:
        return DEMO_TENANT_A_ID if self.tenant == "a" else DEMO_TENANT_B_ID

    @property
    def embedding(self) -> list[float]:
        vector = [0.0] * EMBEDDING_DIMENSION
        for index, value in self.components.items():
            vector[index] = value
        return vector

    @property
    def label(self) -> str:
        return f"{self.tenant.upper()}-{self.number:02d}"


PROFILES: tuple[DemoProfile, ...] = (
    DemoProfile("a", 0, {0: 1.0}, None, None, "candidate of organisation A", status="candidate"),
    DemoProfile("a", 1, {0: 0.96, 1: 0.28}, 6, "relocation", "left early"),
    DemoProfile("a", 2, {0: 12 / 13, 2: 5 / 13}, 8, "relocation", "left early"),
    DemoProfile("a", 3, {0: 0.8, 3: 0.6}, 30, "management", "long tenure"),
    DemoProfile("a", 4, {0: 21 / 29, 4: 20 / 29}, 40, "career_growth", "long tenure"),
    DemoProfile("a", 5, {0: 0.6, 5: 0.8}, 18, "compensation", "medium tenure"),
    DemoProfile("a", 6, {0: 8 / 17, 6: 15 / 17}, 4, "relocation", "6th match: metrics only, not in top 5"),
    DemoProfile(
        "a", 7, {0: 0.99, 7: math.sqrt(1 - 0.99**2)}, 12, None,
        "very similar but still employed: not eligible",
        status="active",
    ),
    DemoProfile("b", 0, {0: 1.0}, None, None, "candidate of organisation B", status="candidate"),
    DemoProfile(
        "b", 1, {0: 1.0}, 3, "team_conflict",
        "identical to A's candidate (similarity 1.0): must never reach A",
    ),
    DemoProfile("b", 2, {0: 0.96, 8: 0.28}, 5, "team_conflict", "left early"),
)

PROFILE_BY_EMPLOYEE = {profile.employee_id: profile for profile in PROFILES}
CANDIDATE_A = PROFILE_BY_EMPLOYEE[DEMO_CANDIDATE_A_EMPLOYEE_ID]
CANDIDATE_B = PROFILE_BY_EMPLOYEE[DEMO_CANDIDATE_B_EMPLOYEE_ID]
B_TWIN = PROFILE_BY_EMPLOYEE[demo_uuid("b101")]
A_NOT_ELIGIBLE = PROFILE_BY_EMPLOYEE[demo_uuid("a107")]


# --------------------------------------------------------------------------
# Independent reference calculation (docs/model2/CONTRACT.md, section 3)
# --------------------------------------------------------------------------

def cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm


def reference_prediction(candidate: DemoProfile) -> dict[str, Any]:
    eligible = []
    for profile in PROFILES:
        if profile.tenant != candidate.tenant or profile is candidate:
            continue
        if profile.status != "exited" or profile.tenure_months is None or profile.tenure_months < 0:
            continue
        similarity = cosine(candidate.embedding, profile.embedding)
        if similarity > 0:
            eligible.append((similarity, profile))
    eligible.sort(key=lambda item: (-item[0], str(item[1].employee_id)))
    neighbors = eligible[:NEIGHBOR_LIMIT]
    top = neighbors[:EVIDENCE_MATCHES]
    result: dict[str, Any] = {
        "neighbors": [(profile.employee_id, similarity) for similarity, profile in neighbors],
        "evidence_ids": [profile.employee_id for _, profile in top],
    }
    if len(neighbors) < MINIMUM_NEIGHBORS:
        result.update(status="insufficient_data")
        return result

    total = sum(similarity for similarity, _ in neighbors)
    tenure = sum(similarity * p.tenure_months for similarity, p in neighbors) / total
    risk = sum(
        similarity for similarity, p in neighbors if p.tenure_months <= EARLY_EXIT_MONTHS
    ) / total
    # Explanation, from the top matches only. Each of them votes with its
    # similarity on the outcome (left within the horizon, or later) and, when
    # it has an exit reason, for that reason.
    weights: dict[str, float] = {}
    first_rank: dict[str, int] = {}
    early = later = 0.0
    for rank, (similarity, profile) in enumerate(top):
        if profile.exit_reason:
            weights[profile.exit_reason] = weights.get(profile.exit_reason, 0.0) + similarity
            first_rank.setdefault(profile.exit_reason, rank)
        if profile.tenure_months <= EARLY_EXIT_MONTHS:
            early += similarity
        else:
            later += similarity
    likely = (
        min(weights, key=lambda reason: (-weights[reason], first_rank[reason], reason))
        if weights
        else None
    )
    top_total = sum(similarity for similarity, _ in top)
    closeness = top_total / len(top)
    agreement = (max(early, later) + weights.get(likely, 0.0)) / (early + later + sum(weights.values()))
    confidence = closeness * agreement
    result.update(
        status="completed",
        predicted_tenure=round(tenure, 2),
        risk_score=round(risk, 4),
        likely_reason=likely,
        confidence=round(confidence, 4),
    )
    return result


# --------------------------------------------------------------------------
# Check bookkeeping and report
# --------------------------------------------------------------------------

@dataclass
class Check:
    scenario: str
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Callers:
    """Authorization headers of the people the demo acts as."""

    org_a: dict[str, str]
    org_b: dict[str, str]
    org_a_viewer: dict[str, str]

    @classmethod
    def issue(cls, secret: str) -> Callers:
        def headers(tenant_id: uuid.UUID, role: str) -> dict[str, str]:
            token = create_access_token(
                secret=secret,
                subject=f"demo-{role}",
                tenant_id=tenant_id,
                role=role,
                expires_in=TOKEN_LIFETIME,
            )
            return {"Authorization": f"Bearer {token}"}

        return cls(
            org_a=headers(DEMO_TENANT_A_ID, "hr_manager"),
            org_b=headers(DEMO_TENANT_B_ID, "hr_manager"),
            org_a_viewer=headers(DEMO_TENANT_A_ID, "viewer"),
        )


@dataclass
class DemoRun:
    checks: list[Check] = field(default_factory=list)
    sections: list[tuple[str, list[str]]] = field(default_factory=list)
    environment: dict[str, str] = field(default_factory=dict)

    def check(self, scenario: str, name: str, passed: bool, detail: Any = "") -> bool:
        self.checks.append(Check(scenario, name, bool(passed), str(detail)))
        mark = "PASS" if passed else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        return bool(passed)

    def section(self, title: str, *lines: str) -> None:
        self.sections.append((title, list(lines)))

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


def _short_request(payload: dict[str, Any]) -> dict[str, Any]:
    shown = dict(payload)
    vector = shown.get("candidate_embedding")
    if isinstance(vector, list) and len(vector) > 4:
        nonzero = {i: v for i, v in enumerate(vector) if v != 0}
        shown["candidate_embedding"] = f"<{len(vector)} values, non-zero: {nonzero}>"
    return shown


def _json_block(value: Any) -> str:
    return "```json\n" + json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n```"


def _close(actual: float | None, expected: float, tolerance: float = TOLERANCE) -> bool:
    return actual is not None and abs(actual - expected) <= tolerance


def _label(employee_id: Any) -> str:
    profile = PROFILE_BY_EMPLOYEE.get(uuid.UUID(str(employee_id)))
    return profile.label if profile else str(employee_id)


# --------------------------------------------------------------------------
# Dataset
# --------------------------------------------------------------------------

async def seed(session: AsyncSession) -> None:
    for tenant_id, name in (
        (DEMO_TENANT_A_ID, DEMO_TENANT_A_NAME),
        (DEMO_TENANT_B_ID, DEMO_TENANT_B_NAME),
    ):
        statement = insert(Tenant).values(id=tenant_id, name=name)
        await session.execute(
            statement.on_conflict_do_update(index_elements=["id"], set_={"name": name})
        )

    for vacancy_id, tenant_id, title in VACANCIES:
        vacancy = {"id": vacancy_id, "tenant_id": tenant_id, "title": title}
        statement = insert(Vacancy).values(**vacancy)
        await session.execute(
            statement.on_conflict_do_update(index_elements=["id"], set_=vacancy)
        )

    for profile in PROFILES:
        employee = {
            "id": profile.employee_id,
            "tenant_id": profile.tenant_id,
            "status": profile.status,
            "source_dataset": DATASET,
            "source_record_id": profile.label,
            "job_title": "Demo profile",
            "tenure_months": profile.tenure_months,
        }
        statement = insert(Employee).values(**employee)
        await session.execute(
            statement.on_conflict_do_update(index_elements=["id"], set_=employee)
        )
        resume = {
            "id": profile.resume_id,
            "employee_id": profile.employee_id,
            "embedding": profile.embedding,
            "profile_text": f"Demo profile {profile.label}: {profile.note}",
            "parser_version": DATASET,
            "embedding_model": "demo-sparse-384",
        }
        statement = insert(Resume).values(**resume)
        await session.execute(
            statement.on_conflict_do_update(index_elements=["id"], set_=resume)
        )
        if profile.exit_reason:
            feedback = {
                "id": profile.feedback_id,
                "employee_id": profile.employee_id,
                "exit_reason": profile.exit_reason,
                "source_dataset": DATASET,
                "source_record_id": profile.label,
                "submitted_at": FEEDBACK_SUBMITTED_AT,
            }
            statement = insert(ExitFeedback).values(**feedback)
            await session.execute(
                statement.on_conflict_do_update(index_elements=["id"], set_=feedback)
            )
    await session.commit()


def dataset_table() -> list[str]:
    rows = [
        "| Профіль | Організація | Схожість до кандидата своєї організації | Стаж, міс. "
        "| Причина звільнення | Роль у демо |",
        "|---|---|---:|---:|---|---|",
    ]
    for profile in PROFILES:
        candidate = CANDIDATE_A if profile.tenant == "a" else CANDIDATE_B
        similarity = "—" if profile is candidate else f"{cosine(candidate.embedding, profile.embedding):.4f}"
        rows.append(
            f"| {profile.label} (`{profile.employee_id}`) | {profile.tenant.upper()} | {similarity} | "
            f"{'—' if profile.tenure_months is None else profile.tenure_months} | "
            f"{profile.exit_reason or '—'} | {profile.note} |"
        )
    rows.append("")
    rows.append(
        f"Профіль {B_TWIN.label} має схожість "
        f"{cosine(CANDIDATE_A.embedding, B_TWIN.embedding):.4f} до кандидата A: він "
        "схожіший за будь-який профіль організації A."
    )
    return rows


# --------------------------------------------------------------------------
# Scenarios
# --------------------------------------------------------------------------

def _payload(candidate: DemoProfile, vacancy_id: uuid.UUID) -> dict[str, Any]:
    """Request body. The organisation is not in it: it comes from the token."""
    return {
        "employee_id": str(candidate.employee_id),
        "resume_id": str(candidate.resume_id),
        "vacancy_id": str(vacancy_id),
        "candidate_embedding": candidate.embedding,
    }


async def _prediction_count(session: AsyncSession, employee_id: uuid.UUID) -> int:
    return await session.scalar(
        select(func.count()).select_from(Prediction).where(Prediction.employee_id == employee_id)
    )


async def _stored_prediction(session: AsyncSession, prediction_id: uuid.UUID) -> dict[str, Any]:
    prediction = await session.get(Prediction, prediction_id, populate_existing=True)
    matches = (
        await session.scalars(
            select(PredictionMatch)
            .where(PredictionMatch.prediction_id == prediction_id)
            .order_by(PredictionMatch.similarity.desc(), PredictionMatch.matched_employee_id)
        )
    ).all()
    return {
        "vacancy_id": prediction.vacancy_id,
        "predicted_tenure": prediction.predicted_tenure,
        "risk_score": prediction.risk_score,
        "confidence": prediction.confidence,
        "likely_reason": prediction.likely_reason,
        "model_version": prediction.model_version,
        "evidence": prediction.evidence,
        "created_at": prediction.created_at,
        "matches": [
            (match.matched_employee_id, match.similarity, match.matched_exit_reason)
            for match in matches
        ],
    }


async def scenario_completed(
    run: DemoRun,
    client: httpx.AsyncClient,
    callers: Callers,
) -> Model2PredictionResponse | None:
    title = "1. Достатньо даних → completed"
    print(f"\n{title}")
    expected = reference_prediction(CANDIDATE_A)
    payload = _payload(CANDIDATE_A, DEMO_VACANCY_A1_ID)
    response = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_a)
    run.check(title, "HTTP 200", response.status_code == 200, response.status_code)
    if response.status_code != 200:
        run.section(title, _json_block(response.json()))
        return None
    result = Model2PredictionResponse.model_validate(response.json())
    evidence = result.evidence.model_dump(mode="json")
    run.check(title, "Відповідь відповідає схемі Model2PredictionResponse", True)
    run.check(title, "status = completed", result.status == "completed", result.status)
    run.check(title, "prediction_id повернуто", result.prediction_id is not None, result.prediction_id)
    run.check(
        title,
        f"predicted_tenure = {expected['predicted_tenure']} міс. (еталонний розрахунок)",
        _close(result.predicted_tenure, expected["predicted_tenure"], 0.01),
        result.predicted_tenure,
    )
    run.check(
        title,
        f"risk_score = {expected['risk_score']} (еталонний розрахунок)",
        _close(result.risk_score, expected["risk_score"]),
        result.risk_score,
    )
    run.check(
        title,
        f"likely_reason = {expected['likely_reason']}",
        result.likely_reason == expected["likely_reason"],
        result.likely_reason,
    )
    run.check(
        title,
        f"confidence = {expected['confidence']} (еталонний розрахунок)",
        _close(result.confidence, expected["confidence"]),
        result.confidence,
    )
    neighbor_ids = [uuid.UUID(n["employee_id"]) for n in evidence["neighbors"]]
    run.check(
        title,
        f"evidence.neighbors — топ-{EVIDENCE_MATCHES} у порядку спадання схожості",
        neighbor_ids == expected["evidence_ids"],
        ", ".join(_label(i) for i in neighbor_ids),
    )
    run.check(
        title,
        "evidence: schema_version, vacancy_id, model_version",
        evidence.get("schema_version") == "prediction-evidence-v1"
        and evidence.get("vacancy_id") == str(DEMO_VACANCY_A1_ID)
        and evidence.get("model_version") == MODEL_VERSION,
        {k: evidence.get(k) for k in ("schema_version", "vacancy_id", "model_version")},
    )
    run.check(
        title,
        "Профіль чинного працівника (A-07) не використано, хоч він дуже схожий",
        A_NOT_ELIGIBLE.employee_id not in neighbor_ids,
    )
    run.section(
        title,
        "Запит (токен організації A, роль hr_manager):",
        _json_block(_short_request(payload)),
        "Відповідь API:",
        _json_block(response.json()),
    )
    return result


async def scenario_insufficient(
    run: DemoRun,
    client: httpx.AsyncClient,
    callers: Callers,
) -> Model2PredictionResponse | None:
    title = "2. Замало даних → insufficient_data"
    print(f"\n{title}")
    expected = reference_prediction(CANDIDATE_B)
    payload = _payload(CANDIDATE_B, DEMO_VACANCY_B1_ID)
    response = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_b)
    run.check(title, "HTTP 200", response.status_code == 200, response.status_code)
    if response.status_code != 200:
        run.section(title, _json_block(response.json()))
        return None
    result = Model2PredictionResponse.model_validate(response.json())
    evidence = result.evidence.model_dump(mode="json")
    run.check(title, "status = insufficient_data", result.status == "insufficient_data", result.status)
    run.check(
        title,
        "Усі метрики null (нічого не вигадано)",
        all(
            value is None
            for value in (result.predicted_tenure, result.risk_score, result.likely_reason, result.confidence)
        ),
    )
    run.check(
        title,
        "evidence не містить метрик",
        not {"predicted_tenure", "risk_score", "likely_reason", "confidence"} & set(evidence),
        sorted(evidence),
    )
    neighbor_ids = [uuid.UUID(n["employee_id"]) for n in evidence["neighbors"]]
    run.check(
        title,
        f"evidence.neighbors показує знайдені профілі ({len(expected['evidence_ids'])} < N={MINIMUM_NEIGHBORS})",
        neighbor_ids == expected["evidence_ids"],
        ", ".join(_label(i) for i in neighbor_ids),
    )
    run.section(
        title,
        "Запит (токен організації B, роль hr_manager):",
        _json_block(_short_request(payload)),
        "Відповідь API:",
        _json_block(response.json()),
    )
    return result


def _with_broken_signature(headers: dict[str, str]) -> dict[str, str]:
    """The same token with the first character of its signature changed."""
    token, signature = headers["Authorization"].rsplit(".", 1)
    changed = ("B" if signature[0] == "A" else "A") + signature[1:]
    return {"Authorization": f"{token}.{changed}"}


def _error_of(response: httpx.Response) -> dict[str, Any]:
    body = response.json()
    return body.get("error", {}) if isinstance(body, dict) else {}


def _same_error(left: httpx.Response, right: httpx.Response) -> bool:
    """Two error answers differ only in the request id."""

    def comparable(response: httpx.Response) -> tuple[int, dict[str, Any]]:
        error = dict(_error_of(response))
        error.pop("request_id", None)
        return response.status_code, error

    return comparable(left) == comparable(right)


async def scenario_isolation(
    run: DemoRun,
    client: httpx.AsyncClient,
    session: AsyncSession,
    callers: Callers,
    completed: Model2PredictionResponse | None,
) -> None:
    title = "3. Ізоляція організацій"
    print(f"\n{title}")
    twin_similarity = cosine(CANDIDATE_A.embedding, B_TWIN.embedding)
    if completed is not None:
        neighbor_ids = {n.employee_id for n in completed.evidence.neighbors}
        run.check(
            title,
            f"Профіль B-01 (схожість {twin_similarity:.4f} до кандидата A) відсутній у прогнозі A",
            B_TWIN.employee_id not in neighbor_ids,
        )
        stored = await _stored_prediction(session, completed.prediction_id)
        tenants = set(
            (
                await session.scalars(
                    select(Employee.tenant_id).where(
                        Employee.id.in_([m[0] for m in stored["matches"]])
                    )
                )
            ).all()
        )
        run.check(
            title,
            "Усі збережені збіги прогнозу A належать організації A",
            tenants == {DEMO_TENANT_A_ID},
            f"{len(stored['matches'])} збігів",
        )

    before = await _prediction_count(session, CANDIDATE_A.employee_id)
    payload = _payload(CANDIDATE_A, DEMO_VACANCY_B1_ID)
    response = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_b)
    unknown = await client.post(
        PREDICTION_PATH,
        json={**payload, "employee_id": str(uuid.uuid4())},
        headers=callers.org_b,
    )
    run.check(
        title,
        "POST з токеном організації B і кандидатом A → 404 NOT_FOUND",
        response.status_code == 404 and _error_of(response).get("code") == "NOT_FOUND",
        f"{response.status_code} {_error_of(response).get('message')}",
    )
    run.check(
        title,
        "Відповідь та сама, що й для кандидата, якого не існує (наявність запису не розкрито)",
        _same_error(response, unknown),
        unknown.status_code,
    )
    foreign_vacancy = await client.post(
        PREDICTION_PATH,
        json=_payload(CANDIDATE_A, DEMO_VACANCY_B1_ID),
        headers=callers.org_a,
    )
    run.check(
        title,
        "POST з токеном організації A і вакансією організації B → 404 NOT_FOUND",
        foreign_vacancy.status_code == 404 and _error_of(foreign_vacancy).get("code") == "NOT_FOUND",
        f"{foreign_vacancy.status_code} {_error_of(foreign_vacancy).get('message')}",
    )
    tenant_in_body = await client.post(
        PREDICTION_PATH,
        json={**_payload(CANDIDATE_A, DEMO_VACANCY_A1_ID), "tenant_id": str(DEMO_TENANT_A_ID)},
        headers=callers.org_a,
    )
    run.check(
        title,
        "tenant_id у тілі запиту не приймається → 422 VALIDATION_ERROR",
        tenant_in_body.status_code == 422 and _error_of(tenant_in_body).get("code") == "VALIDATION_ERROR",
        tenant_in_body.status_code,
    )
    after = await _prediction_count(session, CANDIDATE_A.employee_id)
    run.check(title, "Відхилені запити нічого не зберегли", after == before, f"{before} → {after}")
    run.section(
        title,
        "Запит з токеном організації B про кандидата організації A:",
        _json_block(_short_request(payload)),
        "Відповідь API:",
        _json_block(response.json()),
    )

    if completed is not None:
        url = f"/api/v1/predictions/{completed.prediction_id}"
        foreign = await client.get(url, headers=callers.org_b)
        run.check(
            title,
            "GET прогнозу A з токеном організації B → 404 NOT_FOUND",
            foreign.status_code == 404 and _error_of(foreign).get("code") == "NOT_FOUND",
            foreign.status_code,
        )
        own = await client.get(url, headers=callers.org_a)
        run.check(
            title,
            "GET того ж прогнозу з токеном організації A → 200, відповідь та сама, що у POST",
            own.status_code == 200
            and Model2PredictionResponse.model_validate(own.json()) == completed,
            own.status_code,
        )
        run.section(title, f"GET {url} з токеном організації B:", _json_block(foreign.json()))


async def scenario_history(
    run: DemoRun,
    client: httpx.AsyncClient,
    session: AsyncSession,
    callers: Callers,
    completed: Model2PredictionResponse | None,
    insufficient: Model2PredictionResponse | None,
) -> None:
    title = "4. Історія прогнозів і підтверджувальні збіги"
    print(f"\n{title}")
    expected = reference_prediction(CANDIDATE_A)
    if completed is None:
        run.check(title, "Потрібен прогноз зі сценарію 1", False)
        return

    first_before = await _stored_prediction(session, completed.prediction_id)
    count_before = await _prediction_count(session, CANDIDATE_A.employee_id)
    payload = _payload(CANDIDATE_A, DEMO_VACANCY_A2_ID)
    response = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_a)
    run.check(title, "Повторний POST (інша вакансія) → HTTP 200", response.status_code == 200, response.status_code)
    if response.status_code != 200:
        return
    second = Model2PredictionResponse.model_validate(response.json())
    count_after = await _prediction_count(session, CANDIDATE_A.employee_id)
    run.check(
        title,
        "Створено новий запис, а не перезаписано старий",
        second.prediction_id != completed.prediction_id and count_after == count_before + 1,
        f"записів для кандидата A: {count_before} → {count_after}",
    )
    first_after = await _stored_prediction(session, completed.prediction_id)
    run.check(
        title,
        "Перший прогноз і його збіги не змінились",
        first_after == first_before,
    )

    stored = await _stored_prediction(session, second.prediction_id)
    run.check(
        title,
        "Кожен прогноз зберігає свою вакансію (predictions.vacancy_id)",
        first_after["vacancy_id"] == DEMO_VACANCY_A1_ID and stored["vacancy_id"] == DEMO_VACANCY_A2_ID,
        f"{first_after['vacancy_id']}, {stored['vacancy_id']}",
    )
    expected_matches = [(employee_id, round(similarity, 4)) for employee_id, similarity in expected["neighbors"]]
    actual_matches = [(employee_id, float(similarity)) for employee_id, similarity, _ in stored["matches"]]
    run.check(
        title,
        f"prediction_matches: {len(expected_matches)} збігів (усі придатні, ≤ K={NEIGHBOR_LIMIT}) з еталонною схожістю",
        len(actual_matches) == len(expected_matches)
        and all(
            a_id == e_id and abs(a_sim - e_sim) <= TOLERANCE
            for (a_id, a_sim), (e_id, e_sim) in zip(actual_matches, expected_matches, strict=True)
        ),
        ", ".join(f"{_label(i)}={s:.4f}" for i, s in actual_matches),
    )
    run.check(
        title,
        "Причини виходу у збігах збігаються з exit feedback",
        all(
            reason == PROFILE_BY_EMPLOYEE[employee_id].exit_reason
            for employee_id, _, reason in stored["matches"]
        ),
    )
    run.check(
        title,
        "Збережені метрики дорівнюють відповіді API",
        float(stored["predicted_tenure"]) == second.predicted_tenure
        and float(stored["risk_score"]) == second.risk_score
        and float(stored["confidence"]) == second.confidence
        and stored["likely_reason"] == second.likely_reason
        and stored["model_version"] == MODEL_VERSION,
    )

    if insufficient is not None:
        stored_b = await _stored_prediction(session, insufficient.prediction_id)
        run.check(
            title,
            "insufficient_data теж збережено: метрики NULL, 2 збіги",
            stored_b["predicted_tenure"] is None
            and stored_b["risk_score"] is None
            and stored_b["confidence"] is None
            and len(stored_b["matches"]) == 2,
            f"{len(stored_b['matches'])} збіги",
        )

    history = (
        await session.execute(
            text(
                """
                SELECT prediction_id, created_at, predicted_tenure, risk_score,
                       confidence, likely_reason, count(matched_employee_id) AS matches
                FROM prediction_results
                WHERE candidate_employee_id = :employee_id
                GROUP BY prediction_id, created_at, predicted_tenure, risk_score,
                         confidence, likely_reason
                ORDER BY created_at DESC, prediction_id
                LIMIT 5
                """
            ),
            {"employee_id": CANDIDATE_A.employee_id},
        )
    ).all()
    lines = [
        "| prediction_id | created_at (UTC) | predicted_tenure | risk_score | confidence | likely_reason | збігів |",
        "|---|---|---:|---:|---:|---|---:|",
    ]
    for row in history:
        lines.append(
            f"| `{row.prediction_id}` | {row.created_at.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} | "
            f"{row.predicted_tenure} | {row.risk_score} | {row.confidence} | {row.likely_reason} | {row.matches} |"
        )
    match_lines = [
        "| Ранг | Профіль | similarity | matched_exit_reason |",
        "|---:|---|---:|---|",
    ]
    for rank, (employee_id, similarity, reason) in enumerate(stored["matches"], start=1):
        match_lines.append(f"| {rank} | {_label(employee_id)} (`{employee_id}`) | {similarity} | {reason} |")
    run.section(
        title,
        f"Останні записи `prediction_results` для кандидата A (`{CANDIDATE_A.employee_id}`):",
        "\n".join(lines),
        f"Збережені збіги прогнозу `{second.prediction_id}`:",
        "\n".join(match_lines),
    )


async def scenario_validation(
    run: DemoRun,
    client: httpx.AsyncClient,
    session: AsyncSession,
    callers: Callers,
) -> None:
    title = "5. Помилка валідації"
    print(f"\n{title}")
    before = await _prediction_count(session, CANDIDATE_A.employee_id)
    payload = _payload(CANDIDATE_A, DEMO_VACANCY_A1_ID)
    payload["candidate_embedding"] = [1.0, 0.0]
    response = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_a)
    body = response.json()
    valid_envelope = False
    try:
        ErrorResponse.model_validate(body)
        valid_envelope = True
    except ValueError:
        pass
    run.check(
        title,
        "Вектор з 2 значень → 422 у форматі {error: {code, message, request_id, details}}",
        response.status_code == 422
        and valid_envelope
        and body["error"]["code"] == "VALIDATION_ERROR"
        and bool(body["error"].get("details")),
        response.status_code,
    )
    after = await _prediction_count(session, CANDIDATE_A.employee_id)
    run.check(title, "Нічого не збережено", after == before, f"{before} → {after}")
    run.section(title, "Відповідь API:", _json_block(body))


async def scenario_access(
    run: DemoRun,
    client: httpx.AsyncClient,
    session: AsyncSession,
    callers: Callers,
    completed: Model2PredictionResponse | None,
) -> None:
    title = "6. Доступ: токен і роль"
    print(f"\n{title}")
    before = await _prediction_count(session, CANDIDATE_A.employee_id)
    payload = _payload(CANDIDATE_A, DEMO_VACANCY_A1_ID)

    anonymous = await client.post(PREDICTION_PATH, json=payload)
    run.check(
        title,
        "POST без токена → 401 UNAUTHORIZED",
        anonymous.status_code == 401 and _error_of(anonymous).get("code") == "UNAUTHORIZED",
        anonymous.status_code,
    )
    forged = await client.post(PREDICTION_PATH, json=payload, headers=_with_broken_signature(callers.org_a))
    run.check(
        title,
        "POST з токеном, у якого зіпсовано підпис → 401 UNAUTHORIZED",
        forged.status_code == 401 and _error_of(forged).get("code") == "UNAUTHORIZED",
        forged.status_code,
    )
    viewer = await client.post(PREDICTION_PATH, json=payload, headers=callers.org_a_viewer)
    run.check(
        title,
        "POST з роллю viewer (лише читання) → 403 FORBIDDEN",
        viewer.status_code == 403 and _error_of(viewer).get("code") == "FORBIDDEN",
        viewer.status_code,
    )
    after = await _prediction_count(session, CANDIDATE_A.employee_id)
    run.check(title, "Відхилені запити нічого не зберегли", after == before, f"{before} → {after}")

    if completed is not None:
        url = f"/api/v1/predictions/{completed.prediction_id}"
        anonymous_read = await client.get(url)
        run.check(
            title,
            "GET прогнозу без токена → 401 UNAUTHORIZED",
            anonymous_read.status_code == 401,
            anonymous_read.status_code,
        )
        viewer_read = await client.get(url, headers=callers.org_a_viewer)
        run.check(
            title,
            "GET прогнозу з роллю viewer своєї організації → 200",
            viewer_read.status_code == 200,
            viewer_read.status_code,
        )
    run.section(title, "Відповідь API без токена:", _json_block(anonymous.json()))


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

async def collect_environment(run: DemoRun, client: httpx.AsyncClient, session: AsyncSession, api_url: str) -> bool:
    print("0. Середовище")
    health = await client.get("/health")
    run.check(
        "0. Середовище",
        "GET /health → healthy, database connected",
        health.status_code == 200 and health.json().get("database") == "connected",
        health.status_code,
    )
    openapi = await client.get("/openapi.json")
    spec = openapi.json() if openapi.status_code == 200 else {}
    run.check(
        "0. Середовище",
        "OpenAPI описує POST /api/v1/predictions/test-model2",
        PREDICTION_PATH in spec.get("paths", {}),
        spec.get("info", {}).get("version"),
    )
    postgres = await session.scalar(text("SELECT version()"))
    pgvector = await session.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
    run.environment = {
        "Час запуску (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "API": f"{api_url} ({spec.get('info', {}).get('title')} {spec.get('info', {}).get('version')})",
        "PostgreSQL": str(postgres).split(" on ")[0],
        "pgvector": str(pgvector),
        "Alembic revision": str(revision),
        "Python / платформа": f"{platform.python_version()} / {platform.platform()}",
    }
    return health.status_code == 200


def render_report(run: DemoRun) -> str:
    passed = sum(check.passed for check in run.checks)
    lines = [
        "# Демо Моделі 2: результат запуску",
        "",
        "Згенеровано `python -m scripts.demo_model2`. Не редагуйте вручну.",
        "",
        "| Параметр | Значення |",
        "|---|---|",
        *[f"| {key} | {value} |" for key, value in run.environment.items()],
        "",
        f"**Підсумок: {passed}/{len(run.checks)} перевірок пройдено — "
        f"{'PASS' if run.passed else 'FAIL'}.**",
        "",
        "## Підготовлені профілі",
        "",
        *dataset_table(),
        "",
        "## Перевірки",
        "",
        "| Сценарій | Перевірка | Результат | Деталі |",
        "|---|---|---|---|",
    ]
    for check in run.checks:
        detail = check.detail.replace("|", "\\|")
        lines.append(
            f"| {check.scenario} | {check.name} | {'PASS' if check.passed else '**FAIL**'} | {detail} |"
        )
    for title, body in run.sections:
        lines.extend(["", f"## {title}", ""])
        for item in body:
            lines.extend([item, ""])
    return "\n".join(lines).rstrip() + "\n"


async def main_async(args: argparse.Namespace) -> int:
    database_url = make_url(args.database_url).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(database_url)
    run = DemoRun()
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session, httpx.AsyncClient(
            base_url=args.api_url, timeout=30
        ) as client:
            if not await collect_environment(run, client, session, args.api_url):
                print("API or database is not available; stopping.")
                return 1
            await seed(session)
            print(f"\nDemo dataset ready: {len(PROFILES)} profiles in 2 organisations.")
            callers = Callers.issue(args.jwt_secret)
            completed = await scenario_completed(run, client, callers)
            insufficient = await scenario_insufficient(run, client, callers)
            await scenario_isolation(run, client, session, callers, completed)
            await scenario_history(run, client, session, callers, completed, insufficient)
            await scenario_validation(run, client, session, callers)
            await scenario_access(run, client, session, callers, completed)
    finally:
        await engine.dispose()

    passed = sum(check.passed for check in run.checks)
    print(f"\nResult: {passed}/{len(run.checks)} checks passed — {'PASS' if run.passed else 'FAIL'}")
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(render_report(run), encoding="utf-8")
        print(f"Report written to {report_path}")
    return 0 if run.passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    parser.add_argument("--report", help="Write a Markdown report to this path.")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    # The check names are not ASCII. A redirected Windows console uses a legacy
    # code page that cannot encode all of them; lose a character, not the run.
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
