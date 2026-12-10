from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Literal, Mapping, Protocol, Sequence

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Employee, Prediction, PredictionMatch, Resume, Vacancy
from app.services.similarity_search import (
    SimilarProfile,
    find_similar_profiles,
)

DEFAULT_MINIMUM_NEIGHBORS = 3
DEFAULT_NEIGHBOR_LIMIT = 10
EARLY_EXIT_HORIZON_MONTHS = 12
# v2 differs from weighted-neighbors-v1 only in the explanation: a neighbor no
# longer needs an exit reason, likely_reason may be null and confidence is
# defined without reasons (see `_reason_and_confidence`). predicted_tenure and
# risk_score are calculated exactly as in v1. Stored v1 predictions keep their
# model_version and are not recalculated.
PREDICTOR_MODEL_VERSION = "weighted-neighbors-v2"
EVIDENCE_MATCH_COUNT = 5
EVIDENCE_SCHEMA_VERSION = "prediction-evidence-v1"


@dataclass(frozen=True, slots=True)
class AuthorizedTenantContext:
    tenant_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class PredictionValues:
    predicted_tenure: float | None
    risk_score: float | None
    likely_reason: str | None
    model_version: str
    confidence: float | None = None
    evidence: Mapping[str, Any] | None = None


class RetentionPredictor(Protocol):
    async def predict(
        self,
        *,
        candidate_embedding: Sequence[float],
        neighbors: Sequence[SimilarProfile],
    ) -> PredictionValues:
        ...


class WeightedRetentionPredictor:
    """Calculate MVP metrics from deterministic, similarity-weighted neighbors.

    With ``s`` the cosine similarity and ``t`` the tenure in months of each of
    the up to K nearest eligible neighbors:

    * ``predicted_tenure = sum(s * t) / sum(s)``, rounded to 2 decimals;
    * ``risk_score = sum(s for t <= 12) / sum(s)``, rounded to 4 decimals.

    A neighbor needs a tenure, not an exit reason. ``likely_reason`` and
    ``confidence`` are added by ``_run_prediction``.
    """

    async def predict(
        self,
        *,
        candidate_embedding: Sequence[float],
        neighbors: Sequence[SimilarProfile],
    ) -> PredictionValues:
        # Neighbors are already filtered by `_is_metric_neighbor` in
        # `_run_prediction`, so they are used as-is without copying.
        if not neighbors:
            raise ValueError("at least one neighbor with a positive similarity and tenure is required")

        total_weight = sum(neighbor.similarity for neighbor in neighbors)
        if total_weight <= 0:
            raise ValueError("neighbor similarity weights must have a positive total")

        predicted_tenure = (
            sum(
                neighbor.similarity * neighbor.tenure_months
                for neighbor in neighbors
            )
            / total_weight
        )
        risk_score = (
            sum(
                neighbor.similarity
                for neighbor in neighbors
                if neighbor.tenure_months <= EARLY_EXIT_HORIZON_MONTHS
            )
            / total_weight
        )
        return PredictionValues(
            predicted_tenure=round(predicted_tenure, 2),
            risk_score=round(risk_score, 4),
            likely_reason=None,
            model_version=PREDICTOR_MODEL_VERSION,
        )


@dataclass(frozen=True, slots=True)
class PredictionRunResult:
    status: Literal["completed", "insufficient_data"]
    prediction: Prediction
    neighbors: tuple[SimilarProfile, ...]


class PredictionPersistenceError(RuntimeError):
    """Raised when a prediction and its matches cannot be persisted."""


class TenantResourceNotFoundError(LookupError):
    """An employee, resume or vacancy does not exist for the caller's tenant.

    A record of another tenant raises the same error with the same message as
    a record that does not exist at all, so its existence is not disclosed.
    """


class PredictionCalculationError(RuntimeError):
    """Raised when the predictor cannot calculate metrics for valid neighbors."""


async def predict_model2(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    candidate_embedding: Sequence[float],
    vacancy_id: uuid.UUID,
    employee_id: uuid.UUID | None = None,
    profile_text_version: str | None = None,
    embedding_model: str | None = None,
) -> dict[str, Any]:
    """Call the Model 2 adapter and return the public prediction response shape."""
    neighbors = await find_similar_profiles(
        session,
        tenant_id=tenant_id,
        candidate_embedding=candidate_embedding,
        limit=DEFAULT_NEIGHBOR_LIMIT,
        candidate_employee_id=employee_id,
        profile_text_version=profile_text_version,
        embedding_model=embedding_model,
    )
    status, values, evidence = await _run_prediction(
        predictor=WeightedRetentionPredictor(),
        candidate_embedding=candidate_embedding,
        neighbors=neighbors,
        required_neighbors=DEFAULT_MINIMUM_NEIGHBORS,
    )
    evidence["vacancy_id"] = str(vacancy_id)

    if status == "insufficient_data" or values is None:
        evidence["metric_availability"] = {
            "predicted_tenure": False,
            "risk_score": False,
            "likely_reason": False,
            "confidence": False,
        }
        return {
            "status": "insufficient_data",
            "predicted_tenure": None,
            "risk_score": None,
            "likely_reason": None,
            "evidence": evidence,
            "confidence": None,
        }

    evidence["model_version"] = values.model_version
    return {
        "status": "completed",
        "predicted_tenure": values.predicted_tenure,
        "risk_score": values.risk_score,
        "likely_reason": values.likely_reason,
        "evidence": evidence,
        "confidence": values.confidence,
    }


def _is_metric_neighbor(neighbor: SimilarProfile) -> bool:
    return (
        neighbor.similarity > 0
        and neighbor.tenure_months is not None
        and neighbor.tenure_months >= 0
    )


def _known_exit_reason(neighbor: SimilarProfile) -> str | None:
    """The neighbor's exit reason, or None when none is on record."""
    reason = neighbor.exit_reason
    if reason is None or not reason.strip():
        return None
    return reason.strip()


def _neighbor_evidence(neighbors: Sequence[SimilarProfile]) -> list[dict[str, Any]]:
    return [
        {
            "rank": rank,
            "employee_id": str(neighbor.employee_id),
            "similarity": round(neighbor.similarity, 4),
            "matched_exit_reason": (
                None if _known_exit_reason(neighbor) is None else neighbor.exit_reason
            ),
        }
        for rank, neighbor in enumerate(neighbors, start=1)
    ]


def _reason_and_confidence(
    neighbors: Sequence[SimilarProfile],
) -> tuple[str | None, float | None]:
    """Derive explanation fields only from the ordered nearest matches.

    Both fields describe the evidence neighbors: the first
    ``EVIDENCE_MATCH_COUNT`` matches, ``m`` of them, with similarities ``s``.

    ``likely_reason`` is the exit reason with the largest summed similarity
    among the evidence neighbors that have a reason; on a tie the reason of
    the nearer neighbor wins, then the alphabetically smaller one. It is None
    when no evidence neighbor has a reason.

    ``confidence = round(clamp(closeness * agreement, 0, 1), 4)``:

    * ``closeness = sum(s) / m`` - how similar the nearest history is;
    * ``agreement = (O_major + R_likely) / (O + R)`` - the share of the
      evidence neighbors' votes, weighted by similarity, that go the same way.
      Every neighbor with a usable tenure votes on the outcome, "left within
      ``EARLY_EXIT_HORIZON_MONTHS``" or "stayed longer": ``O`` is the weight
      of all outcome votes and ``O_major`` of the larger side. Every neighbor
      with an exit reason also votes for that reason: ``R`` is the weight of
      all reason votes and ``R_likely`` of ``likely_reason``.

    Without any exit reason ``R = R_likely = 0`` and agreement is the share on
    the majority side of the horizon, so confidence is defined for histories
    that record no reasons at all. Each known reason adds one vote: it raises
    agreement when it matches ``likely_reason`` and lowers it when it does
    not, so there is no jump between "no reasons" and "some reasons".

    Confidence is high when the nearest history is both close to the candidate
    and tells one story. It is a deterministic score, not a probability: it is
    not calibrated against observed outcomes and must not be read as the
    chance that the prediction is right.
    """
    evidence_neighbors = neighbors[:EVIDENCE_MATCH_COUNT]
    if not evidence_neighbors:
        return None, None

    reason_weights: dict[str, float] = {}
    first_reason_rank: dict[str, int] = {}
    early_weight = 0.0
    later_weight = 0.0
    for rank, neighbor in enumerate(evidence_neighbors):
        if neighbor.similarity <= 0:
            # The search never returns such a match; it gets no vote.
            continue
        reason = _known_exit_reason(neighbor)
        if reason is not None:
            reason_weights[reason] = reason_weights.get(reason, 0.0) + neighbor.similarity
            first_reason_rank.setdefault(reason, rank)
        if _is_metric_neighbor(neighbor):
            if neighbor.tenure_months <= EARLY_EXIT_HORIZON_MONTHS:
                early_weight += neighbor.similarity
            else:
                later_weight += neighbor.similarity

    likely_reason = (
        min(
            reason_weights,
            key=lambda reason: (-reason_weights[reason], first_reason_rank[reason], reason),
        )
        if reason_weights
        else None
    )

    total_weight = sum(neighbor.similarity for neighbor in evidence_neighbors)
    vote_weight = early_weight + later_weight + sum(reason_weights.values())
    if total_weight <= 0 or vote_weight <= 0:
        return likely_reason, 0.0

    agreeing_weight = max(early_weight, later_weight)
    if likely_reason is not None:
        agreeing_weight += reason_weights[likely_reason]
    closeness = total_weight / len(evidence_neighbors)
    agreement = agreeing_weight / vote_weight
    confidence = round(max(0.0, min(1.0, closeness * agreement)), 4)
    return likely_reason, confidence


def _rounded_decimal(value: float | None, places: int) -> Decimal | None:
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-places)
    return Decimal(str(value)).quantize(quantum)


def _validate_prediction_request(
    *,
    neighbor_limit: int,
    minimum_neighbors: int | None,
) -> int:
    if neighbor_limit <= 0:
        raise ValueError("neighbor_limit must be greater than zero")

    required_neighbors = (
        DEFAULT_MINIMUM_NEIGHBORS
        if minimum_neighbors is None
        else minimum_neighbors
    )
    if required_neighbors <= 0:
        raise ValueError("minimum_neighbors must be greater than zero")
    if neighbor_limit < required_neighbors:
        raise ValueError("neighbor_limit must be at least minimum_neighbors")

    return required_neighbors


async def _load_prediction_resume(
    session: AsyncSession,
    *,
    auth_context: AuthorizedTenantContext,
    employee_id: uuid.UUID,
    resume_id: uuid.UUID,
) -> Resume:
    employee = await session.scalar(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.tenant_id == auth_context.tenant_id,
        )
    )
    if employee is None:
        raise TenantResourceNotFoundError("Employee not found for the authorized tenant.")

    resume = await session.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            Resume.employee_id == employee_id,
        )
    )
    if resume is None:
        raise TenantResourceNotFoundError("Resume not found for the employee.")
    if resume.embedding is None:
        raise ValueError("resume embedding is required for prediction")

    return resume


async def require_tenant_vacancy(
    session: AsyncSession,
    *,
    auth_context: AuthorizedTenantContext,
    vacancy_id: uuid.UUID,
) -> None:
    found = await session.scalar(
        select(Vacancy.id).where(
            Vacancy.id == vacancy_id,
            Vacancy.tenant_id == auth_context.tenant_id,
        )
    )
    if found is None:
        raise TenantResourceNotFoundError("Vacancy not found for the authorized tenant.")


async def _run_prediction(
    *,
    predictor: RetentionPredictor,
    candidate_embedding: Sequence[float],
    neighbors: Sequence[SimilarProfile],
    required_neighbors: int,
) -> tuple[Literal["completed", "insufficient_data"], PredictionValues | None, dict[str, Any]]:
    evidence_neighbors = neighbors[:EVIDENCE_MATCH_COUNT]
    likely_reason, confidence = _reason_and_confidence(evidence_neighbors)
    metric_neighbors = [neighbor for neighbor in neighbors if _is_metric_neighbor(neighbor)]

    if len(metric_neighbors) < required_neighbors:
        status: Literal["completed", "insufficient_data"] = "insufficient_data"
        values = None
        evidence: dict[str, Any] = {
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "status": status,
            "neighbors": _neighbor_evidence(evidence_neighbors),
        }
    else:
        status = "completed"
        try:
            values = await predictor.predict(
                candidate_embedding=candidate_embedding,
                neighbors=metric_neighbors,
            )
        except ValueError as exc:
            raise PredictionCalculationError(
                "predictor failed to calculate metrics"
            ) from exc
        values = replace(
            values,
            likely_reason=likely_reason,
            confidence=confidence,
        )
        evidence = {
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "status": status,
            "neighbors": _neighbor_evidence(evidence_neighbors),
            "likely_reason": likely_reason,
            "confidence": confidence,
        }
        if values.evidence:
            evidence["prediction"] = dict(values.evidence)

    return status, values, evidence


def _create_prediction_record(
    *,
    employee_id: uuid.UUID,
    resume_id: uuid.UUID,
    values: PredictionValues | None,
    evidence: dict[str, Any],
    vacancy_id: uuid.UUID | None = None,
) -> Prediction:
    return Prediction(
        id=uuid.uuid4(),
        employee_id=employee_id,
        resume_id=resume_id,
        vacancy_id=vacancy_id,
        predicted_tenure=(
            None
            if values is None
            else _rounded_decimal(values.predicted_tenure, 2)
        ),
        risk_score=None if values is None else _rounded_decimal(values.risk_score, 4),
        confidence=None if values is None else _rounded_decimal(values.confidence, 4),
        likely_reason=None if values is None else values.likely_reason,
        evidence=evidence,
        model_version=None if values is None else values.model_version,
    )


async def _persist_prediction(
    session: AsyncSession,
    *,
    prediction: Prediction,
    neighbors: Sequence[SimilarProfile],
) -> None:
    session.add(prediction)

    try:
        await session.flush()
        session.add_all(
            PredictionMatch(
                id=uuid.uuid4(),
                prediction_id=prediction.id,
                matched_employee_id=neighbor.employee_id,
                similarity=_rounded_decimal(neighbor.similarity, 4),
                matched_exit_reason=neighbor.exit_reason,
            )
            for neighbor in neighbors
        )
        await session.flush()
    except SQLAlchemyError as exc:
        await session.rollback()
        raise PredictionPersistenceError(
            "failed to persist prediction and prediction matches"
        ) from exc


async def create_prediction(
    session: AsyncSession,
    *,
    auth_context: AuthorizedTenantContext,
    employee_id: uuid.UUID,
    resume_id: uuid.UUID,
    predictor: RetentionPredictor,
    neighbor_limit: int = DEFAULT_NEIGHBOR_LIMIT,
    minimum_neighbors: int | None = DEFAULT_MINIMUM_NEIGHBORS,
    candidate_embedding: Sequence[float] | None = None,
    vacancy_id: uuid.UUID | None = None,
) -> PredictionRunResult:
    """Create one immutable prediction using only the caller's tenant history.

    ``vacancy_id`` is stored with the prediction. The employee, the resume and
    the vacancy must all belong to the caller's tenant; otherwise
    ``TenantResourceNotFoundError`` is raised and nothing is written.
    """
    required_neighbors = _validate_prediction_request(
        neighbor_limit=neighbor_limit,
        minimum_neighbors=minimum_neighbors,
    )
    resume = await _load_prediction_resume(
        session,
        auth_context=auth_context,
        employee_id=employee_id,
        resume_id=resume_id,
    )
    if vacancy_id is not None:
        await require_tenant_vacancy(
            session,
            auth_context=auth_context,
            vacancy_id=vacancy_id,
        )
    source_embedding = resume.embedding if candidate_embedding is None else candidate_embedding
    # A stored vector is a list or a numpy array, depending on the pgvector
    # version, and "not array" raises for an array. Work with a plain list.
    resolved_embedding = [] if source_embedding is None else [float(value) for value in source_embedding]
    if not resolved_embedding:
        raise ValueError("candidate_embedding must not be empty")
    if not any(value != 0 for value in resolved_embedding):
        raise ValueError("candidate_embedding must not be a zero vector")
    if len(resolved_embedding) != len(resume.embedding):
        raise ValueError("candidate_embedding must match the resume embedding dimension")

    neighbors = await find_similar_profiles(
        session,
        tenant_id=auth_context.tenant_id,
        candidate_embedding=resolved_embedding,
        limit=neighbor_limit,
        candidate_employee_id=employee_id,
        profile_text_version=resume.profile_text_version,
        embedding_model=resume.embedding_model,
    )
    status, values, evidence = await _run_prediction(
        predictor=predictor,
        candidate_embedding=resolved_embedding,
        neighbors=neighbors,
        required_neighbors=required_neighbors,
    )

    prediction = _create_prediction_record(
        employee_id=employee_id,
        resume_id=resume_id,
        vacancy_id=vacancy_id,
        values=values,
        evidence=evidence,
    )
    await _persist_prediction(
        session,
        prediction=prediction,
        neighbors=neighbors,
    )

    return PredictionRunResult(
        status=status,
        prediction=prediction,
        neighbors=tuple(neighbors),
    )
