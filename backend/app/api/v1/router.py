"""All /api/v1 routes."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import jobs, predictions, resumes

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(resumes.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(predictions.router)
