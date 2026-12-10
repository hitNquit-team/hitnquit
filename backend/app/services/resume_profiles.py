"""The parsed profile of a resume, as stored in ``resumes.parsed_skills``.

Only the structured profile is kept: the resume text itself, even after
masking, is not stored, and the original file stays in file storage.
"""
from __future__ import annotations

from pydantic import ValidationError

from app.db.models import Resume
from app.schemas.profile import PARSED_PROFILE_SCHEMA_VERSION, ParsedProfileV1


def store_parsed_profile(resume: Resume, profile: ParsedProfileV1) -> None:
    """Put the parser's result on the resume row; the caller commits."""
    resume.parsed_skills = profile.model_dump(mode="json")
    resume.parser_version = profile.parser_version


def stored_profile(resume: Resume) -> ParsedProfileV1 | None:
    """Return the profile stored with ``resume``, or None when it has none.

    Rows written before ``parsed-profile-v1`` hold other structures in the
    same column; they are reported as "no profile" instead of failing.
    """
    document = resume.parsed_skills
    if not isinstance(document, dict) or document.get("schema_version") != PARSED_PROFILE_SCHEMA_VERSION:
        return None
    try:
        return ParsedProfileV1.model_validate(document)
    except ValidationError:
        return None
