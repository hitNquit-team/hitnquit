"""Request dependencies: who is calling and what they may do.

The tenant of a request comes from the access token only. No endpoint accepts
a tenant id from the body, the query or the path.
"""
from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends, Request, Response
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import InvalidTokenError, Principal, decode_access_token
from app.domain.statuses import UserRole
from app.services.prediction_service import AuthorizedTenantContext

# Roles that may create data. The other roles (analyst, viewer) only read.
WRITE_ROLES: tuple[UserRole, ...] = ("admin", "hr_manager")

# Documents the scheme in OpenAPI ("Authorize" in Swagger UI). The check itself
# is authenticate(): auto_error=False keeps every refusal in the error envelope.
_bearer = HTTPBearer(
    auto_error=False,
    description=(
        "Access token (JWT, HS256) with the claims sub, tenant_id, role and exp. "
        "For local work create one with `python -m scripts.dev_token`."
    ),
)


def authenticate(authorization: str | None) -> Principal:
    """Return the caller described by an ``Authorization: Bearer`` header value."""
    scheme, _, token = (authorization or "").strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError("An access token is required.")
    try:
        return decode_access_token(token, secret=get_settings().require_auth_jwt_secret())
    except InvalidTokenError as exc:
        # The reason stays in the exception chain; the caller is not told
        # which check failed.
        raise UnauthorizedError("The access token is invalid or expired.") from exc


class AuthenticatedRoute(APIRoute):
    """Route that authenticates the caller before the request body is read.

    FastAPI parses the body before it resolves dependencies, so with a
    dependency alone an anonymous caller could make the server read and parse
    a body (and learn from a 422 that it was malformed). Every router under
    ``/api/v1`` is created with ``route_class=AuthenticatedRoute``;
    ``tests/test_auth.py`` checks that none is missed.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def authenticate_then_handle(request: Request) -> Response:
            request.state.principal = authenticate(request.headers.get("Authorization"))
            return await handler(request)

        return authenticate_then_handle


def get_principal(
    request: Request,
    _credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    """The authenticated caller of this request."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        # A route that is not an AuthenticatedRoute still may not skip the check.
        principal = authenticate(request.headers.get("Authorization"))
    return principal


def get_tenant_context(principal: Principal = Depends(get_principal)) -> AuthorizedTenantContext:
    """The tenant every query of this request is limited to."""
    return AuthorizedTenantContext(tenant_id=principal.tenant_id)


def require_role(*allowed: UserRole) -> Callable[[Principal], Principal]:
    """Build a dependency that admits only callers with one of ``allowed`` roles."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in allowed:
            raise ForbiddenError("Your role does not allow this operation.")
        return principal

    return dependency
