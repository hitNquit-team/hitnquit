"""Issue a development access token for the API.

Usage (from ``backend/``)::

    python -m scripts.dev_token --tenant-id <tenant uuid>
    python -m scripts.dev_token --tenant-id <tenant uuid> --role viewer --ttl-minutes 15

The token is signed with ``AUTH_JWT_SECRET`` (environment or ``backend/.env``),
the same key the API verifies with, and printed to standard output. Send it as
``Authorization: Bearer <token>``. This is a stand-in for SSO: anyone who
knows the key can issue a token for any tenant, so the key must never leave
the development environment.
"""
from __future__ import annotations

import argparse
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from typing import get_args

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import create_access_token
from app.domain.statuses import UserRole

DEFAULT_ROLE: UserRole = "hr_manager"
DEFAULT_TTL_MINUTES = 60
MAX_TTL_MINUTES = 24 * 60


def _ttl_minutes(value: str) -> int:
    minutes = int(value)
    if not 1 <= minutes <= MAX_TTL_MINUTES:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_TTL_MINUTES}")
    return minutes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant-id", type=uuid.UUID, required=True, help="Tenant the token gives access to.")
    parser.add_argument("--role", choices=get_args(UserRole), default=DEFAULT_ROLE)
    parser.add_argument("--subject", default="dev-user", help="Value of the sub claim (who the caller is).")
    parser.add_argument("--ttl-minutes", type=_ttl_minutes, default=DEFAULT_TTL_MINUTES)
    args = parser.parse_args()

    try:
        secret = get_settings().require_auth_jwt_secret()
    except RuntimeError as exc:
        parser.exit(2, f"{exc}\n")

    print(
        create_access_token(
            secret=secret,
            subject=args.subject,
            tenant_id=args.tenant_id,
            role=args.role,
            expires_in=timedelta(minutes=args.ttl_minutes),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
