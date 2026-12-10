"""Service health."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailableError
from app.db.session import get_db
from app.schemas.errors import ErrorResponse

router = APIRouter(tags=["System"])


class HealthResponse(BaseModel):
    status: Literal["healthy"]
    database: Literal["connected"]


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check API and database connectivity",
    responses={
        503: {
            "model": ErrorResponse,
            "description": "SERVICE_UNAVAILABLE: the database did not answer.",
        },
    },
)
async def health_check(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    """Run a minimal query, so `healthy` means the database really answers."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        # The driver's message can name the host and the user, so the caller
        # gets a fixed message; the cause is logged by the error handler.
        raise ServiceUnavailableError("Database is unavailable.") from exc
    return HealthResponse(status="healthy", database="connected")
