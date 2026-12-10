"""FastAPI application assembly: middleware, error handlers and routers."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.api.v1.jobs import INGESTION_TAG
from app.api.v1.predictions import MODEL2_TAG
from app.api.v1.router import build_api_v1_router
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging_config import configure_logging
from app.core.request_id import RequestIdMiddleware
from app.db.session import engine
from app.services.prediction_service import DEFAULT_MINIMUM_NEIGHBORS, DEFAULT_NEIGHBOR_LIMIT

API_VERSION = "0.1.0"

# Room for the multipart framing and the form fields around an uploaded file.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

API_DESCRIPTION = f"""
Prototype API of Hit&Quit (EP-01). Model 2 compares a candidate profile
vector with historical employee profiles **of the same organisation (tenant)**
and estimates tenure and early-exit risk with supporting matches.

* Authentication: every `/api/v1` request needs `Authorization: Bearer <token>`.
  The token names the caller's organisation (tenant) and role. No endpoint
  accepts a tenant id from the request, and a record of another tenant is
  answered with 404, exactly like a record that does not exist.
* Search: cosine similarity over pgvector, scoped to the caller's tenant;
  up to K={DEFAULT_NEIGHBOR_LIMIT} eligible historical profiles are used.
* At least N={DEFAULT_MINIMUM_NEIGHBORS} eligible profiles are needed; otherwise
  the response is `insufficient_data` with all metrics `null`.
* Units: `predicted_tenure` in months; `risk_score`, `confidence` and
  `similarity` are dimensionless values in [0, 1].
* Every accepted prediction request creates a new immutable record in
  `predictions` plus its matches in `prediction_matches`.
* Resume ingestion: `POST /api/v1/resumes/upload` stores the file and answers
  `202` with a `job_id`; `GET /api/v1/jobs/{{job_id}}` reports the job. The
  original file is never returned by the API.
* Every error, on every route, has one envelope:
  `{{"error": {{"code", "message", "request_id"}}}}`. The same `request_id` is
  returned in the `X-Request-ID` response header of every response; send your
  own UUID in that request header to set it.

The prediction is decision support only and must not be the sole basis
for a hiring decision. Human-readable contract: `docs/model2/CONTRACT.md`.
"""

OPENAPI_TAGS = [
    {
        "name": INGESTION_TAG,
        "description": "Upload a resume and follow the background job that processes it.",
    },
    {
        "name": MODEL2_TAG,
        "description": "Tenant-scoped similarity search and retention prediction.",
    },
    {"name": "System", "description": "Service health."},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    # Refuse to start, rather than fail on the first request, when requests
    # cannot be authenticated.
    settings.require_auth_jwt_secret()
    yield
    # Close the connection pool cleanly on shutdown.
    await engine.dispose()


def create_app(*, model2_debug_endpoint: bool | None = None) -> FastAPI:
    """Build the application.

    ``model2_debug_endpoint`` overrides ENABLE_MODEL2_DEBUG_ENDPOINT; it is
    for tools and tests that need one variant whatever the environment says.
    """
    settings = get_settings()
    if model2_debug_endpoint is None:
        model2_debug_endpoint = settings.enable_model2_debug_endpoint
    application = FastAPI(
        title="Hit&Quit API",
        version=API_VERSION,
        description=API_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    # Added first, so it runs inside RequestIdMiddleware and its 413 carries the request id.
    application.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES,
    )
    application.add_middleware(RequestIdMiddleware)
    register_exception_handlers(application)
    application.include_router(health.router)
    application.include_router(build_api_v1_router(model2_debug_endpoint=model2_debug_endpoint))
    return application


app = create_app()
