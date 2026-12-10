from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Sequence

import pandas as pd
import pytest

from app.services import prediction_service
from app.services.embedding_service import HashingEmbeddingService
from scripts import evaluate_model2_offline as evaluation
from scripts.evaluate_model2_offline import (
    EMPLOYEE_FILES,
    Person,
    auc,
    auc_interval,
    evaluate,
    leave_one_out,
    main,
    nearest_neighbors,
    profile_space,
    rank_correlation,
)

IBM_FILE, HRIS_FILE = EMPLOYEE_FILES


class FixedVectors:
    """An embedding service that returns the vector written for each text."""

    model_id = "test/fixed-vectors@1"
    dimension = 2

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        return [list(self._vectors[text]) for text in texts]


VECTORS = {"a": [1.0, 0.0], "b": [0.8, 0.6], "c": [0.6, 0.8], "d": [0.0, 1.0]}


def _person(number: int, text: str, tenure: int) -> Person:
    return Person(
        employee_id=uuid.UUID(int=number),
        dataset="test.csv",
        tenure_months=tenure,
        profile_text=text,
    )


def _people() -> list[Person]:
    return [
        _person(1, "a", 6),
        _person(2, "a", 10),
        _person(3, "b", 30),
        _person(4, "c", 40),
        _person(5, "d", 50),
    ]


def test_the_calculation_is_the_one_of_the_service() -> None:
    assert evaluation._run_prediction is prediction_service._run_prediction
    assert evaluation.WeightedRetentionPredictor is prediction_service.WeightedRetentionPredictor
    assert evaluation.leave_one_out.__kwdefaults__ == {
        "neighbor_limit": prediction_service.DEFAULT_NEIGHBOR_LIMIT,
        "minimum_neighbors": prediction_service.DEFAULT_MINIMUM_NEIGHBORS,
        "reverse_tie_order": False,
    }


def test_neighbors_exclude_the_person_and_follow_the_search_order() -> None:
    people = _people()
    space = profile_space(people, FixedVectors(VECTORS))

    neighbors, tie = nearest_neighbors(2, people, space, limit=10)

    # "b" against c: 0.96, against both "a": 0.8 (the lower id first), against d: 0.6.
    assert [neighbor.employee_id.int for neighbor in neighbors] == [4, 1, 2, 5]
    assert [round(neighbor.similarity, 4) for neighbor in neighbors] == [0.96, 0.8, 0.8, 0.6]
    assert [neighbor.tenure_months for neighbor in neighbors] == [40, 6, 10, 50]
    assert {neighbor.exit_reason for neighbor in neighbors} == {None}
    assert tie is False


def test_neighbors_need_a_positive_similarity() -> None:
    people = _people()
    space = profile_space(people, FixedVectors(VECTORS))

    neighbors, _ = nearest_neighbors(4, people, space, limit=10)

    # "d" is orthogonal to "a": those two people are not neighbors at all.
    assert [neighbor.employee_id.int for neighbor in neighbors] == [4, 3]


def test_a_tie_at_the_cutoff_is_reported_and_decided_by_employee_id() -> None:
    people = _people()
    space = profile_space(people, FixedVectors(VECTORS))

    neighbors, tie = nearest_neighbors(2, people, space, limit=2)
    reversed_neighbors, reversed_tie = nearest_neighbors(2, people, space, limit=2, reverse_tie_order=True)

    assert tie is True and reversed_tie is True
    assert [neighbor.employee_id.int for neighbor in neighbors] == [4, 1]
    assert [neighbor.employee_id.int for neighbor in reversed_neighbors] == [4, 2]


def test_people_with_the_same_text_are_exactly_equally_similar_and_embedded_once() -> None:
    people = _people()
    service = FixedVectors(VECTORS)

    space = profile_space(people, service)

    assert service.calls == 1
    assert space.text_index == (0, 0, 1, 2, 3)
    assert space.similarities[space.text_index[0], space.text_index[1]] == 1.0
    assert space.similarities.shape == (4, 4)


def test_leave_one_out_predictions_match_the_service_formulas() -> None:
    people = _people()

    outcomes = leave_one_out(people, profile_space(people, FixedVectors(VECTORS)))

    first, _, third, _, last = outcomes
    # Person 1 ("a"): person 2 (1.0, 10 months), 3 (0.8, 30), 4 (0.6, 40); 5 is orthogonal.
    assert first.neighbor_count == 3
    assert first.predicted_tenure == 24.17  # (10 + 24 + 24) / 2.4
    assert first.risk_score == 0.4167  # 1.0 / 2.4
    assert first.confidence == 0.4667  # closeness 0.8, 1.4 of 2.4 stayed longer
    assert first.identical_text_neighbors == 1
    # Person 3 ("b"): 4 (0.96, 40), 1 (0.8, 6), 2 (0.8, 10), 5 (0.6, 50).
    assert third.predicted_tenure == 25.7  # 81.2 / 3.16
    assert third.risk_score == 0.5063  # 1.6 / 3.16
    # Person 5 ("d") has two neighbors, fewer than N = 3: no prediction.
    assert (last.neighbor_count, last.completed) == (2, False)
    assert (last.predicted_tenure, last.risk_score, last.confidence) == (None, None, None)


@pytest.mark.parametrize(
    ("scores", "labels", "expected"),
    [
        ([0.9, 0.8, 0.2, 0.1], [True, True, False, False], 1.0),
        ([0.1, 0.2, 0.8, 0.9], [True, True, False, False], 0.0),
        ([0.5, 0.5, 0.5, 0.5], [True, False, True, False], 0.5),
        ([0.1, 0.4, 0.35, 0.8], [False, False, True, True], 0.75),
        # The pair with equal scores counts half: (0.5 + 1 + 1 + 1) / 4.
        ([0.5, 0.5, 0.2, 0.9], [True, False, False, True], 0.875),
    ],
)
def test_auc(scores, labels, expected) -> None:
    assert auc(scores, labels) == pytest.approx(expected)


def test_auc_needs_both_classes() -> None:
    assert auc([0.1, 0.9], [True, True]) is None
    assert auc([0.1, 0.9], [False, False]) is None
    assert auc([], []) is None


def test_auc_interval_is_around_the_value_and_inside_the_unit_range() -> None:
    low, high = auc_interval(0.7, 80, 170)

    assert 0.0 <= low < 0.7 < high <= 1.0
    # Hanley-McNeil for A = 0.7 with 80 positives and 170 negatives: Q1 = 0.7 / 1.3,
    # Q2 = 0.98 / 1.7, variance (0.21 + 79 * 0.048462 + 169 * 0.086471) / 13600,
    # standard error 0.037033, half-width 1.96 * 0.037033 = 0.0726.
    assert (low, high) == (0.6274, 0.7726)
    # At the ends the approximation has zero width for any sample: no interval is given.
    assert auc_interval(1.0, 5, 5) is None
    assert auc_interval(0.0, 4, 6) is None


def test_rank_correlation() -> None:
    assert rank_correlation([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert rank_correlation([1, 2, 3, 4], [9, 7, 5, 1]) == -1.0
    assert rank_correlation([1, 1, 1], [1, 2, 3]) is None


# --- the whole evaluation, from the files --------------------------------


def _ibm_row(number: int, years: int, attrition: str = "Yes", role: str = "Sales Executive") -> dict[str, Any]:
    return {
        "EmployeeNumber": number,
        "Attrition": attrition,
        "JobRole": role,
        "Department": "Sales",
        "Education": 3,
        "EducationField": "Marketing",
        # Three years of earlier work for everybody, whatever the tenure.
        "TotalWorkingYears": years + 3,
        "YearsAtCompany": years,
        "MonthlyIncome": 1000 * number,
        "OverTime": "Yes",
        "Age": 30 + number,
    }


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    # Five people left; their hiring-time facts are identical, so each is
    # predicted from the four others with similarity 1.
    rows = [_ibm_row(number, years) for number, years in enumerate((0, 1, 2, 3, 9), start=1)]
    # Still employed: not history, whatever the tenure.
    rows.append(_ibm_row(6, 40, attrition="No"))
    pd.DataFrame(rows).to_csv(tmp_path / IBM_FILE, index=False)
    pd.DataFrame(
        [
            {"Employee_ID": "EMP_001", "Business_Title": "Manager", "Department_Category": "Sales",
             "Tenure_Years": None, "Attrited": 1.0},
            {"Employee_ID": None, "Business_Title": None, "Department_Category": None,
             "Tenure_Years": None, "Attrited": None},
        ]
    ).to_csv(tmp_path / HRIS_FILE, index=False)
    return tmp_path


def test_evaluation_report_on_a_hand_computed_history(data_dir: Path) -> None:
    report = evaluate(data_dir, HashingEmbeddingService())

    assert report["evaluation"] == "model2-offline-leave-one-out"
    assert report["configuration"] == {
        "seed_parser_version": "hr-seed-v2",
        "profile_text_version": "profile-text-v2",
        "embedding_model": "test/hashing-bag-of-words@1",
        "model_version": prediction_service.PREDICTOR_MODEL_VERSION,
        "neighbor_limit_k": prediction_service.DEFAULT_NEIGHBOR_LIMIT,
        "minimum_neighbors_n": prediction_service.DEFAULT_MINIMUM_NEIGHBORS,
        "evidence_match_count": prediction_service.EVIDENCE_MATCH_COUNT,
        "early_exit_horizon_months": prediction_service.EARLY_EXIT_HORIZON_MONTHS,
    }
    assert report["files"] == [
        {
            "name": IBM_FILE,
            "sha256": hashlib.sha256((data_dir / IBM_FILE).read_bytes()).hexdigest(),
            "employees_with_profile": 6,
            "exited_with_tenure": 5,
        },
        {
            "name": HRIS_FILE,
            "sha256": hashlib.sha256((data_dir / HRIS_FILE).read_bytes()).hexdigest(),
            "employees_with_profile": 1,
            "exited_with_tenure": 0,
        },
    ]
    # Tenures 0, 12, 24, 36 and 108 months; the first two are within the horizon.
    assert report["population"] == {
        "exited_with_tenure": 5,
        "left_within_horizon": 2,
        "base_rate": 0.4,
        "distinct_profile_texts": 1,
        "tenure_months": {"mean": 36.0, "median": 24, "min": 0, "max": 108},
    }
    # Each prediction is the mean of the other four: 45, 42, 39, 36, 18.
    # Absolute errors 45, 30, 15, 0, 90.
    model = report["model"]
    assert (model["people"], model["evaluated"], model["coverage"]) == (5, 5, 1.0)
    assert model["mae_months"] == 36.0
    assert model["median_absolute_error_months"] == 30.0
    assert model["mean_error_months"] == 0.0
    # Risk is the share of early leavers among the others: 0.25 for the two
    # early leavers, 0.5 for the rest, so every early leaver ranks below.
    assert model["auc"] == 0.0
    assert model["early_exits_evaluated"] == 2
    naive = report["naive_baseline"]
    # The mean of the others is what the model predicts here, so the two are equal person by person.
    assert naive["mean_tenure"]["mae_months"] == 36.0
    assert naive["mean_tenure"]["model_minus_baseline_mae_months"] == 0.0
    assert naive["mean_tenure"]["model_minus_baseline_mae_ci95"] == [0.0, 0.0]
    # The median of the others: 30, 30, 24, 18, 18; errors 30, 18, 0, 18, 90.
    assert naive["median_tenure"]["mae_months"] == 31.2
    # Model minus median, person by person: 15, 12, 15, -18, 0.
    assert naive["median_tenure"]["model_minus_baseline_mae_months"] == 4.8
    assert naive["base_rate_risk"] == {"risk_score": 0.4, "auc": 0.5}
    assert report["by_dataset"][IBM_FILE]["mae_months"] == 36.0
    assert report["by_dataset"][HRIS_FILE] == {"people": 0, "evaluated": 0, "coverage": None}
    assert report["diagnostics"] == {
        "people_with_an_identical_text_neighbor": 5,
        "people_with_a_tie_at_the_neighbor_cutoff": 0,
        "mean_neighbor_count": 4.0,
        "mean_similarity_of_nearest_neighbor": 1.0,
        "mean_similarity_of_last_neighbor": 1.0,
        # 0.75, 0.75, 0.5, 0.5, 0.5: the share of the others on the majority side.
        "confidence": {
            "mean": 0.6,
            "min": 0.5,
            "max": 0.75,
            # Ranks 4.5, 4.5, 2, 2, 2 against the tenure error ranks 4, 3, 2, 1, 5: 2.5 / sqrt(7.5 * 10).
            "rank_correlation_with_absolute_tenure_error": 0.2887,
            # Risk errors |0.25 - 1| twice and |0.5 - 0| three times: the same order, exactly.
            "rank_correlation_with_absolute_risk_error": 1.0,
        },
    }
    assert report["reverse_tie_order"] == {
        "coverage": 1.0,
        "mae_months": 36.0,
        "median_absolute_error_months": 30.0,
        "auc": 0.0,
    }


def test_evaluation_is_deterministic(data_dir: Path) -> None:
    assert evaluate(data_dir, HashingEmbeddingService()) == evaluate(data_dir, HashingEmbeddingService())


def test_coverage_counts_people_with_fewer_than_n_neighbors(tmp_path: Path) -> None:
    rows = [_ibm_row(number, years) for number, years in enumerate((1, 2, 3), start=1)]
    pd.DataFrame(rows).to_csv(tmp_path / IBM_FILE, index=False)
    pd.DataFrame([{"Employee_ID": "EMP_001", "Business_Title": "Manager", "Attrited": 0.0}]).to_csv(
        tmp_path / HRIS_FILE, index=False
    )

    report = evaluate(tmp_path, HashingEmbeddingService())

    # Three people: each has two neighbors, fewer than N = 3.
    assert report["model"] == {"people": 3, "evaluated": 0, "coverage": 0.0}
    assert report["naive_baseline"] == {}
    assert report["diagnostics"]["mean_neighbor_count"] == 2.0


def test_command_prints_the_report_as_json(data_dir: Path, capsys) -> None:
    assert main(["--data-dir", str(data_dir)], embedding_service=HashingEmbeddingService()) == 0

    printed = json.loads(capsys.readouterr().out)
    assert printed == evaluate(data_dir, HashingEmbeddingService())


def test_command_reports_missing_files(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--data-dir", str(tmp_path)], embedding_service=HashingEmbeddingService())

    assert raised.value.code == 2
    assert "Missing input files" in capsys.readouterr().err
