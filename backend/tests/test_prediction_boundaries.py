from __future__ import annotations

import pytest

from app.schemas.prediction import Model2PredictionResponse
from app.services.prediction_service import (
    AuthorizedTenantContext,
    WeightedRetentionPredictor,
    _run_prediction,
    create_prediction,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("neighbor_count", "expected_status"),
    [
        (0, "insufficient_data"),
        (2, "insufficient_data"),
        (3, "completed"),
    ],
)
async def test_prediction_boundary_at_zero_n_minus_one_and_n(
    neighbor_count,
    expected_status,
    profile_factory,
    candidate_embedding,
) -> None:
    neighbors = [
        profile_factory(
            f"boundary-{index}",
            similarity=1.0 - index * 0.1,
            tenure=6 + index * 12,
        )
        for index in range(neighbor_count)
    ]

    status, values, evidence = await _run_prediction(
        predictor=WeightedRetentionPredictor(),
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
        required_neighbors=3,
    )

    assert status == expected_status
    if expected_status == "insufficient_data":
        assert values is None
        assert set(evidence) == {"schema_version", "status", "neighbors"}
        response = Model2PredictionResponse.model_validate(
            {
                "status": status,
                "predicted_tenure": None,
                "risk_score": None,
                "likely_reason": None,
                "confidence": None,
                "evidence": evidence,
            }
        )
        assert response.predicted_tenure is None
        assert response.risk_score is None
        assert response.confidence is None
        assert not {"predicted_tenure", "risk_score", "confidence"} & set(
            evidence
        )
    else:
        assert values is not None
        assert values.predicted_tenure is not None
        assert values.risk_score is not None


@pytest.mark.asyncio
async def test_prediction_returns_at_most_k_matches(
    test_db_session,
    prediction_scenario,
) -> None:
    history = [
        {
            "key": "cap-high",
            "embedding": [1.0, 0.0] + [0.0] * 382,
            "tenure": 6,
            "exit_reason": "relocation",
        },
        {
            "key": "cap-next",
            "embedding": [0.9, (1.0 - 0.9**2) ** 0.5] + [0.0] * 382,
            "tenure": 18,
            "exit_reason": "management",
        },
        {
            "key": "cap-middle",
            "embedding": [0.8, 0.6] + [0.0] * 382,
            "tenure": 24,
            "exit_reason": "resignation",
        },
        {
            "key": "cap-low",
            "embedding": [0.6, 0.8] + [0.0] * 382,
            "tenure": 36,
            "exit_reason": "relocation",
        },
    ]
    scenario = await prediction_scenario(history)

    result = await create_prediction(
        test_db_session,
        auth_context=AuthorizedTenantContext(tenant_id=scenario["tenant_id"]),
        employee_id=scenario["candidate_id"],
        resume_id=scenario["resume_id"],
        predictor=WeightedRetentionPredictor(),
        neighbor_limit=3,
        minimum_neighbors=3,
    )

    assert result.status == "completed"
    assert len(result.neighbors) == 3
    assert [neighbor.employee_id for neighbor in result.neighbors] == [
        scenario["neighbor_ids"][0],
        scenario["neighbor_ids"][1],
        scenario["neighbor_ids"][2],
    ]
