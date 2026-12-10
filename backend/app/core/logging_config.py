"""Logging setup shared by the API and the worker.

uvicorn configures only its own loggers. Without this module the
application's INFO records are dropped and its errors are printed without a
timestamp or the ids they belong to.

Every record carries ``request_id`` and ``job_id``. The API sets the request
id; the worker sets the job id and the id of the request that created the
job, so the lines of one upload can be found in both logs by either value.

Two formats, chosen by ``LOG_FORMAT``:

* ``text`` - one readable line per record;
* ``json`` - one JSON object per record, with the same ids and every field a
  caller passed in ``extra`` (for example ``step`` and ``duration_ms``).
"""
from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Literal

from app.core.request_id import current_request_id

LogFormat = Literal["text", "json"]

TEXT_FORMAT = (
    "%(asctime)s %(levelname)s [%(name)s] [request_id=%(request_id)s] [job_id=%(job_id)s] %(message)s"
)
NO_VALUE = "-"

_current_job_id: ContextVar[str | None] = ContextVar("job_id", default=None)

# Attributes every LogRecord has; anything else on a record came from ``extra``.
_RECORD_ATTRIBUTES = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


def current_job_id() -> str | None:
    """Return the id of the job being processed, or None outside a job."""
    return _current_job_id.get()


@contextmanager
def job_scope(job_id: object) -> Iterator[None]:
    """Mark every log record written inside the block with ``job_id``."""
    token = _current_job_id.set(str(job_id))
    try:
        yield
    finally:
        _current_job_id.reset(token)


class LogContextFilter(logging.Filter):
    """Give every record ``request_id`` and ``job_id``: explicit, current, or ``-``."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = current_request_id() or NO_VALUE
        if not hasattr(record, "job_id"):
            record.job_id = current_job_id() or NO_VALUE
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per record: the standard fields, the ids and ``extra``."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name, value in record.__dict__.items():
            if name in _RECORD_ATTRIBUTES or name.startswith("_") or value == NO_VALUE:
                continue
            payload[name] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # default=str: a UUID or a date in ``extra`` must not break logging.
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str, log_format: LogFormat = "text") -> None:
    """Send application logs to stderr at ``level``, one line per record."""
    handler = logging.StreamHandler()
    handler.addFilter(LogContextFilter())
    handler.setFormatter(JsonFormatter() if log_format == "json" else logging.Formatter(TEXT_FORMAT))
    # force=True makes a restart inside one process (uvicorn --reload) idempotent.
    logging.basicConfig(level=level, handlers=[handler], force=True)
