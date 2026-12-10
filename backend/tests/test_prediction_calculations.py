from __future__ import annotations

import pytest

from app.services.prediction_service import (
    WeightedRetentionPredictor,
    _run_prediction,
)


@pytest.mark.asyncio
async def test_weighted_prediction_has_fixed_tenure_and_risk(
    profile_factory,
    candidate_embedding,
    tenure_months,
) -> None:
    neighbors = [
        profile_factory(
            "early",
            similarity=1.0,
            tenure=tenure_months["early_exit"],
            exit_reason="relocation",
        ),
        profile_factory(
            "middle",
            similarity=0.8,
            tenure=tenure_months["middle"],
            exit_reason="management",
        ),
        profile_factory(
            "long",
            similarity=0.6,
            tenure=tenure_months["long"],
            exit_reason="resignation",
        ),
    ]

    values = await WeightedRetentionPredictor().predict(
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
    )

    assert values.predicted_tenure == 19.5
    assert values.risk_score == 0.4167
    assert values.model_version == "weighted-neighbors-v1"


@pytest.mark.asyncio
async def test_zero_similarity_and_invalid_tenure_do_not_affect_metrics(
    profile_factory,
    candidate_embedding,
) -> None:
    neighbors = [
        profile_factory("early", similarity=1.0, tenure=6),
        profile_factory("long", similarity=0.5, tenure=36),
        profile_factory("zero", similarity=0.0, tenure=1),
        profile_factory("missing", similarity=0.9, tenure=None),
        profile_factory("negative", similarity=0.7, tenure=-2),
    ]

    status, values, _ = await _run_prediction(
        predictor=WeightedRetentionPredictor(),
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
        required_neighbors=2,
    )

    assert status == "completed"
    assert values is not None
    assert values.predicted_tenure == 16.0
    assert values.risk_score == 0.6667


@pytest.mark.asyncio
async def test_missing_or_invalid_tenure_can_leave_too_few_usable_neighbors(
    profile_factory,
    candidate_embedding,
) -> None:
    neighbors = [
        profile_factory("valid", similarity=1.0, tenure=24),
        profile_factory("missing", similarity=0.9, tenure=None),
        profile_factory("negative", similarity=0.8, tenure=-1),
        profile_factory("zero", similarity=0.0, tenure=12),
    ]

    status, values, evidence = await _run_prediction(
        predictor=WeightedRetentionPredictor(),
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
        required_neighbors=2,
    )

    assert status == "insufficient_data"
    assert values is None
    assert evidence["status"] == "insufficient_data"
