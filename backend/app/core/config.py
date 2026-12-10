"""Application settings.

Values come from environment variables and, when the file exists, from
``backend/.env`` (environment variables win). Import ``get_settings`` instead
of reading ``os.environ`` in application code, so every setting is declared,
typed and documented in one place.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]

ASYNC_DRIVER = "postgresql+asyncpg"
SYNC_DRIVER = "postgresql+psycopg2"

# HS256 needs a key of at least 256 bits.
MIN_JWT_SECRET_LENGTH = 32

MEBIBYTE = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # A rejected value may be a password or a signing key: name the
        # setting in the error, never print what was supplied.
        hide_input_in_errors=True,
    )

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@db:5432/app_db",
        description=(
            "PostgreSQL connection URL. Any PostgreSQL driver name is accepted: "
            "the API always connects with asyncpg and Alembic with psycopg2."
        ),
    )
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = Field(
        default="INFO",
        description="Level of the application log (case-insensitive).",
    )
    log_format: Literal["text", "json"] = Field(
        default="text",
        description=(
            "Shape of a log line: `text` for people, `json` (one object per "
            "line, with request_id, job_id, step and duration_ms as fields) "
            "for log collectors."
        ),
    )
    enable_model2_debug_endpoint: bool = Field(
        default=False,
        description=(
            "Serve POST /api/v1/predictions/test-model2, which runs Model 2 on "
            "a vector supplied by the caller. A debugging aid: the product "
            "path is the resume upload. Off unless switched on."
        ),
    )
    auth_jwt_secret: SecretStr | None = Field(
        default=None,
        description=(
            "Key that signs and verifies access tokens (HS256), at least "
            f"{MIN_JWT_SECRET_LENGTH} characters. The API does not start without "
            "it; tools that only need the database (Alembic, seed) do."
        ),
    )

    file_storage_dir: Path = Field(
        default=BACKEND_DIR / "var" / "resumes",
        description=(
            "Directory of the local file storage, where uploaded resume "
            "originals are kept. The API writes to it and the worker reads "
            "from it, so in Docker both mount the same volume."
        ),
    )
    max_upload_bytes: PositiveInt = Field(
        default=5 * MEBIBYTE,
        description="Largest accepted resume file, in bytes.",
    )
    job_max_attempts: PositiveInt = Field(
        default=3,
        description="How many times a worker may start one job before it is failed for good.",
    )
    job_retry_base_seconds: float = Field(
        default=5.0,
        ge=0,
        description=(
            "Delay before the first retry of a failed job; it doubles with "
            "every further attempt (5 s, 10 s, ...)."
        ),
    )
    job_lock_seconds: PositiveFloat = Field(
        default=120.0,
        description=(
            "How long a worker may hold a job. After that the job is treated "
            "as abandoned (the worker crashed) and another worker takes it, "
            "so the value must exceed the longest expected job."
        ),
    )
    worker_poll_seconds: PositiveFloat = Field(
        default=1.0,
        description="Pause of an idle worker between two looks at the queue.",
    )

    @field_validator("database_url")
    @classmethod
    def _strip_wrapping_quotes(cls, value: str) -> str:
        # Compose and shell exports sometimes pass the value with its quotes.
        return value.strip().strip("'\"")

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("log_format", mode="before")
    @classmethod
    def _lower_case_format(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("auth_jwt_secret", mode="before")
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        # AUTH_JWT_SECRET= in a .env copied from the example means "not set yet".
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("auth_jwt_secret")
    @classmethod
    def _reject_weak_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(f"must be at least {MIN_JWT_SECRET_LENGTH} characters long")
        return value

    def require_auth_jwt_secret(self) -> str:
        """Return the signing key, or fail loudly: nothing may be served without it."""
        if self.auth_jwt_secret is None:
            raise RuntimeError(
                "AUTH_JWT_SECRET is not set, so requests cannot be authenticated. "
                "Generate one: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        return self.auth_jwt_secret.get_secret_value()

    @property
    def async_database_url(self) -> URL:
        """URL for the API's async engine."""
        return make_url(self.database_url).set(drivername=ASYNC_DRIVER)

    @property
    def sync_database_url(self) -> URL:
        """URL for synchronous tools such as Alembic."""
        return make_url(self.database_url).set(drivername=SYNC_DRIVER)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (read once, then cached)."""
    return Settings()
