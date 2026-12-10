"""Stable demo identifiers and OpenAPI examples for the Model 2 contract.

The identifiers match the dataset created by ``scripts/demo_model2.py``, so
the request examples in Swagger UI ("Try it out") work against a local
database after the demo has been run once. The caller's organisation comes
from the access token: authorize in Swagger UI with a token of the
organisation each example names (``python -m scripts.dev_token``).
"""
from __future__ import annotations

import uuid
from typing import Any

from app.schemas.prediction import EMBEDDING_DIMENSION


def demo_uuid(code: str) -> uuid.UUID:
    """Return a readable, stable demo UUID such as ``de000000-...-00000000a100``."""
    return uuid.UUID(f"de000000-0000-4000-8000-{code.rjust(12, '0')}")


# Tenants
DEMO_TENANT_A_ID = demo_uuid("a000")
DEMO_TENANT_B_ID = demo_uuid("b000")
DEMO_TENANT_A_NAME = "demo-model2-org-a"
DEMO_TENANT_B_NAME = "demo-model2-org-b"

# Candidates (one per tenant)
DEMO_CANDIDATE_A_EMPLOYEE_ID = demo_uuid("a100")
DEMO_CANDIDATE_A_RESUME_ID = demo_uuid("a200")
DEMO_CANDIDATE_B_EMPLOYEE_ID = demo_uuid("b100")
DEMO_CANDIDATE_B_RESUME_ID = demo_uuid("b200")

# Vacancies. A vacancy belongs to one tenant, like every other record.
DEMO_VACANCY_A1_ID = demo_uuid("c001")
DEMO_VACANCY_A2_ID = demo_uuid("c002")
DEMO_VACANCY_B1_ID = demo_uuid("c101")

# Both demo candidates use the first basis vector as their profile vector.
DEMO_CANDIDATE_EMBEDDING: list[float] = [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)


def _request(employee_id: uuid.UUID, resume_id: uuid.UUID, vacancy_id: uuid.UUID) -> dict[str, Any]:
    return {
        "employee_id": str(employee_id),
        "resume_id": str(resume_id),
        "vacancy_id": str(vacancy_id),
        "candidate_embedding": DEMO_CANDIDATE_EMBEDDING,
    }


REQUEST_EXAMPLES: dict[str, dict[str, Any]] = {
    "completed": {
        "summary": "Enough history: demo organisation A",
        "description": (
            "Send with a token of organisation A. It has 6 eligible "
            "historical profiles, so all metrics are calculated."
        ),
        "value": _request(
            DEMO_CANDIDATE_A_EMPLOYEE_ID,
            DEMO_CANDIDATE_A_RESUME_ID,
            DEMO_VACANCY_A1_ID,
        ),
    },
    "insufficient_data": {
        "summary": "Too little history: demo organisation B",
        "description": (
            "Send with a token of organisation B. It has only 2 eligible "
            "historical profiles (fewer than N=3), so the result is "
            "insufficient_data."
        ),
        "value": _request(
            DEMO_CANDIDATE_B_EMPLOYEE_ID,
            DEMO_CANDIDATE_B_RESUME_ID,
            DEMO_VACANCY_B1_ID,
        ),
    },
    "other_tenant_candidate": {
        "summary": "Not found: candidate of another organisation",
        "description": (
            "Send with a token of organisation B. The candidate belongs to "
            "organisation A, so the answer is 404 NOT_FOUND, the same as for "
            "an employee that does not exist."
        ),
        "value": _request(
            DEMO_CANDIDATE_A_EMPLOYEE_ID,
            DEMO_CANDIDATE_A_RESUME_ID,
            DEMO_VACANCY_B1_ID,
        ),
    },
}


def _neighbor(rank: int, code: str, similarity: float, reason: str) -> dict[str, Any]:
    return {
        "rank": rank,
        "employee_id": str(demo_uuid(code)),
        "similarity": similarity,
        "matched_exit_reason": reason,
    }


COMPLETED_RESPONSE_EXAMPLE: dict[str, Any] = {
    "prediction_id": "876029d3-5a56-4ee3-8874-5c7fec2f237c",
    "status": "completed",
    "predicted_tenure": 17.6,
    "risk_score": 0.5256,
    "likely_reason": "relocation",
    "evidence": {
        "schema_version": "prediction-evidence-v1",
        "status": "completed",
        "neighbors": [
            _neighbor(1, "a101", 0.96, "relocation"),
            _neighbor(2, "a102", 0.9231, "relocation"),
            _neighbor(3, "a103", 0.8, "management"),
            _neighbor(4, "a104", 0.7241, "career_growth"),
            _neighbor(5, "a105", 0.6, "compensation"),
        ],
        "likely_reason": "relocation",
        "confidence": 0.4007,
        "vacancy_id": str(DEMO_VACANCY_A1_ID),
        "model_version": "weighted-neighbors-v2",
    },
    "confidence": 0.4007,
}

INSUFFICIENT_DATA_RESPONSE_EXAMPLE: dict[str, Any] = {
    "prediction_id": "926bf751-7220-408a-86dc-2acee34bf2a5",
    "status": "insufficient_data",
    "predicted_tenure": None,
    "risk_score": None,
    "likely_reason": None,
    "evidence": {
        "schema_version": "prediction-evidence-v1",
        "status": "insufficient_data",
        "neighbors": [
            _neighbor(1, "b101", 1.0, "team_conflict"),
            _neighbor(2, "b102", 0.96, "team_conflict"),
        ],
        "vacancy_id": str(DEMO_VACANCY_B1_ID),
        "model_version": None,
    },
    "confidence": None,
}

PREDICTION_RESPONSE_EXAMPLES: dict[str, dict[str, Any]] = {
    "completed": {
        "summary": "completed",
        "value": COMPLETED_RESPONSE_EXAMPLE,
    },
    "insufficient_data": {
        "summary": "insufficient_data: metrics are null, never estimated",
        "value": INSUFFICIENT_DATA_RESPONSE_EXAMPLE,
    },
}


def _error(code: str, message: str, request_id: str, **extra: Any) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "request_id": request_id, **extra}}


VALIDATION_ERROR_EXAMPLES: dict[str, dict[str, Any]] = {
    "schema": {
        "summary": "Request schema violation (wrong vector length)",
        "value": _error(
            "VALIDATION_ERROR",
            "The request contains missing or invalid fields.",
            "0b9a1c52-7d3e-4f60-8e21-5a4c3b2d1e0f",
            details=[
                {
                    "type": "value_error",
                    "loc": ["body"],
                    "msg": (
                        "Value error, candidate_embedding must contain "
                        f"exactly {EMBEDDING_DIMENSION} values"
                    ),
                }
            ],
        ),
    },
    "tenant_in_body": {
        "summary": "tenant_id sent in the body",
        "description": "The tenant comes from the access token; the body may not name one.",
        "value": _error(
            "VALIDATION_ERROR",
            "The request contains missing or invalid fields.",
            "6e1f2a3b-4c5d-4e6f-8a7b-9c0d1e2f3a4b",
            details=[
                {
                    "type": "extra_forbidden",
                    "loc": ["body", "tenant_id"],
                    "msg": "Extra inputs are not permitted",
                }
            ],
        ),
    },
}

NOT_FOUND_EXAMPLES: dict[str, dict[str, Any]] = {
    "employee": {
        "summary": "Candidate of another organisation, or unknown employee_id",
        "value": _error(
            "NOT_FOUND",
            "Employee not found for the authorized tenant.",
            "4c3b2a19-0f8e-4d7c-9b6a-5f4e3d2c1b0a",
        ),
    },
    "vacancy": {
        "summary": "Vacancy of another organisation, or unknown vacancy_id",
        "value": _error(
            "NOT_FOUND",
            "Vacancy not found for the authorized tenant.",
            "7a6b5c4d-3e2f-4a1b-8c9d-0e1f2a3b4c5d",
        ),
    },
    "prediction": {
        "summary": "Prediction of another organisation, or unknown prediction_id",
        "value": _error(
            "NOT_FOUND",
            "Prediction not found for the authorized tenant.",
            "5d4c3b2a-1f0e-4d9c-8b7a-6f5e4d3c2b1a",
        ),
    },
}

UNAUTHORIZED_EXAMPLE: dict[str, Any] = _error(
    "UNAUTHORIZED",
    "An access token is required.",
    "2f1e0d9c-8b7a-4695-a4b3-c2d1e0f9a8b7",
)

FORBIDDEN_EXAMPLE: dict[str, Any] = _error(
    "FORBIDDEN",
    "Your role does not allow this operation.",
    "3a2b1c0d-9e8f-4a7b-b6c5-d4e3f2a1b0c9",
)

PERSISTENCE_ERROR_EXAMPLE: dict[str, Any] = _error(
    "PERSISTENCE_ERROR",
    "Prediction and evidence could not be saved atomically.",
    "9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
)
