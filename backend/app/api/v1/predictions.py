"""Model 2 prediction endpoints."""
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidRequestError, NotFoundError, PersistenceError
from app.db.models import Employee, Prediction
from app.db.session import get_db
from app.schemas.errors import ErrorResponse
from app.schemas.prediction import Model2PredictionApiRequest, Model2PredictionResponse
from app.schemas.prediction_examples import (
    COMPLETED_RESPONSE_EXAMPLE,
    NOT_FOUND_EXAMPLE,
    PERSISTENCE_ERROR_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLES,
    REQUEST_EXAMPLES,
    VALIDATION_ERROR_EXAMPLES,
)
from app.services.prediction_service import (
    DEFAULT_MINIMUM_NEIGHBORS,
    DEFAULT_NEIGHBOR_LIMIT,
    EVIDENCE_MATCH_COUNT,
    AuthorizedTenantContext,
    PredictionPersistenceError,
    WeightedRetentionPredictor,
    create_prediction,
)

MODEL2_TAG = "Model 2"

POST_PREDICTION_DESCRIPTION = f"""
Invoke Model 2 and atomically persist an immutable prediction record.

1. Checks that `employee_id` belongs to `tenant_id` and `resume_id` to the
   employee; otherwise 422 `VALIDATION_ERROR`.
2. Finds up to {DEFAULT_NEIGHBOR_LIMIT} eligible historical profiles of the
   same tenant by cosine similarity to `candidate_embedding`.
3. With at least {DEFAULT_MINIMUM_NEIGHBORS} profiles returns `completed` with
   metrics; otherwise `insufficient_data` with all metrics `null`.
4. Saves a new `predictions` row and one `prediction_matches` row per match in
   one transaction. Repeating a request creates another record; earlier
   records are never changed.

`evidence.neighbors` contains the top {EVIDENCE_MATCH_COUNT} matches. The
request examples use the demo dataset created by `scripts/demo_model2.py`.
"""

_PERSISTENCE_ERROR_MESSAGE = "Prediction and evidence could not be saved atomically."

_STORED_COMPLETED_EXAMPLE = {
    **COMPLETED_RESPONSE_EXAMPLE,
    "evidence": {
        key: value
        for key, value in COMPLETED_RESPONSE_EXAMPLE["evidence"].items()
        if key not in {"vacancy_id", "model_version"}
    },
}

router = APIRouter(prefix="/predictions", tags=[MODEL2_TAG])


def _prediction_response(
    prediction: Prediction,
    *,
    status: str,
    evidence: dict[str, Any],
) -> Model2PredictionResponse:
    """Build the public DTO from a stored prediction record."""

    def as_float(value: Any) -> float | None:
        return None if value is None else float(value)

    return Model2PredictionResponse.model_validate(
        {
            "prediction_id": prediction.id,
            "status": status,
            "predicted_tenure": as_float(prediction.predicted_tenure),
            "risk_score": as_float(prediction.risk_score),
            "likely_reason": prediction.likely_reason,
            "evidence": evidence,
            "confidence": as_float(prediction.confidence),
        }
    )


@router.post(
    "/test-model2",
    response_model=Model2PredictionResponse,
    summary="Run Model 2 for a candidate and persist the prediction",
    description=POST_PREDICTION_DESCRIPTION,
    response_description=(
        "Prediction with status completed (all metrics set) or "
        "insufficient_data (all metrics null)."
    ),
    responses={
        200: {
            "content": {"application/json": {"examples": PREDICTION_RESPONSE_EXAMPLES}},
        },
        422: {
            "model": ErrorResponse,
            "description": (
                "VALIDATION_ERROR: missing or unknown fields, invalid UUIDs, "
                "an invalid or zero embedding, or an employee/resume that does "
                "not belong to the tenant. Nothing is persisted."
            ),
            "content": {"application/json": {"examples": VALIDATION_ERROR_EXAMPLES}},
        },
        503: {
            "model": ErrorResponse,
            "description": (
                "PERSISTENCE_ERROR: the prediction and its matches could not "
                "be saved atomically; the transaction was rolled back."
            ),
            "content": {"application/json": {"example": PERSISTENCE_ERROR_EXAMPLE}},
        },
    },
)
async def test_model2_prediction(
    payload: Annotated[
        Model2PredictionApiRequest,
        Body(openapi_examples=REQUEST_EXAMPLES),
    ],
    db: AsyncSession = Depends(get_db),
) -> Model2PredictionResponse:
    """Invoke Model 2 and atomically persist an immutable prediction record."""
    try:
        run = await create_prediction(
            db,
            auth_context=AuthorizedTenantContext(tenant_id=payload.tenant_id),
            employee_id=payload.employee_id,
            resume_id=payload.resume_id,
            predictor=WeightedRetentionPredictor(),
            candidate_embedding=payload.candidate_embedding,
        )
        await db.commit()
    except (PredictionPersistenceError, SQLAlchemyError) as exc:
        await db.rollback()
        raise PersistenceError(_PERSISTENCE_ERROR_MESSAGE) from exc
    except (LookupError, ValueError) as exc:
        await db.rollback()
        raise InvalidRequestError(str(exc)) from exc

    evidence = dict(run.prediction.evidence or {})
    evidence["vacancy_id"] = str(payload.vacancy_id)
    evidence.setdefault("model_version", run.prediction.model_version)
    return _prediction_response(run.prediction, status=run.status, evidence=evidence)


@router.get(
    "/{prediction_id}",
    response_model=Model2PredictionResponse,
    summary="Read a persisted prediction of the tenant",
    response_description=(
        "The stored prediction. Stored evidence has no vacancy_id and "
        "model_version, because they are not persisted in the prototype."
    ),
    responses={
        200: {
            "content": {"application/json": {"example": _STORED_COMPLETED_EXAMPLE}},
        },
        404: {
            "model": ErrorResponse,
            "description": "NOT_FOUND: the prediction does not exist or belongs to another tenant.",
            "content": {"application/json": {"example": NOT_FOUND_EXAMPLE}},
        },
        422: {
            "model": ErrorResponse,
            "description": "VALIDATION_ERROR: invalid UUID or missing tenant_id.",
        },
    },
)
async def get_prediction(
    prediction_id: uuid.UUID,
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Model2PredictionResponse:
    """Read one immutable tenant-scoped prediction record.

    A prediction of another tenant is reported as 404, so its existence is
    not disclosed.
    """
    prediction = await db.scalar(
        select(Prediction)
        .join(Prediction.employee)
        .where(
            Prediction.id == prediction_id,
            Employee.tenant_id == tenant_id,
        )
    )
    if prediction is None:
        raise NotFoundError("Prediction not found for the authorized tenant.")

    evidence = dict(prediction.evidence or {})
    return _prediction_response(
        prediction,
        status=evidence.get("status", "completed"),
        evidence=evidence,
    )
