"""Model 2 prediction endpoints."""
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WRITE_ROLES, AuthenticatedRoute, get_tenant_context, require_role
from app.core.errors import InvalidRequestError, NotFoundError, PersistenceError
from app.db.models import Employee, Prediction
from app.db.session import get_db
from app.schemas.errors import ErrorResponse
from app.schemas.prediction import Model2PredictionApiRequest, Model2PredictionResponse
from app.schemas.prediction_examples import (
    COMPLETED_RESPONSE_EXAMPLE,
    FORBIDDEN_EXAMPLE,
    NOT_FOUND_EXAMPLES,
    PERSISTENCE_ERROR_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLES,
    REQUEST_EXAMPLES,
    UNAUTHORIZED_EXAMPLE,
    VALIDATION_ERROR_EXAMPLES,
)
from app.services.prediction_service import (
    DEFAULT_MINIMUM_NEIGHBORS,
    DEFAULT_NEIGHBOR_LIMIT,
    EVIDENCE_MATCH_COUNT,
    AuthorizedTenantContext,
    PredictionPersistenceError,
    TenantResourceNotFoundError,
    WeightedRetentionPredictor,
    create_prediction,
)

MODEL2_TAG = "Model 2"

POST_PREDICTION_DESCRIPTION = f"""
**Debug endpoint.** It is served only when the API is started with
`ENABLE_MODEL2_DEBUG_ENDPOINT=true`; otherwise the route does not exist. The
product path is `POST /api/v1/resumes/upload`, where the vector comes from
the resume.

Invoke Model 2 and atomically persist an immutable prediction record.

The organisation is the tenant of the access token; the body has no tenant
field. Roles `admin` and `hr_manager` may call this endpoint.

1. Checks that `employee_id`, its `resume_id` and `vacancy_id` belong to the
   caller's tenant; otherwise 404 `NOT_FOUND`, whether the record belongs to
   another tenant or does not exist.
2. Finds up to {DEFAULT_NEIGHBOR_LIMIT} eligible historical profiles of the
   same tenant by cosine similarity to `candidate_embedding`.
3. With at least {DEFAULT_MINIMUM_NEIGHBORS} profiles returns `completed` with
   metrics; otherwise `insufficient_data` with all metrics `null`.
4. Saves a new `predictions` row, with its vacancy, and one
   `prediction_matches` row per match in one transaction. Repeating a request
   creates another record; earlier records are never changed.

`evidence.neighbors` contains the top {EVIDENCE_MATCH_COUNT} matches. The
request examples use the demo dataset created by `scripts/demo_model2.py`.
"""

_PERSISTENCE_ERROR_MESSAGE = "Prediction and evidence could not be saved atomically."

# Responses every authenticated endpoint can return.
AUTH_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {
        "model": ErrorResponse,
        "description": "UNAUTHORIZED: the access token is missing, invalid or expired.",
        "content": {"application/json": {"example": UNAUTHORIZED_EXAMPLE}},
    },
}

FORBIDDEN_RESPONSE: dict[int | str, dict[str, Any]] = {
    403: {
        "model": ErrorResponse,
        "description": "FORBIDDEN: the role in the token may not create data.",
        "content": {"application/json": {"example": FORBIDDEN_EXAMPLE}},
    },
}

router = APIRouter(prefix="/predictions", tags=[MODEL2_TAG], route_class=AuthenticatedRoute)
# Served only when ENABLE_MODEL2_DEBUG_ENDPOINT is on; see app/api/v1/router.py.
debug_router = APIRouter(prefix="/predictions", tags=[MODEL2_TAG], route_class=AuthenticatedRoute)


def to_prediction_response(prediction: Prediction) -> Model2PredictionResponse:
    """Build the public DTO of a stored prediction.

    Every endpoint that returns a prediction uses this function, so a record
    reads the same wherever it is shown.
    """

    def as_float(value: Any) -> float | None:
        return None if value is None else float(value)

    evidence = dict(prediction.evidence or {})
    if prediction.vacancy_id is not None:
        evidence["vacancy_id"] = str(prediction.vacancy_id)
    evidence["model_version"] = prediction.model_version
    return Model2PredictionResponse.model_validate(
        {
            "prediction_id": prediction.id,
            "status": evidence.get("status", "completed"),
            "predicted_tenure": as_float(prediction.predicted_tenure),
            "risk_score": as_float(prediction.risk_score),
            "likely_reason": prediction.likely_reason,
            "evidence": evidence,
            "confidence": as_float(prediction.confidence),
        }
    )


@debug_router.post(
    "/test-model2",
    response_model=Model2PredictionResponse,
    summary="Debug: run Model 2 on a supplied vector and persist the prediction",
    description=POST_PREDICTION_DESCRIPTION,
    response_description=(
        "Prediction with status completed (all metrics set) or "
        "insufficient_data (all metrics null)."
    ),
    dependencies=[Depends(require_role(*WRITE_ROLES))],
    responses={
        200: {
            "content": {"application/json": {"examples": PREDICTION_RESPONSE_EXAMPLES}},
        },
        **AUTH_ERROR_RESPONSES,
        **FORBIDDEN_RESPONSE,
        404: {
            "model": ErrorResponse,
            "description": (
                "NOT_FOUND: the employee, its resume or the vacancy does not "
                "exist for the caller's tenant. Nothing is persisted."
            ),
            "content": {
                "application/json": {
                    "examples": {name: NOT_FOUND_EXAMPLES[name] for name in ("employee", "vacancy")},
                },
            },
        },
        422: {
            "model": ErrorResponse,
            "description": (
                "VALIDATION_ERROR: missing or unknown fields (a tenant_id in "
                "the body is an unknown field), invalid UUIDs, an invalid or "
                "zero embedding, or a resume without a stored embedding. "
                "Nothing is persisted."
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
    tenant: AuthorizedTenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> Model2PredictionResponse:
    """Invoke Model 2 and atomically persist an immutable prediction record."""
    try:
        run = await create_prediction(
            db,
            auth_context=tenant,
            employee_id=payload.employee_id,
            resume_id=payload.resume_id,
            vacancy_id=payload.vacancy_id,
            predictor=WeightedRetentionPredictor(),
            candidate_embedding=payload.candidate_embedding,
        )
        await db.commit()
    except (PredictionPersistenceError, SQLAlchemyError) as exc:
        await db.rollback()
        raise PersistenceError(_PERSISTENCE_ERROR_MESSAGE) from exc
    except TenantResourceNotFoundError as exc:
        await db.rollback()
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise InvalidRequestError(str(exc)) from exc

    return to_prediction_response(run.prediction)


@router.get(
    "/{prediction_id}",
    response_model=Model2PredictionResponse,
    summary="Read a persisted prediction of the caller's tenant",
    response_description="The stored prediction, exactly as the POST that created it returned it.",
    responses={
        200: {
            "content": {"application/json": {"example": COMPLETED_RESPONSE_EXAMPLE}},
        },
        **AUTH_ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "NOT_FOUND: the prediction does not exist or belongs to another tenant.",
            "content": {
                "application/json": {"example": NOT_FOUND_EXAMPLES["prediction"]["value"]},
            },
        },
        422: {
            "model": ErrorResponse,
            "description": "VALIDATION_ERROR: prediction_id is not a UUID.",
        },
    },
)
async def get_prediction(
    prediction_id: uuid.UUID,
    tenant: AuthorizedTenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> Model2PredictionResponse:
    """Read one immutable prediction record of the caller's tenant.

    A prediction of another tenant is reported as 404, so its existence is
    not disclosed.
    """
    prediction = await db.scalar(
        select(Prediction)
        .join(Prediction.employee)
        .where(
            Prediction.id == prediction_id,
            Employee.tenant_id == tenant.tenant_id,
        )
    )
    if prediction is None:
        raise NotFoundError("Prediction not found for the authorized tenant.")
    return to_prediction_response(prediction)
