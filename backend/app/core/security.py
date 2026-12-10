"""Access tokens: who is calling, for which tenant and in which role.

Epic 2 uses development tokens: HS256 JWTs signed with ``AUTH_JWT_SECRET`` and
issued by ``scripts/dev_token.py``. The claims (``sub``, ``tenant_id``,
``role``, ``exp``) are the ones an SSO/OIDC integration will provide later, so
the rest of the application does not depend on how the token was issued.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import get_args

import jwt

from app.domain.statuses import UserRole

# The only accepted algorithm. It is never read from the token or from
# configuration, so a token cannot choose a weaker one.
ALGORITHM = "HS256"
_REQUIRED_CLAIMS = ("exp", "sub", "tenant_id", "role")


class InvalidTokenError(Exception):
    """The token is malformed, expired, lacks a claim or is not signed with our key."""


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller."""

    subject: str
    tenant_id: uuid.UUID
    role: UserRole


def create_access_token(
    *,
    secret: str,
    subject: str,
    tenant_id: uuid.UUID,
    role: UserRole,
    expires_in: timedelta,
    now: datetime | None = None,
) -> str:
    issued_at = now or datetime.now(UTC)
    claims = {
        "sub": subject,
        "tenant_id": str(tenant_id),
        "role": role,
        "iat": issued_at,
        "exp": issued_at + expires_in,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_access_token(token: str, *, secret: str) -> Principal:
    """Verify the signature and expiry and return the caller the token describes."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": list(_REQUIRED_CLAIMS)},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("the token is invalid or expired") from exc

    try:
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
    except ValueError as exc:
        raise InvalidTokenError("the tenant_id claim is not a UUID") from exc

    role = claims["role"]
    if role not in get_args(UserRole):
        raise InvalidTokenError("the role claim is not a known role")

    subject = claims["sub"]
    if not isinstance(subject, str) or not subject:
        raise InvalidTokenError("the sub claim is empty")

    return Principal(subject=subject, tenant_id=tenant_id, role=role)
