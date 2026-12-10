from __future__ import annotations

import pytest

from app.core.config import Settings


def _url(value) -> str:
    return value.render_as_string(hide_password=False)


@pytest.mark.parametrize(
    "configured",
    [
        "postgresql+asyncpg://user:p%40ss@db.internal:5433/app_db",
        "postgresql+psycopg2://user:p%40ss@db.internal:5433/app_db",
        "postgresql://user:p%40ss@db.internal:5433/app_db",
        "'postgresql+asyncpg://user:p%40ss@db.internal:5433/app_db'",
        ' "postgresql://user:p%40ss@db.internal:5433/app_db" ',
    ],
)
def test_database_url_is_served_with_the_driver_each_consumer_needs(configured: str) -> None:
    settings = Settings(_env_file=None, database_url=configured)

    assert _url(settings.async_database_url) == "postgresql+asyncpg://user:p%40ss@db.internal:5433/app_db"
    assert _url(settings.sync_database_url) == "postgresql+psycopg2://user:p%40ss@db.internal:5433/app_db"


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://env-user:secret@env-host:5432/env_db")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("SOME_UNRELATED_VARIABLE", "ignored")

    settings = Settings(_env_file=None)

    assert settings.async_database_url.host == "env-host"
    assert settings.log_level == "DEBUG"


def test_unknown_log_level_is_rejected() -> None:
    with pytest.raises(ValueError, match="log_level"):
        Settings(_env_file=None, log_level="verbose")
