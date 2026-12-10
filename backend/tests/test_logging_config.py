"""Log records carry the request and job ids, as text or as JSON."""
from __future__ import annotations

import json
import logging
import uuid

import pytest

from app.core.config import Settings
from app.core.logging_config import (
    TEXT_FORMAT,
    JsonFormatter,
    LogContextFilter,
    configure_logging,
    current_job_id,
    job_scope,
)
from app.core.request_id import current_request_id, request_id_scope


def _record(message: str = "step %s finished", *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, message, args, None)
    for name, value in extra.items():
        setattr(record, name, value)
    LogContextFilter().filter(record)
    return record


def test_scopes_set_and_restore_the_current_ids() -> None:
    job_id, request_id = uuid.uuid4(), uuid.uuid4()

    assert (current_job_id(), current_request_id()) == (None, None)
    with job_scope(job_id), request_id_scope(request_id):
        assert (current_job_id(), current_request_id()) == (str(job_id), str(request_id))
        with request_id_scope(None):
            # A job that was not created by a request has no request id.
            assert current_request_id() is None
        assert current_request_id() == str(request_id)
    assert (current_job_id(), current_request_id()) == (None, None)


def test_text_line_names_both_ids() -> None:
    with job_scope("job-1"), request_id_scope("request-1"):
        line = logging.Formatter(TEXT_FORMAT).format(_record("step %s finished", "parse"))

    assert "[request_id=request-1] [job_id=job-1] step parse finished" in line


def test_text_line_marks_missing_ids_with_a_dash() -> None:
    line = logging.Formatter(TEXT_FORMAT).format(_record("started"))

    assert "[request_id=-] [job_id=-] started" in line


def test_json_line_has_the_ids_and_the_extra_fields() -> None:
    with job_scope("job-1"), request_id_scope("request-1"):
        record = _record("step %s finished", "parse", step="parse", duration_ms=12.5, outcome="done")

    document = json.loads(JsonFormatter().format(record))

    assert document == {
        "timestamp": document["timestamp"],
        "level": "INFO",
        "logger": "app.test",
        "message": "step parse finished",
        "request_id": "request-1",
        "job_id": "job-1",
        "step": "parse",
        "duration_ms": 12.5,
        "outcome": "done",
    }
    assert document["timestamp"].endswith("+00:00")


def test_json_line_leaves_out_ids_that_do_not_apply() -> None:
    document = json.loads(JsonFormatter().format(_record("worker started")))

    assert "request_id" not in document and "job_id" not in document


def test_explicit_job_id_of_a_record_wins_over_the_scope() -> None:
    # The API names the job it has just created; there is no job scope there.
    record = _record("upload accepted", job_id="job-7")

    assert json.loads(JsonFormatter().format(record))["job_id"] == "job-7"


def test_json_line_carries_the_traceback_and_survives_odd_values() -> None:
    try:
        raise ValueError("broken")
    except ValueError:
        record = logging.LogRecord("app.test", logging.ERROR, __file__, 1, "failed", (), __import__("sys").exc_info())
    record.identifier = uuid.UUID(int=7)
    LogContextFilter().filter(record)

    document = json.loads(JsonFormatter().format(record))

    assert "ValueError: broken" in document["exception"]
    assert document["identifier"] == str(uuid.UUID(int=7))


@pytest.mark.parametrize(("log_format", "is_json"), [("text", False), ("json", True)])
def test_configure_logging_installs_the_chosen_format(log_format, is_json) -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        configure_logging("INFO", log_format)
        (handler,) = root.handlers
        assert isinstance(handler.formatter, JsonFormatter) is is_json
        assert any(isinstance(item, LogContextFilter) for item in handler.filters)
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def test_log_format_setting_accepts_any_letter_case(monkeypatch) -> None:
    monkeypatch.setenv("LOG_FORMAT", " JSON ")
    assert Settings(_env_file=None).log_format == "json"
    monkeypatch.delenv("LOG_FORMAT")
    assert Settings(_env_file=None).log_format == "text"
