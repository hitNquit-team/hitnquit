"""A request body above the limit is refused with the usual error envelope."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import get_settings
from app.core.request_id import REQUEST_ID_HEADER, RequestIdMiddleware
from app.main import MULTIPART_OVERHEAD_BYTES, app
from app.schemas.errors import ErrorResponse

LIMIT = 1024


async def _echo_size(request: Request) -> JSONResponse:
    return JSONResponse({"received": len(await request.body())})


async def _swallow_errors(request: Request) -> JSONResponse:
    """An endpoint that turns a failed read of the body into its own answer."""
    try:
        await request.body()
    except Exception:
        return JSONResponse({"detail": "There was an error parsing the body"}, status_code=400)
    return JSONResponse({"ok": True})


def _small_app() -> Starlette:
    application = Starlette(
        routes=[
            Route("/echo", _echo_size, methods=["POST"]),
            Route("/swallow", _swallow_errors, methods=["POST"]),
        ]
    )
    application.add_middleware(BodySizeLimitMiddleware, max_bytes=LIMIT)
    application.add_middleware(RequestIdMiddleware)
    return application


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=_small_app()), base_url="http://test") as client:
        yield client


async def _chunks(total: int, size: int = 256) -> AsyncIterator[bytes]:
    """A body sent without a Content-Length header."""
    for _ in range(total // size):
        yield b"x" * size


def _assert_too_large(response) -> None:
    assert response.status_code == 413
    error = ErrorResponse.model_validate(response.json()).error
    assert error.code == "PAYLOAD_TOO_LARGE"
    assert str(LIMIT) in error.message or "larger than" in error.message
    assert response.headers[REQUEST_ID_HEADER] == str(error.request_id)


@pytest.mark.asyncio
async def test_body_up_to_the_limit_passes(client: AsyncClient) -> None:
    response = await client.post("/echo", content=b"x" * LIMIT)

    assert response.status_code == 200
    assert response.json() == {"received": LIMIT}


@pytest.mark.asyncio
async def test_declared_body_above_the_limit_is_refused_without_being_read(client: AsyncClient) -> None:
    request_id = str(uuid.uuid4())

    response = await client.post("/echo", content=b"x" * (LIMIT + 1), headers={REQUEST_ID_HEADER: request_id})

    _assert_too_large(response)
    assert response.headers[REQUEST_ID_HEADER] == request_id


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/echo", "/swallow"])
async def test_streamed_body_above_the_limit_is_refused(client: AsyncClient, path: str) -> None:
    """No Content-Length to trust: the bytes are counted as they arrive.

    The answer is 413 even when the endpoint catches the interrupted read and
    tries to answer something else.
    """
    response = await client.post(path, content=_chunks(4 * LIMIT))

    _assert_too_large(response)


@pytest.mark.asyncio
async def test_api_refuses_a_request_larger_than_an_upload_can_be() -> None:
    limit = get_settings().max_upload_bytes + MULTIPART_OVERHEAD_BYTES

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        response = await api.post(
            "/api/v1/resumes/upload",
            content=b"x" * (limit + 1),
            headers={"Content-Type": "multipart/form-data; boundary=x"},
        )

    assert response.status_code == 413
    error = ErrorResponse.model_validate(response.json()).error
    assert error.code == "PAYLOAD_TOO_LARGE"
    assert response.headers[REQUEST_ID_HEADER] == str(error.request_id)
