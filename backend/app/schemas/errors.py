"""The error envelope shared by every endpoint of the API."""
from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

ErrorCode = Literal[
    "VALIDATION_ERROR",
    "NOT_FOUND",
    "METHOD_NOT_ALLOWED",
    "PERSISTENCE_ERROR",
    "SERVICE_UNAVAILABLE",
    "INTERNAL_ERROR",
    "HTTP_ERROR",
]


class ApiError(BaseModel):
    code: ErrorCode = Field(
        description=(
            "Stable machine-readable error code. "
            "VALIDATION_ERROR (422): invalid request, or employee/resume outside "
            "the tenant. NOT_FOUND (404): no such route, or no such resource "
            "for the tenant. METHOD_NOT_ALLOWED (405). PERSISTENCE_ERROR (503): "
            "prediction and matches were not saved; nothing was written. "
            "SERVICE_UNAVAILABLE (503): a dependency such as the database is "
            "down. INTERNAL_ERROR (500): unexpected failure; details are only "
            "in the server log. HTTP_ERROR: any other HTTP error status."
        ),
    )
    message: str = Field(description="Human-readable explanation.")
    request_id: uuid.UUID = Field(
        description=(
            "ID of the request, also returned in the X-Request-ID response "
            "header and written to the server log. Quote it when reporting a "
            "problem."
        ),
    )
    details: list[dict[str, Any]] | None = Field(
        default=None,
        description=(
            "Field-level errors, each with exactly type, loc and msg. Present "
            "only when the request failed schema validation. The rejected "
            "input is never echoed."
        ),
    )


class ErrorResponse(BaseModel):
    """Error envelope returned by every endpoint for every error status."""

    error: ApiError
