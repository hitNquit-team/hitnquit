"""Every error status, whatever raised it, leaves the API in one envelope.

No database is needed: the session is replaced by a stub, which is also how
the "database is down" and "unexpected exception" paths are reached.
"""
from __future__ import annotations

import logging
import uuid

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.request_id import REQUEST_ID_HEADER
from app.db.session import get_db
from app.main import app
from app.schemas.errors import ErrorResponse

_DRIVER_MESSAGE = "connection to db-internal.example:5432 as app_user refused"
_INTERNAL_MESSAGE = "row 42 of candidate Jane Doe could not be decoded"


class _BrokenSession:
    """A session whose database is gone and whose driver talks too much."""

    async def execute(self, *args, **kwargs):
        raise ConnectionRefusedError(_DRIVER_MESSAGE)

    async def scalar(self, *args, **kwargs):
        raise RuntimeError(_INTERNAL_MESSAGE)


class _HealthySession:
    async def execute(self, *args, **kwargs):
        return None


def _client_with(session: object) -> AsyncClient:
    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    # raise_app_exceptions=False: assert on the 500 response a real client
    # receives instead of the exception httpx would re-raise in the test.
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    )


@pytest_asyncio.fixture
async def broken_client():
    try:
        async with _client_with(_BrokenSession()) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest_asyncio.fixture
async def healthy_client():
    try:
        async with _client_with(_HealthySession()) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _assert_error(response: httpx.Response, status_code: int, code: str) -> dict:
    """Check the envelope and return the error object."""
    assert response.status_code == status_code
    body = response.json()
    assert set(body) == {"error"}
    error = ErrorResponse.model_validate(body).error
    assert error.code == code
    assert response.headers[REQUEST_ID_HEADER] == str(error.request_id)
    return body["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/no-such-route", "/api/v1/no-such-route"])
async def test_unknown_route_uses_the_envelope(broken_client, path) -> None:
    error = _assert_error(await broken_client.get(path), 404, "NOT_FOUND")

    assert set(error) == {"code", "message", "request_id"}


@pytest.mark.asyncio
async def test_wrong_method_uses_the_envelope_and_keeps_the_allow_header(broken_client) -> None:
    response = await broken_client.delete("/health")

    _assert_error(response, 405, "METHOD_NOT_ALLOWED")
    assert response.headers["allow"] == "GET"


@pytest.mark.asyncio
async def test_request_validation_error_uses_the_envelope_with_details(broken_client) -> None:
    response = await broken_client.get(
        "/api/v1/predictions/not-a-uuid",
        params={"tenant_id": str(uuid.uuid4())},
    )

    error = _assert_error(response, 422, "VALIDATION_ERROR")
    assert error["details"] == [
        {
            "type": "uuid_parsing",
            "loc": ["path", "prediction_id"],
            "msg": error["details"][0]["msg"],
        }
    ]
    assert "not-a-uuid" not in response.text


@pytest.mark.asyncio
async def test_health_reports_a_working_database(healthy_client) -> None:
    response = await healthy_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "connected"}
    assert uuid.UUID(response.headers[REQUEST_ID_HEADER])


@pytest.mark.asyncio
async def test_health_reports_a_lost_database_without_the_driver_message(broken_client) -> None:
    response = await broken_client.get("/health")

    error = _assert_error(response, 503, "SERVICE_UNAVAILABLE")
    assert error["message"] == "Database is unavailable."
    assert "db-internal" not in response.text
    assert "app_user" not in response.text


@pytest.mark.asyncio
async def test_unexpected_exception_is_logged_with_the_request_id_and_not_shown(
    broken_client,
    caplog,
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.core.errors"):
        response = await broken_client.get(
            f"/api/v1/predictions/{uuid.uuid4()}",
            params={"tenant_id": str(uuid.uuid4())},
        )

    error = _assert_error(response, 500, "INTERNAL_ERROR")
    assert error["message"] == "Internal server error."
    assert "Jane Doe" not in response.text

    records = [record for record in caplog.records if record.name == "app.core.errors"]
    assert len(records) == 1
    assert records[0].request_id == error["request_id"]
    assert records[0].exc_info is not None
    assert _INTERNAL_MESSAGE in str(records[0].exc_info[1])


@pytest.mark.asyncio
async def test_request_id_from_the_caller_is_kept_when_it_is_a_uuid(broken_client) -> None:
    request_id = str(uuid.uuid4())

    response = await broken_client.get("/no-such-route", headers={REQUEST_ID_HEADER: request_id.upper()})

    assert response.headers[REQUEST_ID_HEADER] == request_id
    assert response.json()["error"]["request_id"] == request_id


@pytest.mark.asyncio
async def test_request_id_that_is_not_a_uuid_is_replaced(broken_client) -> None:
    response = await broken_client.get(
        "/no-such-route",
        headers={REQUEST_ID_HEADER: "not-a-uuid forged log line"},
    )

    assigned = response.headers[REQUEST_ID_HEADER]
    assert uuid.UUID(assigned)
    assert "forged" not in assigned
    assert response.json()["error"]["request_id"] == assigned


@pytest.mark.asyncio
async def test_every_request_gets_its_own_request_id(healthy_client) -> None:
    first = await healthy_client.get("/health")
    second = await healthy_client.get("/health")

    assert first.headers[REQUEST_ID_HEADER] != second.headers[REQUEST_ID_HEADER]
