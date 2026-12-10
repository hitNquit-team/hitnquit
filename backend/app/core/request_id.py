"""One correlation id per HTTP request.

The id is taken from the ``X-Request-ID`` request header when it is a UUID and
generated otherwise. It is stored on ``request.state``, exposed to code that
has no request object through ``current_request_id()``, returned in the
``X-Request-ID`` response header and repeated in every error body, so a caller
can quote one value that is also present in the server logs.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"

_current_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def current_request_id() -> str | None:
    """Return the id of the request being handled, or None outside a request."""
    return _current_request_id.get()


@contextmanager
def request_id_scope(request_id: object | None) -> Iterator[None]:
    """Make ``request_id`` the current one outside an HTTP request.

    The worker uses it while it processes a job, so its log lines carry the
    id of the request that created the job.
    """
    token = _current_request_id.set(None if request_id is None else str(request_id))
    try:
        yield
    finally:
        _current_request_id.reset(token)


def request_id_of(request: Request) -> str:
    """Return the id assigned to ``request`` by ``RequestIdMiddleware``."""
    request_id = getattr(request.state, "request_id", None)
    if request_id is None:
        # Only reachable when the middleware is not installed (a bare test app).
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
    return request_id


def _accepted_request_id(raw: str | None) -> str:
    """Keep a caller-supplied id only when it is a UUID.

    The id is written to logs and echoed in responses, so free-form client
    text is never accepted.
    """
    if raw:
        try:
            return str(uuid.UUID(raw.strip()))
        except ValueError:
            pass
    return str(uuid.uuid4())


class RequestIdMiddleware:
    """Assign the request id and add it to the response headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _accepted_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        token = _current_request_id.set(request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            _current_request_id.reset(token)
