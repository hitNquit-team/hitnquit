"""All /api/v1 routes."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import employees, jobs, predictions, resumes


def build_api_v1_router(*, model2_debug_endpoint: bool) -> APIRouter:
    """Assemble the routes; the Model 2 debug endpoint only on request."""
    router = APIRouter(prefix="/api/v1")
    router.include_router(resumes.router)
    router.include_router(jobs.router)
    router.include_router(employees.router)
    router.include_router(predictions.router)
    if model2_debug_endpoint:
        router.include_router(predictions.debug_router)
    return router
