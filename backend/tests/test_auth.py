"""Access tokens and the roles they carry.

The token tests need no database. The API tests use a stub session where the
request must be rejected before any query, which is itself part of what they
prove.
"""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.security import ALGORITHM, InvalidTokenError, Principal, create_access_token, decode_access_token
from app.db.session import get_db
from app.main import app
from app.schemas.errors import ErrorResponse
from tests.conftest import TEST_JWT_SECRET

_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000101")
_OTHER_KEY = "another-signing-key-of-the-same-length-that-the-api-does-not-trust"
_PREDICTION_URL = f"/api/v1/predictions/{uuid.uuid4()}"


def _claims(**overrides: object) -> dict[str, object]:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": "test-user",
        "tenant_id": str(_TENANT_ID),
        "role": "hr_manager",
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    return {key: value for key, value in claims.items() if value is not None}


def _signed(claims: dict[str, object], *, key: str = TEST_JWT_SECRET, algorithm: str = ALGORITHM) -> str:
    return jwt.encode(claims, key, algorithm=algorithm)


def test_issued_token_round_trips_to_the_same_principal() -> None:
    token = create_access_token(
        secret=TEST_JWT_SECRET,
        subject="hr@example.test",
        tenant_id=_TENANT_ID,
        role="analyst",
        expires_in=timedelta(minutes=1),
    )

    assert decode_access_token(token, secret=TEST_JWT_SECRET) == Principal(
        subject="hr@example.test",
        tenant_id=_TENANT_ID,
        role="analyst",
    )


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("", id="empty"),
        pytest.param("not-a-jwt", id="malformed"),
        pytest.param(_signed(_claims(), key=_OTHER_KEY), id="signed with another key"),
        pytest.param(_signed(_claims(), algorithm="HS512"), id="another HMAC algorithm"),
        pytest.param(
            jwt.encode(_claims(), key="", algorithm="none"),
            id="unsigned (alg=none)",
        ),
        pytest.param(
            _signed(_claims(exp=datetime.now(UTC) - timedelta(seconds=1))),
            id="expired",
        ),
        pytest.param(_signed(_claims(exp=None)), id="no expiry"),
        pytest.param(_signed(_claims(sub=None)), id="no subject"),
        pytest.param(_signed(_claims(tenant_id=None)), id="no tenant"),
        pytest.param(_signed(_claims(tenant_id="acme")), id="tenant is not a UUID"),
        pytest.param(_signed(_claims(role=None)), id="no role"),
        pytest.param(_signed(_claims(role="superuser")), id="unknown role"),
    ],
)
def test_invalid_token_is_rejected(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, secret=TEST_JWT_SECRET)


def test_signing_key_shorter_than_256_bits_is_rejected_without_being_printed() -> None:
    with pytest.raises(ValueError, match="at least 32 characters") as error:
        Settings(_env_file=None, auth_jwt_secret="too-short-to-sign")

    assert "too-short-to-sign" not in str(error.value)


def test_blank_signing_key_means_not_configured() -> None:
    """AUTH_JWT_SECRET= in a copied .env.example must not break database tools."""
    assert Settings(_env_file=None, auth_jwt_secret="  ").auth_jwt_secret is None


def test_missing_signing_key_fails_loudly_instead_of_authenticating(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTH_JWT_SECRET")
    settings = Settings(_env_file=None)

    with pytest.raises(RuntimeError, match="AUTH_JWT_SECRET"):
        settings.require_auth_jwt_secret()


class _UntouchableSession:
    """Fails the test if a rejected request reaches the database."""

    def __getattr__(self, name: str):
        raise AssertionError(f"the database was used (session.{name}) before the caller was authenticated")


@pytest_asyncio.fixture
async def client():
    async def override_get_db():
        yield _UntouchableSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _assert_error(response, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert ErrorResponse.model_validate(response.json()).error.code == code


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no header"),
        pytest.param({"Authorization": "Basic dXNlcjpwYXNz"}, id="another scheme"),
        pytest.param({"Authorization": "Bearer not-a-jwt"}, id="malformed token"),
        pytest.param(
            {"Authorization": f"Bearer {_signed(_claims(), key=_OTHER_KEY)}"},
            id="token signed with another key",
        ),
        pytest.param(
            {"Authorization": f"Bearer {_signed(_claims(exp=datetime.now(UTC) - timedelta(seconds=1)))}"},
            id="expired token",
        ),
    ],
)
async def test_api_v1_rejects_unauthenticated_requests(client, headers) -> None:
    for response in (
        await client.get(_PREDICTION_URL, headers=headers),
        await client.post("/api/v1/predictions/test-model2", json={}, headers=headers),
    ):
        _assert_error(response, 401, "UNAUTHORIZED")
        assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b'{"tenant_id": "x"}', id="fields that fail validation"),
        pytest.param(b"{not json", id="malformed JSON"),
        pytest.param(b"", id="no body"),
    ],
)
async def test_request_body_is_not_examined_before_authentication(client, body) -> None:
    """Without a token the answer is 401 whatever the body is: no 422, no details."""
    response = await client.post(
        "/api/v1/predictions/test-model2",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    _assert_error(response, 401, "UNAUTHORIZED")
    assert "details" not in response.json()["error"]


@pytest.mark.asyncio
async def test_every_api_v1_operation_authenticates_before_reading_the_body(client) -> None:
    """Guards new routers: each must be created with route_class=AuthenticatedRoute."""
    operations = [
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/v1/")
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    ]

    assert operations
    for method, path in operations:
        response = await client.request(
            method,
            re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path),
            content=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 401, f"{method} {path} answered {response.status_code} without a token"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["analyst", "viewer"])
async def test_read_only_roles_may_not_create_predictions(client, make_token, role) -> None:
    response = await client.post(
        "/api/v1/predictions/test-model2",
        json={},
        headers={"Authorization": f"Bearer {make_token(_TENANT_ID, role)}"},
    )

    _assert_error(response, 403, "FORBIDDEN")


@pytest.mark.asyncio
async def test_health_and_api_documentation_need_no_token(client) -> None:
    assert (await client.get("/openapi.json")).status_code == 200
    assert (await client.get("/docs")).status_code == 200
    # /health is open as well; with this stub it reports the database as down.
    assert (await client.get("/health")).status_code == 503
