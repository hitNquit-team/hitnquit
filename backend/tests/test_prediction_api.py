from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.db.models import Prediction, PredictionMatch
from app.schemas.prediction import Model2PredictionResponse
from app.services.similarity_search import SimilarProfile


def _request_payload(scenario: dict, *, vacancy_id: uuid.UUID | None = None) -> dict:
    return {
        "employee_id": str(scenario["candidate_id"]),
        "resume_id": str(scenario["resume_id"]),
        "vacancy_id": str(vacancy_id or scenario["vacancy_id"]),
        "candidate_embedding": scenario["candidate_embedding"],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_request",
    ["short_embedding", "zero_embedding", "out_of_range", "missing_vacancy", "extra_field", "tenant_in_body"],
)
async def test_prediction_api_validates_request_schema(
    api_client,
    prediction_scenario,
    invalid_request,
) -> None:
    scenario = await prediction_scenario()
    payload = _request_payload(scenario)
    if invalid_request == "short_embedding":
        payload["candidate_embedding"] = [1.0, 0.0]
    elif invalid_request == "zero_embedding":
        payload["candidate_embedding"] = [0.0] * 384
    elif invalid_request == "out_of_range":
        payload["candidate_embedding"] = [1.1] + [0.0] * 383
    elif invalid_request == "missing_vacancy":
        del payload["vacancy_id"]
    elif invalid_request == "tenant_in_body":
        # The tenant comes from the token only; naming one is an error, not ignored.
        payload["tenant_id"] = str(scenario["tenant_id"])
    else:
        payload["unexpected"] = True

    response = await api_client.post(
        "/api/v1/predictions/test-model2",
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_prediction_api_persists_successful_prediction_and_matches(
    api_client,
    prediction_scenario,
    test_db_session,
) -> None:
    scenario = await prediction_scenario()
    response = await api_client.post(
        "/api/v1/predictions/test-model2",
        json=_request_payload(scenario),
    )

    assert response.status_code == 200
    result = Model2PredictionResponse.model_validate(response.json())
    assert result.status == "completed"
    assert result.predicted_tenure == 19.5
    assert result.risk_score == 0.4167
    assert result.likely_reason == "relocation"
    # Similarities 1.0, 0.8, 0.6 (closeness 0.8); the larger outcome side has
    # 1.4 of 2.4 and the likely reason 1.0 of 2.4, so agreement is 0.5.
    assert result.confidence == 0.4
    assert result.evidence["vacancy_id"] == str(scenario["vacancy_id"])
    assert result.evidence["status"] == "completed"

    prediction = await test_db_session.scalar(
        select(Prediction).where(Prediction.employee_id == scenario["candidate_id"])
    )
    assert prediction is not None
    assert prediction.vacancy_id == scenario["vacancy_id"]
    matches = await test_db_session.scalars(
        select(PredictionMatch)
        .where(PredictionMatch.prediction_id == prediction.id)
        .order_by(PredictionMatch.matched_employee_id)
    )
    saved_matches = list(matches)
    assert len(saved_matches) == 3
    assert {
        match.matched_employee_id: round(float(match.similarity), 4)
        for match in saved_matches
    } == {
        employee_id: similarity
        for employee_id, similarity in zip(
            scenario["neighbor_ids"],
            (1.0, 0.8, 0.6),
            strict=True,
        )
    }


@pytest.mark.asyncio
async def test_prediction_api_returns_schema_valid_insufficient_data(
    api_client,
    prediction_scenario,
) -> None:
    history = [
        {
            "key": "insufficient-a",
            "embedding": [1.0] + [0.0] * 383,
            "tenure": 6,
            "exit_reason": "relocation",
        },
        {
            "key": "insufficient-b",
            "embedding": [0.8, 0.6] + [0.0] * 382,
            "tenure": 24,
            "exit_reason": "management",
        },
    ]
    scenario = await prediction_scenario(history)

    response = await api_client.post(
        "/api/v1/predictions/test-model2",
        json=_request_payload(scenario),
    )

    assert response.status_code == 200
    result = Model2PredictionResponse.model_validate(response.json())
    assert result.status == "insufficient_data"
    assert result.predicted_tenure is None
    assert result.risk_score is None
    assert result.likely_reason is None
    assert result.confidence is None
    assert result.evidence["schema_version"] == "prediction-evidence-v1"
    assert result.evidence["status"] == "insufficient_data"
    assert not {
        "predicted_tenure",
        "risk_score",
        "confidence",
    } & set(result.evidence)


@pytest.mark.asyncio
async def test_saving_another_prediction_does_not_mutate_saved_prediction_or_matches(
    api_client,
    prediction_scenario,
    test_db_session,
) -> None:
    scenario = await prediction_scenario()
    first_response = await api_client.post(
        "/api/v1/predictions/test-model2",
        json=_request_payload(scenario),
    )
    assert first_response.status_code == 200

    first_prediction = await test_db_session.scalar(
        select(Prediction).where(Prediction.employee_id == scenario["candidate_id"])
    )
    assert first_prediction is not None
    original_id = first_prediction.id
    original_values = (
        first_prediction.predicted_tenure,
        first_prediction.risk_score,
        first_prediction.confidence,
        first_prediction.likely_reason,
        first_prediction.evidence.copy(),
    )
    original_matches = await test_db_session.scalars(
        select(PredictionMatch)
        .where(PredictionMatch.prediction_id == original_id)
        .order_by(PredictionMatch.matched_employee_id)
    )
    original_match_values = [
        (
            match.matched_employee_id,
            match.similarity,
            match.matched_exit_reason,
        )
        for match in original_matches
    ]

    second_response = await api_client.post(
        "/api/v1/predictions/test-model2",
        json=_request_payload(scenario, vacancy_id=scenario["second_vacancy_id"]),
    )
    assert second_response.status_code == 200
    assert second_response.json()["evidence"]["vacancy_id"] == str(scenario["second_vacancy_id"])

    saved_prediction = await test_db_session.scalar(
        select(Prediction).where(Prediction.id == original_id)
    )
    assert saved_prediction is not None
    assert (
        saved_prediction.predicted_tenure,
        saved_prediction.risk_score,
        saved_prediction.confidence,
        saved_prediction.likely_reason,
        saved_prediction.evidence,
    ) == original_values
    saved_matches = await test_db_session.scalars(
        select(PredictionMatch)
        .where(PredictionMatch.prediction_id == original_id)
        .order_by(PredictionMatch.matched_employee_id)
    )
    assert [
        (
            match.matched_employee_id,
            match.similarity,
            match.matched_exit_reason,
        )
        for match in saved_matches
    ] == original_match_values

    read_response = await api_client.get(f"/api/v1/predictions/{original_id}")
    assert read_response.status_code == 200
    read_result = Model2PredictionResponse.model_validate(read_response.json())
    assert read_result.status == "completed"
    assert read_result.predicted_tenure == float(original_values[0])
    assert read_result.risk_score == float(original_values[1])
    # A stored prediction reads exactly as the POST that created it returned it,
    # vacancy and model version included.
    assert read_response.json() == first_response.json()


@pytest.mark.asyncio
async def test_persistence_failure_returns_503_and_rolls_back_partial_prediction(
    api_client,
    prediction_scenario,
    test_db_session,
) -> None:
    from sqlalchemy import func

    scenario = await prediction_scenario()
    nonexistent_employee_id = uuid.UUID("00000000-0000-0000-0000-000000000299")
    invalid_matches = [
        SimilarProfile(
            employee_id=nonexistent_employee_id,
            similarity=1.0 - index * 0.1,
            exit_reason=f"reason-{index}",
            tenure_months=6 + index * 12,
        )
        for index in range(3)
    ]
    with patch(
        "app.services.prediction_service.find_similar_profiles",
        new=AsyncMock(return_value=invalid_matches),
    ):
        response = await api_client.post(
            "/api/v1/predictions/test-model2",
            json=_request_payload(scenario),
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PERSISTENCE_ERROR"
    assert await test_db_session.scalar(
        select(func.count())
        .select_from(Prediction)
        .where(Prediction.employee_id == scenario["candidate_id"])
    ) == 0
    assert await test_db_session.scalar(
        select(func.count())
        .select_from(PredictionMatch)
        .join(Prediction, Prediction.id == PredictionMatch.prediction_id)
        .where(Prediction.employee_id == scenario["candidate_id"])
    ) == 0
