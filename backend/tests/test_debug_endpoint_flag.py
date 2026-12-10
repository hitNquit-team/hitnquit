"""POST /api/v1/predictions/test-model2 is a debug endpoint: off unless switched on."""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.errors import ErrorResponse

DEBUG_PATH = "/api/v1/predictions/test-model2"


def _client(application) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=application), base_url="http://test")


def test_debug_endpoint_is_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("ENABLE_MODEL2_DEBUG_ENDPOINT", raising=False)

    assert Settings(_env_file=None).enable_model2_debug_endpoint is False


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("1", True), ("false", False), ("0", False)])
def test_debug_endpoint_is_switched_by_the_environment(monkeypatch, value, expected) -> None:
    monkeypatch.setenv("ENABLE_MODEL2_DEBUG_ENDPOINT", value)

    assert Settings(_env_file=None).enable_model2_debug_endpoint is expected


@pytest.mark.asyncio
async def test_switched_off_endpoint_does_not_exist(auth_headers) -> None:
    application = create_app(model2_debug_endpoint=False)

    async with _client(application) as client:
        response = await client.post(DEBUG_PATH, json={}, headers=auth_headers())
        anonymous = await client.post(DEBUG_PATH, json={})

    # The route is gone. What is left of the path is GET /predictions/{id},
    # which does not take POST; the answer is the same with or without a token.
    for answer in (response, anonymous):
        assert answer.status_code == 405
        assert ErrorResponse.model_validate(answer.json()).error.code == "METHOD_NOT_ALLOWED"
        assert answer.headers["allow"] == "GET"
    assert DEBUG_PATH not in application.openapi()["paths"]


@pytest.mark.asyncio
async def test_switching_the_debug_endpoint_off_leaves_the_rest_of_the_api() -> None:
    application = create_app(model2_debug_endpoint=False)
    paths = application.openapi()["paths"]

    assert {
        "/api/v1/resumes/upload",
        "/api/v1/jobs/{job_id}",
        "/api/v1/employees/{employee_id}",
        "/api/v1/predictions/{prediction_id}",
        "/health",
    } <= set(paths)
    async with _client(application) as client:
        # Stored predictions stay readable: the route answers (401 without a token).
        response = await client.get(f"/api/v1/predictions/{uuid.uuid4()}")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_switched_on_endpoint_is_served_and_documented_as_debug() -> None:
    application = create_app(model2_debug_endpoint=True)
    operation = application.openapi()["paths"][DEBUG_PATH]["post"]

    assert operation["summary"].startswith("Debug:")
    assert "ENABLE_MODEL2_DEBUG_ENDPOINT" in operation["description"]
    async with _client(application) as client:
        response = await client.post(DEBUG_PATH, json={})
    assert response.status_code == 401
