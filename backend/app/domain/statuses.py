"""Closed sets of values shared by the database constraints, the ORM and the API."""
from __future__ import annotations

from typing import Literal

# `unknown` is written by the HR import when the source has no attrition flag.
EmployeeStatus = Literal["candidate", "active", "exited", "unknown"]

ResumeProcessingStatus = Literal["pending", "processing", "completed", "failed"]

JobStatus = Literal["queued", "processing", "completed", "failed"]

JobType = Literal["parse_and_predict"]

# Why a job failed. Stored in jobs.error_code and returned by the API: a code,
# never a free-text message, so nothing from a document can leak through it.
#   UNREADABLE_DOCUMENT  no text could be read from the file: empty, corrupt,
#                        protected, or a scan without a text layer
#   PARSING_FAILED       the text was read, but it is not a resume the parser
#                        can turn into a profile
#   EMBEDDING_FAILED     the profile could not be turned into a vector on any attempt
#   PREDICTION_FAILED    Model 2 could not calculate or save a prediction
#   INTERNAL_ERROR       the handler raised an unexpected exception on every attempt
#   WORKER_TIMEOUT       the worker stopped answering on every attempt (crash, kill)
JobErrorCode = Literal[
    "UNREADABLE_DOCUMENT",
    "PARSING_FAILED",
    "EMBEDDING_FAILED",
    "PREDICTION_FAILED",
    "INTERNAL_ERROR",
    "WORKER_TIMEOUT",
]

# Roles of docs/ARCHITECTURE.md, section 8.
UserRole = Literal["admin", "hr_manager", "analyst", "viewer"]
