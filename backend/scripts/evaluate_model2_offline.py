"""Offline leave-one-out evaluation of Model 2 on the supplied HR files.

Every exited employee with a known tenure is treated in turn as a candidate:
the person is removed from the history, the ``neighbor_limit`` nearest of the
remaining exited employees are found by the cosine similarity of their profile
vectors, and the service's own calculation (``_run_prediction`` with
``WeightedRetentionPredictor``) predicts the tenure and the early-exit risk,
which are compared with what actually happened.

Nothing of the prediction is re-implemented here: the files are normalized by
``scripts.seed_db`` (so the profile text is ``profile-text-v2``), the vectors
come from the embedding service, and K, N, the horizon and the formulas are
imported from ``app.services.prediction_service``. Only the neighbor search
is done in memory instead of pgvector, by the same rule: exited, tenure known,
positive similarity, ordered by similarity and then by employee id.

No database and no random numbers are used, so the same files, model and
library versions give the same report.

    python backend/scripts/evaluate_model2_offline.py --data-dir backend/data/hr
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import statistics
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.embedding_service import EmbeddingService, SentenceTransformerEmbeddingService
from app.services.prediction_service import (
    DEFAULT_MINIMUM_NEIGHBORS,
    DEFAULT_NEIGHBOR_LIMIT,
    EARLY_EXIT_HORIZON_MONTHS,
    EVIDENCE_MATCH_COUNT,
    PREDICTOR_MODEL_VERSION,
    WeightedRetentionPredictor,
    _run_prediction,
)
from app.services.profile_text import PROFILE_TEXT_VERSION
from app.services.similarity_search import SimilarProfile
from scripts.seed_db import PARSER_VERSION, ImportSummary, read_source_file, source_employee_id

EMPLOYEE_FILES = ("IBM HR Employee Attrition Data.csv", "sample_hris_anonymized.csv")
# Employee ids only break ties between equally similar neighbors. The seed
# derives them from the tenant id, so a fixed one keeps the order repeatable.
EVALUATION_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-0000000000e2")
_Z95 = 1.959963984540054


@dataclass(frozen=True, slots=True)
class Person:
    """An exited employee with a known tenure: eligible as history and as a test case."""

    employee_id: uuid.UUID
    dataset: str
    tenure_months: int
    profile_text: str

    @property
    def left_early(self) -> bool:
        return self.tenure_months <= EARLY_EXIT_HORIZON_MONTHS


@dataclass(frozen=True, slots=True)
class Outcome:
    """The prediction made for one person from everybody else."""

    person: Person
    neighbor_count: int
    top_similarity: float | None
    last_similarity: float | None
    tie_at_cutoff: bool
    identical_text_neighbors: int
    predicted_tenure: float | None
    risk_score: float | None
    confidence: float | None

    @property
    def completed(self) -> bool:
        return self.predicted_tenure is not None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def eligible_people(data_dir: Path) -> tuple[list[Person], list[dict[str, Any]]]:
    """Read the employee files; keep the people the neighbor search may use."""
    people: list[Person] = []
    files: list[dict[str, Any]] = []
    for name in EMPLOYEE_FILES:
        path = data_dir / name
        source = read_source_file(path, ImportSummary())
        eligible = [
            Person(
                employee_id=source_employee_id(EVALUATION_TENANT_ID, source.dataset, item.record_id),
                dataset=source.dataset,
                tenure_months=item.tenure_months,
                profile_text=item.profile_text,
            )
            for item in source.employees
            if item.status == "exited" and item.tenure_months is not None and item.tenure_months >= 0
        ]
        people.extend(eligible)
        files.append(
            {
                "name": name,
                "sha256": file_sha256(path),
                "employees_with_profile": len(source.employees),
                "exited_with_tenure": len(eligible),
            }
        )
    return people, files


@dataclass(frozen=True, slots=True)
class ProfileSpace:
    """The vectors of the distinct profile texts and the cosine similarity between them."""

    text_index: tuple[int, ...]
    vectors: np.ndarray
    similarities: np.ndarray


def profile_space(people: Sequence[Person], embedding_service: EmbeddingService) -> ProfileSpace:
    """Embed the distinct profile texts once and compare them with each other.

    People with the same text share one row, so they are exactly equally
    similar to everybody else, as their equal stored vectors are in pgvector.
    """
    texts = list(dict.fromkeys(person.profile_text for person in people))
    position = {text: index for index, text in enumerate(texts)}
    # float32 is what the ``vector`` column keeps.
    vectors = np.asarray(embedding_service.embed(texts), dtype=np.float32).astype(np.float64)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    similarities = np.clip(vectors @ vectors.T, -1.0, 1.0)
    # Symmetric to the last bit, and exactly 1 for a text with itself.
    similarities = np.maximum(similarities, similarities.T)
    np.fill_diagonal(similarities, 1.0)
    return ProfileSpace(
        text_index=tuple(position[person.profile_text] for person in people),
        vectors=vectors,
        similarities=similarities,
    )


def nearest_neighbors(
    index: int,
    people: Sequence[Person],
    space: ProfileSpace,
    *,
    limit: int,
    reverse_tie_order: bool = False,
) -> tuple[list[SimilarProfile], bool]:
    """The search rule of the service, applied to everybody except ``index``.

    Returns the neighbors and whether the cut after ``limit`` fell between
    equally similar people, where only the employee id decided who got in.
    """
    row = space.similarities[space.text_index[index]]
    candidates = [
        (float(row[space.text_index[other]]), people[other].employee_id.int, other)
        for other in range(len(people))
        if other != index and row[space.text_index[other]] > 0
    ]
    sign = -1 if reverse_tie_order else 1
    candidates.sort(key=lambda item: (-item[0], sign * item[1]))
    chosen = candidates[:limit]
    tie_at_cutoff = len(candidates) > limit and candidates[limit][0] == chosen[-1][0]
    neighbors = [
        SimilarProfile(
            employee_id=people[other].employee_id,
            similarity=similarity,
            # None of the supplied files records why a person left.
            exit_reason=None,
            tenure_months=people[other].tenure_months,
        )
        for similarity, _, other in chosen
    ]
    return neighbors, tie_at_cutoff


async def _predict(
    people: Sequence[Person],
    space: ProfileSpace,
    *,
    neighbor_limit: int,
    minimum_neighbors: int,
    reverse_tie_order: bool,
) -> list[Outcome]:
    predictor = WeightedRetentionPredictor()
    outcomes: list[Outcome] = []
    for index, person in enumerate(people):
        neighbors, tie_at_cutoff = nearest_neighbors(
            index, people, space, limit=neighbor_limit, reverse_tie_order=reverse_tie_order
        )
        _, values, _ = await _run_prediction(
            predictor=predictor,
            candidate_embedding=space.vectors[space.text_index[index]].tolist(),
            neighbors=neighbors,
            required_neighbors=minimum_neighbors,
        )
        outcomes.append(
            Outcome(
                person=person,
                neighbor_count=len(neighbors),
                top_similarity=neighbors[0].similarity if neighbors else None,
                last_similarity=neighbors[-1].similarity if neighbors else None,
                tie_at_cutoff=tie_at_cutoff,
                identical_text_neighbors=sum(
                    1
                    for other in range(len(people))
                    if other != index and space.text_index[other] == space.text_index[index]
                ),
                predicted_tenure=None if values is None else values.predicted_tenure,
                risk_score=None if values is None else values.risk_score,
                confidence=None if values is None else values.confidence,
            )
        )
    return outcomes


def leave_one_out(
    people: Sequence[Person],
    space: ProfileSpace,
    *,
    neighbor_limit: int = DEFAULT_NEIGHBOR_LIMIT,
    minimum_neighbors: int = DEFAULT_MINIMUM_NEIGHBORS,
    reverse_tie_order: bool = False,
) -> list[Outcome]:
    """Predict every person from all the others."""
    return asyncio.run(
        _predict(
            people,
            space,
            neighbor_limit=neighbor_limit,
            minimum_neighbors=minimum_neighbors,
            reverse_tie_order=reverse_tie_order,
        )
    )


def _average_ranks(values: Sequence[float]) -> list[float]:
    """1-based ranks; equal values share the mean of their ranks."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            ranks[order[position]] = (start + end) / 2 + 1
        start = end + 1
    return ranks


def auc(scores: Sequence[float], labels: Sequence[bool]) -> float | None:
    """Area under the ROC curve: the chance that a positive outranks a negative, ties counting half."""
    positives = sum(1 for label in labels if label)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return None
    ranks = _average_ranks(scores)
    positive_rank_sum = sum(rank for rank, label in zip(ranks, labels, strict=True) if label)
    return (positive_rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


def auc_interval(value: float, positives: int, negatives: int) -> list[float] | None:
    """Approximate 95% interval of an AUC (Hanley and McNeil, 1982).

    None at 0 and 1, where the approximation gives a zero-width interval
    however few people there are.
    """
    if value <= 0.0 or value >= 1.0:
        return None
    q1 = value / (2 - value)
    q2 = 2 * value * value / (1 + value)
    variance = (
        value * (1 - value) + (positives - 1) * (q1 - value * value) + (negatives - 1) * (q2 - value * value)
    ) / (positives * negatives)
    half = _Z95 * math.sqrt(max(variance, 0.0))
    return [round(max(0.0, value - half), 4), round(min(1.0, value + half), 4)]


def mean_interval(values: Sequence[float]) -> list[float] | None:
    """Approximate 95% interval of a mean (normal approximation)."""
    if len(values) < 2:
        return None
    half = _Z95 * statistics.stdev(values) / math.sqrt(len(values))
    mean = statistics.fmean(values)
    return [round(mean - half, 2), round(mean + half, 2)]


def rank_correlation(left: Sequence[float], right: Sequence[float]) -> float | None:
    """Spearman correlation; None when one side is constant."""
    if len(left) < 2 or len(set(left)) < 2 or len(set(right)) < 2:
        return None
    return round(statistics.correlation(_average_ranks(left), _average_ranks(right)), 4)


def _error_summary(errors: Sequence[float]) -> dict[str, Any]:
    absolute = [abs(error) for error in errors]
    return {
        "mae_months": round(statistics.fmean(absolute), 2),
        "mae_ci95": mean_interval(absolute),
        "median_absolute_error_months": round(statistics.median(absolute), 2),
        "mean_error_months": round(statistics.fmean(errors), 2),
    }


def _model_summary(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    completed = [outcome for outcome in outcomes if outcome.completed]
    summary: dict[str, Any] = {
        "people": len(outcomes),
        "evaluated": len(completed),
        "coverage": round(len(completed) / len(outcomes), 4) if outcomes else None,
    }
    if not completed:
        return summary
    labels = [outcome.person.left_early for outcome in completed]
    positives = sum(labels)
    summary.update(_error_summary([o.predicted_tenure - o.person.tenure_months for o in completed]))
    value = auc([outcome.risk_score for outcome in completed], labels)
    summary["auc"] = None if value is None else round(value, 4)
    summary["auc_ci95"] = None if value is None else auc_interval(value, positives, len(labels) - positives)
    summary["early_exits_evaluated"] = positives
    return summary


def _leave_one_out_constant(people: Sequence[Person], outcomes: Sequence[Outcome]) -> dict[str, Any]:
    """Naive baselines: everybody gets the mean (or median) tenure of all the other people."""
    tenures = [person.tenure_months for person in people]
    total = sum(tenures)
    evaluated = [index for index, outcome in enumerate(outcomes) if outcome.completed]
    if len(people) < 2 or not evaluated:
        return {}
    model_absolute = [abs(outcomes[index].predicted_tenure - tenures[index]) for index in evaluated]

    def against_model(naive_errors: Sequence[float]) -> dict[str, Any]:
        # Paired by person; negative means the model is closer than the constant.
        difference = [model - abs(naive) for model, naive in zip(model_absolute, naive_errors, strict=True)]
        summary = _error_summary(naive_errors)
        summary["model_minus_baseline_mae_months"] = round(statistics.fmean(difference), 2)
        summary["model_minus_baseline_mae_ci95"] = mean_interval(difference)
        return summary

    return {
        "mean_tenure": against_model(
            [(total - tenures[index]) / (len(people) - 1) - tenures[index] for index in evaluated]
        ),
        "median_tenure": against_model(
            [statistics.median(tenures[:index] + tenures[index + 1:]) - tenures[index] for index in evaluated]
        ),
        # A constant risk ranks nobody above anybody else: every pair is a tie.
        "base_rate_risk": {"risk_score": round(sum(p.left_early for p in people) / len(people), 4), "auc": 0.5},
    }


def _diagnostics(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    completed = [outcome for outcome in outcomes if outcome.completed]
    with_neighbors = [outcome for outcome in outcomes if outcome.neighbor_count]
    diagnostics: dict[str, Any] = {
        "people_with_an_identical_text_neighbor": sum(1 for o in outcomes if o.identical_text_neighbors),
        "people_with_a_tie_at_the_neighbor_cutoff": sum(1 for o in outcomes if o.tie_at_cutoff),
        "mean_neighbor_count": round(statistics.fmean(o.neighbor_count for o in outcomes), 2) if outcomes else None,
    }
    if with_neighbors:
        diagnostics["mean_similarity_of_nearest_neighbor"] = round(
            statistics.fmean(o.top_similarity for o in with_neighbors), 4
        )
        diagnostics["mean_similarity_of_last_neighbor"] = round(
            statistics.fmean(o.last_similarity for o in with_neighbors), 4
        )
    if completed:
        confidences = [outcome.confidence for outcome in completed]
        tenure_errors = [abs(o.predicted_tenure - o.person.tenure_months) for o in completed]
        risk_errors = [abs(o.risk_score - o.person.left_early) for o in completed]
        # A confidence that tracked accuracy would correlate negatively with both errors.
        diagnostics["confidence"] = {
            "mean": round(statistics.fmean(confidences), 4),
            "min": round(min(confidences), 4),
            "max": round(max(confidences), 4),
            "rank_correlation_with_absolute_tenure_error": rank_correlation(confidences, tenure_errors),
            "rank_correlation_with_absolute_risk_error": rank_correlation(confidences, risk_errors),
        }
    return diagnostics


def evaluate(data_dir: Path, embedding_service: EmbeddingService) -> dict[str, Any]:
    """Run the evaluation and return the report as plain data."""
    people, files = eligible_people(data_dir)
    if not people:
        raise ValueError("the files contain no exited employee with a known tenure")
    space = profile_space(people, embedding_service)
    outcomes = leave_one_out(people, space)
    # Employee ids, and with them the order of equally similar neighbors,
    # differ from tenant to tenant; the opposite order shows how much that matters.
    reversed_ties = leave_one_out(people, space, reverse_tie_order=True)
    tenures = [person.tenure_months for person in people]

    report: dict[str, Any] = {
        "evaluation": "model2-offline-leave-one-out",
        "files": files,
        "configuration": {
            "seed_parser_version": PARSER_VERSION,
            "profile_text_version": PROFILE_TEXT_VERSION,
            "embedding_model": embedding_service.model_id,
            "model_version": PREDICTOR_MODEL_VERSION,
            "neighbor_limit_k": DEFAULT_NEIGHBOR_LIMIT,
            "minimum_neighbors_n": DEFAULT_MINIMUM_NEIGHBORS,
            "evidence_match_count": EVIDENCE_MATCH_COUNT,
            "early_exit_horizon_months": EARLY_EXIT_HORIZON_MONTHS,
        },
        "population": {
            "exited_with_tenure": len(people),
            "left_within_horizon": sum(person.left_early for person in people),
            "base_rate": round(sum(person.left_early for person in people) / len(people), 4),
            "distinct_profile_texts": len({person.profile_text for person in people}),
            "tenure_months": {
                "mean": round(statistics.fmean(tenures), 2),
                "median": round(statistics.median(tenures), 2),
                "min": min(tenures),
                "max": max(tenures),
            },
        },
        "model": _model_summary(outcomes),
        "naive_baseline": _leave_one_out_constant(people, outcomes),
        "by_dataset": {
            name: _model_summary([outcome for outcome in outcomes if outcome.person.dataset == name])
            for name in EMPLOYEE_FILES
        },
        "diagnostics": _diagnostics(outcomes),
        "reverse_tie_order": {
            key: value
            for key, value in _model_summary(reversed_ties).items()
            if key in {"coverage", "mae_months", "median_absolute_error_months", "auc"}
        },
    }
    return report


def main(argv: Sequence[str] | None = None, embedding_service: EmbeddingService | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, required=True, help="directory with the HR files")
    args = parser.parse_args(argv)
    missing = [name for name in EMPLOYEE_FILES if not (args.data_dir / name).exists()]
    if missing:
        parser.error("Missing input files: " + ", ".join(missing))

    service = SentenceTransformerEmbeddingService.from_env() if embedding_service is None else embedding_service
    print(json.dumps(evaluate(args.data_dir, service), indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
