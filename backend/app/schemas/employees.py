"""Public shape of a candidate or employee profile."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.statuses import EmployeeStatus, ResumeProcessingStatus
from app.schemas.profile import ParsedProfileV1


class EmployeeProfileResponse(BaseModel):
    """What is known about a person after their resume was processed.

    There is deliberately no name, contact or file name here: none of them
    is stored outside the original file, and the original is never returned
    by the API. The only text of the resume in the profile is the short
    quote that supports each soft skill; it comes from the masked text, and
    masking is best effort (docs/ingestion/PARSER.md).
    """

    model_config = ConfigDict(extra="forbid")

    employee_id: uuid.UUID
    status: EmployeeStatus = Field(
        description="`candidate` for an uploaded resume; other values come from the HR import.",
    )
    processing_status: ResumeProcessingStatus | None = Field(
        description=(
            "State of the latest resume: pending (queued), processing, "
            "completed or failed. null when the person has no resume."
        ),
    )
    profile: ParsedProfileV1 | None = Field(
        description=(
            "Normalised profile (parsed-profile-v1) of the latest resume. null "
            "until the resume is parsed, and when parsing failed."
        ),
    )
    parser_version: str | None = Field(
        description="Version of the parser or import that produced the profile.",
        examples=["local-rules-v1"],
    )
    profile_text_version: str | None = Field(
        description="Template the profile was turned into text with before vectorization.",
        examples=["profile-text-v2"],
    )
    embedding_model: str | None = Field(
        description="Model and revision that produced the profile vector; null until it exists.",
        examples=["sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41"],
    )
    resume_created_at: datetime | None = Field(
        description="When the latest resume was received; null when there is none.",
    )


_EXAMPLE_EMPLOYEE_ID = "de000000-0000-4000-8000-00000000a150"

EMPLOYEE_PROFILE_EXAMPLES: dict[str, dict[str, Any]] = {
    "parsed": {
        "summary": "Resume processed",
        "value": {
            "employee_id": _EXAMPLE_EMPLOYEE_ID,
            "status": "candidate",
            "processing_status": "completed",
            "profile": {
                "schema_version": "parsed-profile-v1",
                "parser_version": "local-rules-v1",
                "headline": "Account Manager",
                "hard_skills": ["CRM", "Excel", "Negotiation"],
                "soft_skills": [
                    {"skill": "Communication", "evidence": "Presented quarterly results to 40 clients"},
                ],
                "roles": [
                    {"title": "Account Manager", "duration_months": 30, "is_current": True},
                    {"title": "Sales Assistant", "duration_months": 18, "is_current": False},
                ],
                "total_experience_months": 48,
                "education": [{"level": "bachelor", "field": "Marketing"}],
            },
            "parser_version": "local-rules-v1",
            "profile_text_version": "profile-text-v2",
            "embedding_model": "sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
            "resume_created_at": "2026-12-10T09:30:00Z",
        },
    },
    "pending": {
        "summary": "Resume accepted, not processed yet",
        "value": {
            "employee_id": _EXAMPLE_EMPLOYEE_ID,
            "status": "candidate",
            "processing_status": "pending",
            "profile": None,
            "parser_version": None,
            "profile_text_version": None,
            "embedding_model": None,
            "resume_created_at": "2026-12-10T09:30:00Z",
        },
    },
}
