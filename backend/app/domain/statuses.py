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
#   INTERNAL_ERROR  the handler raised an unexpected exception on every attempt
#   WORKER_TIMEOUT  the worker stopped answering on every attempt (crash, kill)
JobErrorCode = Literal["INTERNAL_ERROR", "WORKER_TIMEOUT"]

# Roles of docs/ARCHITECTURE.md, section 8.
UserRole = Literal["admin", "hr_manager", "analyst", "viewer"]
