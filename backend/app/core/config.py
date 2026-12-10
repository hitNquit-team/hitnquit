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

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]

ASYNC_DRIVER = "postgresql+asyncpg"
SYNC_DRIVER = "postgresql+psycopg2"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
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

    @field_validator("database_url")
    @classmethod
    def _strip_wrapping_quotes(cls, value: str) -> str:
        # Compose and shell exports sometimes pass the value with its quotes.
        return value.strip().strip("'\"")

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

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
