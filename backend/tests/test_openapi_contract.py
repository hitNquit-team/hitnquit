"""Guard the documented Model 2 contract (OpenAPI) against silent drift.

These tests need no database: they inspect the generated OpenAPI document,
validate its examples against the Pydantic models and check the shared error
envelope with a stubbed session.
"""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.schemas.errors import ErrorResponse
from app.schemas.prediction import (
    Model2PredictionApiRequest,
    Model2PredictionResponse,
)
from app.schemas.prediction_examples import (
    FORBIDDEN_EXAMPLE,
    NOT_FOUND_EXAMPLES,
    PERSISTENCE_ERROR_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLES,
    REQUEST_EXAMPLES,
    UNAUTHORIZED_EXAMPLE,
    VALIDATION_ERROR_EXAMPLES,
)

POST_PATH = "/api/v1/predictions/test-model2"
GET_PATH = "/api/v1/predictions/{prediction_id}"
ERROR_REF = "#/components/schemas/ErrorResponse"


@pytest.fixture(scope="module")
def spec() -> dict:
    app.openapi_schema = None
    return app.openapi()


def _schema(spec: dict, name: str) -> dict:
    return spec["components"]["schemas"][name]


def test_post_documents_request_and_all_outcomes(spec: dict) -> None:
    operation = spec["paths"][POST_PATH]["post"]
    request = _schema(spec, "Model2PredictionApiRequest")

    # The tenant comes from the access token and is not a field of the request.
    assert set(request["required"]) == {
        "candidate_embedding",
        "vacancy_id",
        "employee_id",
        "resume_id",
    }
    assert "tenant_id" not in request["properties"]
    assert request["additionalProperties"] is False
    assert "384" in request["properties"]["candidate_embedding"]["description"]
    assert set(operation["requestBody"]["content"]["application/json"]["examples"]) == {
        "completed",
        "insufficient_data",
        "other_tenant_candidate",
    }
    assert set(operation["responses"]) == {"200", "401", "403", "404", "422", "503"}
    assert set(operation["responses"]["200"]["content"]["application/json"]["examples"]) == {
        "completed",
        "insufficient_data",
    }
    for code in ("401", "403", "404", "422", "503"):
        schema = operation["responses"][code]["content"]["application/json"]["schema"]
        assert schema == {"$ref": ERROR_REF}
    assert set(operation["responses"]["404"]["content"]["application/json"]["examples"]) == {
        "employee",
        "vacancy",
    }


def test_get_documents_not_found_and_validation_errors(spec: dict) -> None:
    operation = spec["paths"][GET_PATH]["get"]
    responses = operation["responses"]

    assert set(responses) == {"200", "401", "404", "422"}
    for code in ("401", "404", "422"):
        assert responses[code]["content"]["application/json"]["schema"] == {"$ref": ERROR_REF}
    # The tenant is not a parameter: only the path id is.
    assert [(item["in"], item["name"]) for item in operation["parameters"]] == [("path", "prediction_id")]


def test_api_v1_operations_require_a_bearer_token(spec: dict) -> None:
    schemes = spec["components"]["securitySchemes"]
    assert schemes == {
        "HTTPBearer": {
            "type": "http",
            "scheme": "bearer",
            "description": schemes["HTTPBearer"]["description"],
        }
    }

    for path, item in spec["paths"].items():
        for method, operation in item.items():
            secured = operation.get("security") == [{"HTTPBearer": []}]
            assert secured is path.startswith("/api/v1/"), f"{method.upper()} {path}"


def test_response_metrics_document_units_and_ranges(spec: dict) -> None:
    properties = _schema(spec, "Model2PredictionResponse")["properties"]

    assert properties["status"]["enum"] == ["completed", "insufficient_data"]
    assert "months" in properties["predicted_tenure"]["description"]
    for name in ("risk_score", "confidence"):
        number = next(item for item in properties[name]["anyOf"] if item["type"] == "number")
        assert (number["minimum"], number["maximum"]) == (0.0, 1.0)
        assert "[0, 1]" in properties[name]["description"]
        assert "insufficient_data" in properties[name]["description"]
    assert "N=3" in properties["status"]["description"]


def test_evidence_structure_is_documented(spec: dict) -> None:
    evidence = _schema(spec, "Model2PredictionResponse")["properties"]["evidence"]
    neighbor = evidence["properties"]["neighbors"]["items"]

    assert evidence["required"] == ["schema_version", "status", "neighbors"]
    assert evidence["properties"]["schema_version"]["enum"] == ["prediction-evidence-v1"]
    assert evidence["properties"]["neighbors"]["maxItems"] == 5
    assert set(neighbor["required"]) == {
        "rank",
        "employee_id",
        "similarity",
        "matched_exit_reason",
    }
    assert neighbor["properties"]["similarity"]["maximum"] == 1


def test_documented_examples_match_the_models() -> None:
    for example in REQUEST_EXAMPLES.values():
        Model2PredictionApiRequest.model_validate(example["value"])
    for example in PREDICTION_RESPONSE_EXAMPLES.values():
        Model2PredictionResponse.model_validate(example["value"])
    for example in (*VALIDATION_ERROR_EXAMPLES.values(), *NOT_FOUND_EXAMPLES.values()):
        ErrorResponse.model_validate(example["value"])
    for example in (UNAUTHORIZED_EXAMPLE, FORBIDDEN_EXAMPLE, PERSISTENCE_ERROR_EXAMPLE):
        ErrorResponse.model_validate(example)

    insufficient = PREDICTION_RESPONSE_EXAMPLES["insufficient_data"]["value"]
    assert insufficient["status"] == "insufficient_data"
    assert all(
        insufficient[name] is None
        for name in ("predicted_tenure", "risk_score", "likely_reason", "confidence")
    )


class _NoPredictionSession:
    async def scalar(self, *args, **kwargs):
        return None


@pytest.mark.asyncio
async def test_api_errors_share_the_error_envelope(auth_headers) -> None:
    from app.db.session import get_db

    async def override_get_db():
        yield _NoPredictionSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers=auth_headers(),
        ) as client:
            not_found = await client.get(f"/api/v1/predictions/{uuid.uuid4()}")
            invalid = await client.get("/api/v1/predictions/not-a-uuid")
            missing_ids = await client.post(
                POST_PATH,
                json={
                    "vacancy_id": str(uuid.uuid4()),
                    "candidate_embedding": [1.0] + [0.0] * 383,
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert not_found.status_code == 404
    assert ErrorResponse.model_validate(not_found.json()).error.code == "NOT_FOUND"
    assert "details" not in not_found.json()["error"]

    for response in (invalid, missing_ids):
        assert response.status_code == 422
        error = ErrorResponse.model_validate(response.json()).error
        assert error.code == "VALIDATION_ERROR"
        assert error.details
    assert {tuple(item["loc"]) for item in missing_ids.json()["error"]["details"]} == {
        ("body", "employee_id"),
        ("body", "resume_id"),
    }
