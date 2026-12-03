from contextlib import asynccontextmanager
from typing import Annotated, Any
import uuid

from fastapi import Body, FastAPI, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db.session import engine, get_db
from app.schemas.prediction import (
    ErrorResponse,
    Model2PredictionApiRequest,
    Model2PredictionResponse,
)
from app.schemas.prediction_examples import (
    COMPLETED_RESPONSE_EXAMPLE,
    NOT_FOUND_EXAMPLE,
    PERSISTENCE_ERROR_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLES,
    REQUEST_EXAMPLES,
    VALIDATION_ERROR_EXAMPLES,
)
from app.services.prediction_service import (
    AuthorizedTenantContext,
    DEFAULT_MINIMUM_NEIGHBORS,
    DEFAULT_NEIGHBOR_LIMIT,
    EVIDENCE_MATCH_COUNT,
    PredictionPersistenceError,
    WeightedRetentionPredictor,
    create_prediction,
)
from app.db.models import Employee, Prediction

API_VERSION = "0.1.0"
MODEL2_TAG = "Model 2"

API_DESCRIPTION = f"""
Prototype API of Hit&Quit (EP-01). Model 2 compares a candidate profile
vector with historical employee profiles **of the same organisation (tenant)**
and estimates tenure and early-exit risk with supporting matches.

* Search: cosine similarity over pgvector, scoped to `tenant_id`;
  up to K={DEFAULT_NEIGHBOR_LIMIT} eligible historical profiles are used.
* At least N={DEFAULT_MINIMUM_NEIGHBORS} eligible profiles are needed; otherwise
  the response is `insufficient_data` with all metrics `null`.
* Units: `predicted_tenure` in months; `risk_score`, `confidence` and
  `similarity` are dimensionless values in [0, 1].
* Every accepted prediction request creates a new immutable record in
  `predictions` plus its matches in `prediction_matches`.
* Errors on `/api/v1` share one envelope:
  `{{"error": {{"code", "message", "request_id"}}}}`.

The prediction is decision support only and must not be the sole basis
for a hiring decision. Human-readable contract: `docs/model2/CONTRACT.md`.
"""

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

OPENAPI_TAGS = [
    {
        "name": MODEL2_TAG,
        "description": "Tenant-scoped similarity search and retention prediction.",
    },
    {"name": "System", "description": "Service health."},
]

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    yield
    # Shutdown (коректне закриття пулу підключень)
    await engine.dispose()

app = FastAPI(
    title="Hit&Quit API",
    version=API_VERSION,
    description=API_DESCRIPTION,
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)


def _error_content(
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": str(uuid.uuid4()),
    }
    if details is not None:
        error["details"] = details
    return {"error": error}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=_error_content(
            "VALIDATION_ERROR",
            "The prediction request contains missing or invalid fields.",
            jsonable_encoder(exc.errors()),
        ),
    )


@app.exception_handler(StarletteHTTPException)
async def api_error_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    """Wrap API errors raised with a {code, message} detail in the shared envelope."""
    detail = exc.detail
    if isinstance(detail, dict) and {"code", "message"} <= detail.keys():
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_content(str(detail["code"]), str(detail["message"])),
            headers=exc.headers,
        )
    return await http_exception_handler(request, exc)


@app.get("/health", tags=["System"], summary="Check API and database connectivity")
async def health_check(db: AsyncSession = Depends(get_db)):
    try:
        # Виконуємо мінімальний запит для перевірки реального зв'язку з БД
        await db.execute(text("SELECT 1"))
        return {
            "status": "healthy",
            "database": "connected"
        }
    except Exception as e:
        # При відсутності зв'язку з БД повертаємо статус 503 Service Unavailable
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "unhealthy",
                "database": "disconnected",
                "error": str(e)
            }
        )


@app.post(
    "/api/v1/predictions/test-model2",
    response_model=Model2PredictionResponse,
    tags=[MODEL2_TAG],
    summary="Run Model 2 for a candidate and persist the prediction",
    description=POST_PREDICTION_DESCRIPTION,
    response_description=(
        "Prediction with status completed (all metrics set) or "
        "insufficient_data (all metrics null)."
    ),
    responses={
        200: {
            "content": {
                "application/json": {"examples": PREDICTION_RESPONSE_EXAMPLES}
            },
        },
        422: {
            "model": ErrorResponse,
            "description": (
                "VALIDATION_ERROR: missing or unknown fields, invalid UUIDs, "
                "an invalid or zero embedding, or an employee/resume that does "
                "not belong to the tenant. Nothing is persisted."
            ),
            "content": {
                "application/json": {"examples": VALIDATION_ERROR_EXAMPLES}
            },
        },
        503: {
            "model": ErrorResponse,
            "description": (
                "PERSISTENCE_ERROR: the prediction and its matches could not "
                "be saved atomically; the transaction was rolled back."
            ),
            "content": {
                "application/json": {"example": PERSISTENCE_ERROR_EXAMPLE}
            },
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
    except PredictionPersistenceError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "PERSISTENCE_ERROR",
                "message": "Prediction and evidence could not be saved atomically.",
            },
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "PERSISTENCE_ERROR",
                "message": "Prediction and evidence could not be saved atomically.",
            },
        ) from exc
    except (LookupError, ValueError) as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "VALIDATION_ERROR",
                "message": str(exc),
            },
        ) from exc

    evidence = dict(run.prediction.evidence or {})
    evidence["vacancy_id"] = str(payload.vacancy_id)
    evidence.setdefault("model_version", run.prediction.model_version)

    return Model2PredictionResponse.model_validate({
        "prediction_id": run.prediction.id,
        "status": run.status,
        "predicted_tenure": (
            None if run.prediction.predicted_tenure is None
            else float(run.prediction.predicted_tenure)
        ),
        "risk_score": (
            None if run.prediction.risk_score is None
            else float(run.prediction.risk_score)
        ),
        "likely_reason": run.prediction.likely_reason,
        "evidence": evidence,
        "confidence": (
            None if run.prediction.confidence is None
            else float(run.prediction.confidence)
        ),
    })


_STORED_COMPLETED_EXAMPLE = {
    **COMPLETED_RESPONSE_EXAMPLE,
    "evidence": {
        key: value
        for key, value in COMPLETED_RESPONSE_EXAMPLE["evidence"].items()
        if key not in {"vacancy_id", "model_version"}
    },
}


@app.get(
    "/api/v1/predictions/{prediction_id}",
    response_model=Model2PredictionResponse,
    tags=[MODEL2_TAG],
    summary="Read a persisted prediction of the tenant",
    response_description=(
        "The stored prediction. Stored evidence has no vacancy_id and "
        "model_version, because they are not persisted in the prototype."
    ),
    responses={
        200: {
            "content": {
                "application/json": {"example": _STORED_COMPLETED_EXAMPLE}
            },
        },
        404: {
            "model": ErrorResponse,
            "description": (
                "NOT_FOUND: the prediction does not exist or belongs to "
                "another tenant."
            ),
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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "NOT_FOUND",
                "message": "Prediction not found for the authorized tenant.",
            },
        )

    evidence = dict(prediction.evidence or {})
    status_value = evidence.get("status", "completed")
    return Model2PredictionResponse.model_validate({
        "prediction_id": prediction.id,
        "status": status_value,
        "predicted_tenure": (
            None if prediction.predicted_tenure is None
            else float(prediction.predicted_tenure)
        ),
        "risk_score": (
            None if prediction.risk_score is None
            else float(prediction.risk_score)
        ),
        "likely_reason": prediction.likely_reason,
        "evidence": evidence,
        "confidence": (
            None if prediction.confidence is None
            else float(prediction.confidence)
        ),
    })
