"""Upper bound on the size of a request body.

The framework parses a multipart body, including an uploaded file, before the
endpoint runs. This middleware refuses a request that declares a larger body
without reading it, and stops reading one that sends more than it declared (or
declared nothing).

The framework's own body limit is not used: its refusal does not go through
the error envelope, so the client would get neither the error code nor the
request id that every other error of this API carries.
"""
from __future__ import annotations

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response


class _BodyTooLarge(Exception):
    """Raised inside the application's read of the body to stop it."""


class BodySizeLimitMiddleware:
    """Answer 413 PAYLOAD_TOO_LARGE to a request body above ``max_bytes``."""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.isdecimal() and int(declared) > self.max_bytes:
            await self._refuse(scope, receive, send)
            return

        received = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            # Whatever the application answers to the interrupted read is not
            # the answer: the caller is told that the body is too large.
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if exceeded:
            await self._refuse(scope, receive, send)

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(
            Request(scope),
            413,
            "PAYLOAD_TOO_LARGE",
            f"The request body is larger than {self.max_bytes} bytes.",
        )
        await response(scope, receive, send)
