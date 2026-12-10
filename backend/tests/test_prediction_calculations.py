from __future__ import annotations

import random

import pytest

from app.services.prediction_service import (
    EVIDENCE_MATCH_COUNT,
    WeightedRetentionPredictor,
    _reason_and_confidence,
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
    assert values.model_version == "weighted-neighbors-v2"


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


@pytest.mark.asyncio
async def test_history_without_exit_reasons_gives_a_complete_prediction(
    profile_factory,
    candidate_embedding,
) -> None:
    neighbors = [
        profile_factory("a", similarity=0.9, tenure=6, exit_reason=None),
        profile_factory("b", similarity=0.8, tenure=30, exit_reason=None),
        profile_factory("c", similarity=0.7, tenure=8, exit_reason=None),
        profile_factory("d", similarity=0.6, tenure=40, exit_reason=None),
    ]

    status, values, evidence = await _run_prediction(
        predictor=WeightedRetentionPredictor(),
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
        required_neighbors=3,
    )

    assert status == "completed"
    assert values is not None
    # (0.9*6 + 0.8*30 + 0.7*8 + 0.6*40) / 3.0 and (0.9 + 0.7) / 3.0
    assert values.predicted_tenure == 19.67
    assert values.risk_score == 0.5333
    assert values.likely_reason is None
    # closeness 3.0 / 4 = 0.75; agreement: 1.6 of 3.0 left within 12 months
    assert values.confidence == 0.4
    assert evidence["likely_reason"] is None
    assert evidence["confidence"] == 0.4
    assert [neighbor["matched_exit_reason"] for neighbor in evidence["neighbors"]] == [None] * 4


@pytest.mark.parametrize(
    ("reasons", "expected_reason", "expected_confidence"),
    [
        # Similarities 1.0, 0.8, 0.6 and one outcome: closeness 0.8, outcome votes 2.4 of 2.4.
        pytest.param((None, None, None), None, 0.8, id="no_reasons"),
        pytest.param(("relocation", "relocation", "relocation"), "relocation", 0.8, id="one_reason"),
        pytest.param(("relocation", None, None), "relocation", 0.8, id="single_known_reason"),
        # (2.4 + 1.6) / (2.4 + 2.4) = 0.8333
        pytest.param(("relocation", "management", "relocation"), "relocation", 0.6667, id="reasons_differ"),
        # (2.4 + 1.0) / (2.4 + 1.8) = 0.8095
        pytest.param(("relocation", "management", None), "relocation", 0.6476, id="known_reasons_differ"),
    ],
)
def test_confidence_reflects_reason_agreement_only_where_reasons_exist(
    profile_factory,
    reasons,
    expected_reason,
    expected_confidence,
) -> None:
    neighbors = [
        profile_factory(f"n{index}", similarity=similarity, tenure=24, exit_reason=reason)
        for index, (similarity, reason) in enumerate(zip((1.0, 0.8, 0.6), reasons, strict=True))
    ]

    assert _reason_and_confidence(neighbors) == (expected_reason, expected_confidence)


def test_confidence_combines_outcome_and_reason_votes(profile_factory) -> None:
    neighbors = [
        profile_factory("a", similarity=1.0, tenure=6, exit_reason="relocation"),
        profile_factory("b", similarity=0.9, tenure=10, exit_reason=None),
        profile_factory("c", similarity=0.8, tenure=30, exit_reason="management"),
        profile_factory("d", similarity=0.7, tenure=8, exit_reason="relocation"),
        profile_factory("e", similarity=0.6, tenure=48, exit_reason=None),
    ]

    # closeness 4.0 / 5 = 0.8; outcome: 2.6 early of 4.0; reason: 1.7 relocation of 2.5;
    # agreement (2.6 + 1.7) / (4.0 + 2.5) = 0.6615
    assert _reason_and_confidence(neighbors) == ("relocation", 0.5292)


def test_confidence_is_lower_when_outcomes_split(profile_factory) -> None:
    def confidence(tenures: tuple[int, ...]) -> float | None:
        return _reason_and_confidence(
            [
                profile_factory(f"n{index}", similarity=0.8, tenure=tenure, exit_reason=None)
                for index, tenure in enumerate(tenures)
            ]
        )[1]

    assert confidence((6, 6, 6, 6)) == 0.8
    assert confidence((6, 6, 6, 30)) == 0.6
    assert confidence((6, 6, 30, 30)) == 0.4
    assert confidence((30, 30, 30, 30)) == 0.8


def test_blank_exit_reason_counts_as_no_reason(profile_factory) -> None:
    neighbors = [
        profile_factory("blank", similarity=1.0, tenure=6, exit_reason="   "),
        profile_factory("empty", similarity=0.5, tenure=6, exit_reason=""),
    ]

    assert _reason_and_confidence(neighbors) == (None, 0.75)


def test_neighbor_without_tenure_votes_only_for_its_reason(profile_factory) -> None:
    neighbors = [
        profile_factory("no-tenure", similarity=1.0, tenure=None, exit_reason="relocation"),
        profile_factory("later", similarity=0.8, tenure=24, exit_reason="management"),
        profile_factory("early", similarity=0.6, tenure=6, exit_reason=None),
    ]

    # closeness 2.4 / 3 = 0.8; outcome 0.8 of 1.4; reason 1.0 of 1.8; (0.8 + 1.0) / 3.2 = 0.5625
    assert _reason_and_confidence(neighbors) == ("relocation", 0.45)


def test_equal_reason_weights_go_to_the_nearer_neighbor(profile_factory) -> None:
    neighbors = [
        profile_factory("first", similarity=0.8, tenure=24, exit_reason="management"),
        profile_factory("second", similarity=0.8, tenure=24, exit_reason="relocation"),
    ]

    # (1.6 + 0.8) / (1.6 + 1.6) = 0.75; closeness 0.8
    assert _reason_and_confidence(neighbors) == ("management", 0.6)


def test_confidence_without_any_weight_is_zero_and_without_neighbors_is_none(profile_factory) -> None:
    neighbors = [
        profile_factory("zero-a", similarity=0.0, tenure=6, exit_reason="relocation"),
        profile_factory("zero-b", similarity=0.0, tenure=24, exit_reason=None),
    ]

    assert _reason_and_confidence(neighbors) == (None, 0.0)
    assert _reason_and_confidence([]) == (None, None)


def test_confidence_stays_within_bounds_and_is_deterministic(profile_factory) -> None:
    generator = random.Random(20260)
    reasons = (None, "", "relocation", "management", "compensation")
    tenures = (None, 0, 3, 12, 13, 40, 120)

    for case in range(500):
        neighbors = [
            profile_factory(
                f"{case}-{index}",
                similarity=round(generator.uniform(0.0001, 1.0), 4),
                tenure=generator.choice(tenures),
                exit_reason=generator.choice(reasons),
            )
            for index in range(generator.randint(1, 8))
        ]
        neighbors.sort(key=lambda neighbor: -neighbor.similarity)
        evidence_neighbors = neighbors[:EVIDENCE_MATCH_COUNT]

        likely_reason, confidence = _reason_and_confidence(neighbors)

        assert (likely_reason, confidence) == _reason_and_confidence(list(neighbors))
        assert confidence is not None
        closeness = sum(neighbor.similarity for neighbor in evidence_neighbors) / len(evidence_neighbors)
        assert 0.0 <= confidence <= round(closeness, 4) <= 1.0
        known_reasons = {neighbor.exit_reason for neighbor in evidence_neighbors if neighbor.exit_reason}
        assert (likely_reason is None) == (not known_reasons)
        assert likely_reason is None or likely_reason in known_reasons
