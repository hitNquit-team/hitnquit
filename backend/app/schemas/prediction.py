from __future__ import annotations

import math
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    model_validator,
)

from app.services.prediction_service import (
    DEFAULT_MINIMUM_NEIGHBORS,
    DEFAULT_NEIGHBOR_LIMIT,
    EARLY_EXIT_HORIZON_MONTHS,
    EVIDENCE_MATCH_COUNT,
    EVIDENCE_SCHEMA_VERSION,
    PREDICTOR_MODEL_VERSION,
)


EMBEDDING_DIMENSION = 384


class Model2PredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    tenant_id: uuid.UUID = Field(
        ...,
        description=(
            "Organisation (tenant) whose historical profiles are searched. "
            "Profiles, matches and evidence of other tenants are never used "
            "or returned."
        ),
    )
    candidate_embedding: list[float] = Field(
        ...,
        validation_alias=AliasChoices(
            "candidate_embedding",
            "embedding",
            "profile_vector",
            "input_vector",
            "profile",
            "candidate_profile_vector",
        ),
        description=(
            f"Candidate profile vector from Model 1: exactly {EMBEDDING_DIMENSION} "
            "finite numbers in [-1, 1], not all zero "
            "(sentence-transformers/all-MiniLM-L6-v2, L2-normalized). "
            "Similarity is cosine, so the length of the vector does not affect "
            "results. Its dimension must match the stored resume embedding. "
            "Not persisted in the prototype."
        ),
    )
    vacancy_id: uuid.UUID = Field(
        ...,
        validation_alias=AliasChoices(
            "vacancy_id",
            "job_id",
            "job_reference",
            "vacancy_reference",
        ),
        description=(
            "Vacancy for which tenure and risk are evaluated. Echoed as "
            "evidence.vacancy_id in the POST response; not persisted in the "
            "prototype."
        ),
    )
    candidate_profile: dict[str, Any] | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "candidate_profile",
            "input_profile",
            "approved_profile",
        ),
        description=(
            "Optional normalized candidate profile metadata. Accepted for "
            "forward compatibility; not used by Model 2 and not persisted in "
            "the prototype. When candidate_embedding is omitted, it is read "
            "from candidate_profile.candidate_embedding or "
            "candidate_profile.embedding."
        ),
    )
    employee_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Candidate employee of the same tenant; excluded from the "
            "historical similarity search. Required by "
            "POST /api/v1/predictions/test-model2."
        ),
    )
    resume_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Resume of employee_id that the persisted prediction references. "
            "Required by POST /api/v1/predictions/test-model2."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def extract_embedding_from_profile(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        data = dict(values)
        if not any(
            name in data
            for name in (
                "candidate_embedding",
                "embedding",
                "profile_vector",
                "input_vector",
                "profile",
                "candidate_profile_vector",
            )
        ):
            profile = (
                data.get("candidate_profile")
                or data.get("input_profile")
                or data.get("approved_profile")
                or data.get("profile")
            )
            if isinstance(profile, dict):
                for name in (
                    "candidate_embedding",
                    "embedding",
                    "profile_vector",
                    "input_vector",
                ):
                    if name in profile:
                        data["candidate_embedding"] = profile[name]
                        break
        data.pop("input_profile", None)
        return data

    @model_validator(mode="after")
    def validate_embedding(self) -> "Model2PredictionRequest":
        if len(self.candidate_embedding) != EMBEDDING_DIMENSION:
            raise ValueError(
                f"candidate_embedding must contain exactly {EMBEDDING_DIMENSION} values"
            )
        if any(
            isinstance(value, bool)
            or not math.isfinite(value)
            or value < -1.0
            or value > 1.0
            for value in self.candidate_embedding
        ):
            raise ValueError(
                "candidate_embedding values must be finite numbers between -1 and 1"
            )
        if not any(value != 0.0 for value in self.candidate_embedding):
            raise ValueError("candidate_embedding must not be a zero vector")
        return self


class Model2PredictionApiRequest(Model2PredictionRequest):
    """Request body of POST /api/v1/predictions/test-model2.

    The persisted prototype always stores a prediction against a known
    candidate employee and resume, so both identifiers are required here.
    """

    employee_id: uuid.UUID = Field(
        ...,
        description=(
            "Candidate employee of the same tenant; excluded from the "
            "historical similarity search. An employee of another tenant is "
            "rejected with 422 VALIDATION_ERROR."
        ),
    )
    resume_id: uuid.UUID = Field(
        ...,
        description=(
            "Resume of employee_id that the persisted prediction references. "
            "It must have a stored embedding."
        ),
    )


_ELIGIBLE_PROFILE_RULE = (
    "An eligible historical profile belongs to the requested tenant, is not "
    "the candidate, has a non-zero resume embedding with positive cosine "
    "similarity, a known tenure_months >= 0 and a latest non-empty exit "
    "feedback reason."
)

EVIDENCE_NEIGHBOR_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["rank", "employee_id", "similarity", "matched_exit_reason"],
    "properties": {
        "rank": {
            "type": "integer",
            "minimum": 1,
            "description": "1-based position by descending cosine similarity.",
        },
        "employee_id": {
            "type": "string",
            "format": "uuid",
            "description": "Historical employee of the requested tenant.",
        },
        "similarity": {
            "type": "number",
            "exclusiveMinimum": 0,
            "maximum": 1,
            "description": (
                "Cosine similarity (1 - cosine distance), dimensionless, "
                "rounded to 4 decimals."
            ),
        },
        "matched_exit_reason": {
            "type": "string",
            "description": "Latest non-empty exit feedback reason of the matched employee.",
        },
    },
    "additionalProperties": False,
}

EVIDENCE_JSON_SCHEMA: dict[str, Any] = {
    "title": "PredictionEvidenceV1",
    "type": "object",
    "required": ["schema_version", "status", "neighbors"],
    "properties": {
        "schema_version": {
            "type": "string",
            "enum": [EVIDENCE_SCHEMA_VERSION],
            "description": "Version of this evidence structure.",
        },
        "status": {
            "type": "string",
            "enum": ["completed", "insufficient_data"],
            "description": "Same value as the top-level status.",
        },
        "neighbors": {
            "type": "array",
            "maxItems": EVIDENCE_MATCH_COUNT,
            "items": EVIDENCE_NEIGHBOR_JSON_SCHEMA,
            "description": (
                f"Top {EVIDENCE_MATCH_COUNT} supporting matches ordered by "
                "rank. For insufficient_data it lists the eligible profiles "
                f"that were found (0 to {DEFAULT_MINIMUM_NEIGHBORS - 1}). "
                f"All matches (up to {DEFAULT_NEIGHBOR_LIMIT}) are persisted "
                "in prediction_matches."
            ),
        },
        "likely_reason": {
            "type": ["string", "null"],
            "description": "Same value as the top-level likely_reason. Only for completed.",
        },
        "confidence": {
            "type": ["number", "null"],
            "minimum": 0,
            "maximum": 1,
            "description": "Same value as the top-level confidence. Only for completed.",
        },
        "prediction": {
            "type": "object",
            "additionalProperties": True,
            "description": "Optional predictor-specific details. Not emitted by weighted-neighbors-v1.",
        },
        "vacancy_id": {
            "type": "string",
            "format": "uuid",
            "description": "Echo of the request vacancy_id. POST response only; not persisted.",
        },
        "model_version": {
            "type": ["string", "null"],
            "description": (
                f"Predictor version, currently {PREDICTOR_MODEL_VERSION}; "
                "null for insufficient_data. POST response only."
            ),
        },
    },
    "additionalProperties": True,
    "description": (
        f"Explanation of the prediction ({EVIDENCE_SCHEMA_VERSION}). "
        "Metric values (predicted_tenure, risk_score) are never placed in "
        "evidence. " + _ELIGIBLE_PROFILE_RULE
    ),
}

PredictionEvidence = Annotated[dict[str, Any], WithJsonSchema(EVIDENCE_JSON_SCHEMA)]


class Model2PredictionResponse(BaseModel):
    prediction_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "ID of the persisted immutable prediction record. Use it with "
            "GET /api/v1/predictions/{prediction_id}."
        ),
    )
    status: Literal["completed", "insufficient_data"] = Field(
        description=(
            f"completed: at least N={DEFAULT_MINIMUM_NEIGHBORS} eligible "
            "historical profiles of the tenant were found and all metrics are "
            f"set. insufficient_data: fewer than {DEFAULT_MINIMUM_NEIGHBORS} "
            "were found; all metrics are null and are never estimated. Both "
            "outcomes return HTTP 200 and are persisted. "
            + _ELIGIBLE_PROFILE_RULE
        ),
    )
    predicted_tenure: float | None = Field(
        default=None,
        description=(
            "Predicted tenure in months: similarity-weighted mean tenure of "
            f"up to K={DEFAULT_NEIGHBOR_LIMIT} nearest eligible profiles, "
            "rounded to 2 decimals. null for insufficient_data."
        ),
        examples=[17.6],
    )
    risk_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Early-exit risk, a dimensionless share in [0, 1]: "
            "similarity-weighted share of the nearest eligible profiles whose "
            f"tenure was <= {EARLY_EXIT_HORIZON_MONTHS} months, rounded to 4 "
            "decimals. It is not a calibrated probability. null for "
            "insufficient_data."
        ),
        examples=[0.5256],
    )
    likely_reason: str | None = Field(
        default=None,
        description=(
            "Exit reason with the largest summed similarity among the top "
            f"{EVIDENCE_MATCH_COUNT} matches; ties go to the higher-ranked "
            "reason, then alphabetical order. Free text from exit feedback. "
            "null for insufficient_data."
        ),
        examples=["relocation"],
    )
    evidence: PredictionEvidence = Field(
        ...,
        description="Supporting matches and explanation (prediction-evidence-v1).",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Dimensionless score in [0, 1]: mean similarity of the top "
            f"(up to {EVIDENCE_MATCH_COUNT}) matches multiplied by the "
            "similarity-weighted share of likely_reason among them, rounded "
            "to 4 decimals. It is not a calibrated probability. null for "
            "insufficient_data."
        ),
        examples=[0.3766],
    )


ErrorCode = Literal["VALIDATION_ERROR", "NOT_FOUND", "PERSISTENCE_ERROR"]


class ApiError(BaseModel):
    code: ErrorCode = Field(
        description=(
            "VALIDATION_ERROR (422): invalid request, or employee/resume outside "
            "the tenant. NOT_FOUND (404): no such prediction for the tenant. "
            "PERSISTENCE_ERROR (503): prediction and matches were not saved; "
            "nothing was written."
        ),
    )
    message: str = Field(description="Human-readable explanation.")
    request_id: uuid.UUID = Field(description="Unique ID of this error response.")
    details: list[dict[str, Any]] | None = Field(
        default=None,
        description=(
            "Field-level errors (loc, msg, type). Present only when the "
            "request failed schema validation."
        ),
    )


class ErrorResponse(BaseModel):
    """Error envelope shared by all /api/v1 endpoints."""

    error: ApiError


PredictionRequest = Model2PredictionRequest
PredictionResponse = Model2PredictionResponse
PredictionTestRequest = Model2PredictionRequest
PredictionTestResponse = Model2PredictionResponse
