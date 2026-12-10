"""Structured candidate profile produced by Model 1 (``parsed-profile-v1``).

The profile is everything the rest of the system knows about a resume: it is
stored in ``resumes.parsed_skills``, returned by the API and turned into the
text that gets vectorized. The original document stays in file storage.

It deliberately has no place for a name, contacts, employers, calendar dates
or any protected characteristic (gender, age, marital status). Role history
keeps durations rather than dates, because the years of a career are a proxy
for age.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PARSED_PROFILE_SCHEMA_VERSION = "parsed-profile-v1"

EducationLevel = Literal[
    "secondary",
    "vocational",
    "bachelor",
    "master",
    "doctorate",
    "other",
]


class ParsedRoleV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        min_length=1,
        max_length=200,
        description="Job title as written in the resume, trimmed.",
    )
    duration_months: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Length of the role in months; null when the resume gives no "
            "usable dates for it."
        ),
    )
    is_current: bool = Field(
        default=False,
        description="True when the resume marks the role as ongoing.",
    )


class ParsedSoftSkillV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: str = Field(
        min_length=1,
        max_length=100,
        description="Soft skill, as named in the skill dictionary.",
    )
    evidence: str = Field(
        min_length=1,
        max_length=500,
        description=(
            "Quote from the sanitized resume text that supports the skill. A "
            "soft skill without a quote is not reported."
        ),
    )


class ParsedEducationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: EducationLevel = Field(description="Highest level this entry describes.")
    field: str | None = Field(
        default=None,
        max_length=200,
        description="Field of study, when the resume states one.",
    )


class ParsedProfileV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["parsed-profile-v1"] = Field(
        default=PARSED_PROFILE_SCHEMA_VERSION,
        description="Version of this structure.",
    )
    parser_version: str = Field(
        min_length=1,
        description="Version of the parser implementation that produced the profile.",
    )
    headline: str | None = Field(
        default=None,
        max_length=200,
        description="Title of the most recent role, or the stated target position.",
    )
    hard_skills: list[str] = Field(
        default_factory=list,
        description=(
            "Canonical names from the skill dictionary, without duplicates, "
            "in alphabetical order."
        ),
    )
    soft_skills: list[ParsedSoftSkillV1] = Field(
        default_factory=list,
        description="Soft skills, each with the quote that supports it.",
    )
    roles: list[ParsedRoleV1] = Field(
        default_factory=list,
        description="Role history, most recent first.",
    )
    total_experience_months: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Months of work experience covered by the role history, with "
            "overlapping roles counted once; null when no role has dates."
        ),
    )
    education: list[ParsedEducationV1] = Field(
        default_factory=list,
        description="Education entries, highest level first.",
    )
