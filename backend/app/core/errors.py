"""Application errors and the handlers that give every failure one response shape.

Every error status leaves the API as::

    {"error": {"code": "...", "message": "...", "request_id": "..."}}

``details`` is added only for request-schema violations. Endpoints raise
``AppError`` (or one of its subclasses); errors raised by the framework
(unknown route, wrong method) and unexpected exceptions are converted here.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_id import REQUEST_ID_HEADER, request_id_of
from app.schemas.errors import ErrorCode

logger = logging.getLogger(__name__)

INTERNAL_ERROR_MESSAGE = "Internal server error."
VALIDATION_ERROR_MESSAGE = "The request contains missing or invalid fields."

_CODE_BY_STATUS: dict[int, ErrorCode] = {
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    503: "SERVICE_UNAVAILABLE",
}


class AppError(Exception):
    """A failure with a stable code and a message that is safe to show the caller."""

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


class UnauthorizedError(AppError):
    """The caller did not prove who they are (401)."""

    def __init__(self, message: str) -> None:
        super().__init__(401, "UNAUTHORIZED", message, headers={"WWW-Authenticate": "Bearer"})


class ForbiddenError(AppError):
    """The caller is known but their role does not allow the operation (403)."""

    def __init__(self, message: str) -> None:
        super().__init__(403, "FORBIDDEN", message)


class InvalidRequestError(AppError):
    """The request is well-formed but cannot be applied (422)."""

    def __init__(self, message: str) -> None:
        super().__init__(422, "VALIDATION_ERROR", message)


class NotFoundError(AppError):
    """The resource does not exist for the caller's tenant (404)."""

    def __init__(self, message: str) -> None:
        super().__init__(404, "NOT_FOUND", message)


class ConflictError(AppError):
    """The request contradicts what an earlier request established (409)."""

    def __init__(self, message: str) -> None:
        super().__init__(409, "CONFLICT", message)


class PayloadTooLargeError(AppError):
    """The request body or an uploaded file exceeds its limit (413)."""

    def __init__(self, message: str) -> None:
        super().__init__(413, "PAYLOAD_TOO_LARGE", message)


class UnsupportedMediaTypeError(AppError):
    """The uploaded content is not of an accepted type (415)."""

    def __init__(self, message: str) -> None:
        super().__init__(415, "UNSUPPORTED_MEDIA_TYPE", message)


class PersistenceError(AppError):
    """Nothing was written because the transaction could not be completed (503)."""

    def __init__(self, message: str) -> None:
        super().__init__(503, "PERSISTENCE_ERROR", message)


class ServiceUnavailableError(AppError):
    """A dependency of the API is down (503)."""

    def __init__(self, message: str) -> None:
        super().__init__(503, "SERVICE_UNAVAILABLE", message)


def error_response(
    request: Request,
    status_code: int,
    code: ErrorCode,
    message: str,
    *,
    details: list[dict[str, Any]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Build the shared error envelope for ``request``."""
    request_id = request_id_of(request)
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
    if details is not None:
        error["details"] = details
    # The header is set here as well as in the middleware: the response to an
    # unexpected exception is sent from outside the middleware stack.
    return JSONResponse(
        status_code=status_code,
        content={"error": error},
        headers={**(headers or {}), REQUEST_ID_HEADER: request_id},
    )


async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    if exc.status_code >= 500:
        logger.error(
            "%s %s failed with %s: %s",
            request.method,
            request.url.path,
            exc.code,
            exc.message,
            extra={"request_id": request_id_of(request)},
            exc_info=exc,
        )
    return error_response(
        request,
        exc.status_code,
        exc.code,
        exc.message,
        details=exc.details,
        headers=exc.headers,
    )


def _public_validation_details(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Say where the request is wrong and why, without echoing what was sent.

    Pydantic also reports the offending ``input``. It is left out: it can be
    large (a whole request body) and it can be personal data.
    """
    return [
        {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
        for error in errors
    ]


async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(
        request,
        422,
        "VALIDATION_ERROR",
        VALIDATION_ERROR_MESSAGE,
        details=_public_validation_details(exc.errors()),
    )


async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Wrap errors raised by the framework itself: unknown route, wrong method."""
    code = _CODE_BY_STATUS.get(
        exc.status_code,
        "INTERNAL_ERROR" if exc.status_code >= 500 else "HTTP_ERROR",
    )
    return error_response(request, exc.status_code, code, str(exc.detail), headers=exc.headers)


async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # The exception text can hold connection strings or personal data, so it
    # goes to the log only; the caller gets the request id to quote.
    logger.error(
        "%s %s failed with an unexpected %s",
        request.method,
        request.url.path,
        type(exc).__name__,
        extra={"request_id": request_id_of(request)},
        exc_info=exc,
    )
    return error_response(request, 500, "INTERNAL_ERROR", INTERNAL_ERROR_MESSAGE)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected_error)
