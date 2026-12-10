"""Logging setup for the API process.

uvicorn configures only its own loggers. Without this module the
application's INFO records are dropped and its errors are printed without a
timestamp or the id of the request they belong to.
"""
from __future__ import annotations

import logging

from app.core.request_id import current_request_id

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] [request_id=%(request_id)s] %(message)s"


class RequestIdFilter(logging.Filter):
    """Give every record a ``request_id``: an explicit one, the current request's, or ``-``."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = current_request_id() or "-"
        return True


def configure_logging(level: str) -> None:
    """Send application logs to stderr at ``level``, one line per record."""
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    # force=True makes a restart inside one process (uvicorn --reload) idempotent.
    logging.basicConfig(level=level, handlers=[handler], force=True)
