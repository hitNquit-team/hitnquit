"""The local baseline parser: rules and a skill dictionary, no model and no network."""
from __future__ import annotations

import datetime
import re
from collections.abc import Sequence

from app.schemas.profile import ParsedEducationV1, ParsedProfileV1, ParsedRoleV1, ParsedSoftSkillV1
from app.services.resume_parser.dates import union_months
from app.services.resume_parser.education import extract_education
from app.services.resume_parser.errors import ParsingFailedError, ResumeParsingError
from app.services.resume_parser.extraction import extract_text
from app.services.resume_parser.interface import ParsedResume
from app.services.resume_parser.roles import (
    RoleEntry,
    extract_roles,
    most_recent_first,
    role_header_lines,
    stated_title,
)
from app.services.resume_parser.sanitizer import contains_personal_data, sanitize
from app.services.resume_parser.sections import SKILLS, Section, split_sections
from app.services.resume_parser.skills import extract_hard_skills
from app.services.resume_parser.soft_skills import extract_soft_skills

PARSER_VERSION = "local-rules-v1"

_MAX_HEADLINE_CHARS = 200
# "8+ years of experience", used only when no role of the resume carries dates.
_STATED_EXPERIENCE = re.compile(
    r"(?<![\d.,])(\d{1,2})\s*\+?\s*(?:years?|yrs?)['’]?\s+(?:of\s+)?(?:[a-z\-]+\s+){0,3}experience", re.IGNORECASE
)
_MAX_STATED_YEARS = 60


class RuleBasedResumeParser:
    """Turns the bytes of a PDF or DOCX resume into a ``parsed-profile-v1`` profile.

    ``reference_date`` is the day an ongoing role ("Present", "to date") is
    measured up to. It defaults to today in UTC and exists so that results can
    be reproduced. Everything else is a pure function of the document.
    """

    parser_version: str = PARSER_VERSION

    def __init__(self, *, reference_date: datetime.date | None = None) -> None:
        self._reference_date = reference_date

    def parse(self, content: bytes, *, mime_type: str) -> ParsedResume:
        text = extract_text(content, mime_type)
        reference_date = self._reference_date or datetime.datetime.now(datetime.timezone.utc).date()
        failure: str | None = None
        try:
            return _analyse(text, reference_date, self.parser_version)
        except ResumeParsingError:
            raise
        except Exception as error:  # noqa: BLE001 - an internal fault must not surface with resume text attached
            failure = type(error).__name__
        # Raised outside the handler: the original exception may quote the resume and must not be chained.
        raise ParsingFailedError(f"the resume could not be analysed ({failure})")


def _analyse(text: str, reference_date: datetime.date, parser_version: str) -> ParsedResume:
    sanitized = sanitize(text)
    sections = split_sections(sanitized.text)
    names = sanitized.names

    found_roles = [role for role in extract_roles(sections, reference_date) if _is_clean(role.title, names)]
    roles = most_recent_first(found_roles)
    education = [_clean_education(entry, names) for entry in extract_education(sections)]
    title_lines, nearby_lines = role_header_lines(sections, found_roles)
    hard_skills = extract_hard_skills(sections, title_lines=title_lines, nearby_lines=nearby_lines)
    soft_skills = [skill for skill in extract_soft_skills(sections) if _is_clean(skill.evidence, names)]

    if not _is_resume(sections, roles, education, hard_skills):
        raise ParsingFailedError("the document does not look like a resume")

    profile = ParsedProfileV1(
        parser_version=parser_version,
        headline=_headline(sections, roles, names),
        hard_skills=hard_skills,
        soft_skills=[ParsedSoftSkillV1(skill=skill.skill, evidence=skill.evidence) for skill in soft_skills],
        roles=[
            ParsedRoleV1(title=role.title, duration_months=role.duration_months, is_current=role.is_current)
            for role in roles
        ],
        total_experience_months=_total_experience(sections, roles),
        education=_unique(education),
    )
    return ParsedResume(profile=profile, sanitized_text=sanitized.text)


def _is_clean(value: str, names: Sequence[str]) -> bool:
    return not contains_personal_data(value, names)


def _clean_education(entry: ParsedEducationV1, names: Sequence[str]) -> ParsedEducationV1:
    if entry.field is not None and not _is_clean(entry.field, names):
        return ParsedEducationV1(level=entry.level, field=None)
    return entry


def _unique(entries: Sequence[ParsedEducationV1]) -> list[ParsedEducationV1]:
    unique: list[ParsedEducationV1] = []
    for entry in entries:
        if entry not in unique:
            unique.append(entry)
    return unique


def _is_resume(
    sections: Sequence[Section],
    roles: Sequence[RoleEntry],
    education: Sequence[ParsedEducationV1],
    hard_skills: Sequence[str],
) -> bool:
    """A resume shows at least one of: a role, an education entry, a skills section with known skills."""
    if roles or education:
        return True
    return bool(hard_skills) and any(section.kind == SKILLS and section.lines for section in sections)


def _headline(sections: Sequence[Section], roles: Sequence[RoleEntry], names: Sequence[str]) -> str | None:
    """Title of the most recent role, or the position the resume says it is aimed at."""
    candidates = [roles[0].title] if roles else []
    stated = stated_title(sections)
    if stated is not None:
        candidates.append(stated)
    for candidate in candidates:
        if _is_clean(candidate, names):
            return candidate[:_MAX_HEADLINE_CHARS]
    return None


def _total_experience(sections: Sequence[Section], roles: Sequence[RoleEntry]) -> int | None:
    """Months covered by the roles, overlaps counted once.

    Dated roles are merged on the calendar. A role that only states its
    length ("2 years") cannot be placed, so its months are added. When no
    role says anything, a total stated in words ("8+ years of experience")
    is used; otherwise the answer is unknown.
    """
    intervals = [(role.measured.first_month, role.measured.last_month) for role in roles if role.measured is not None]
    stated = [role.stated_months for role in roles if role.measured is None and role.stated_months is not None]
    if intervals or stated:
        return union_months(intervals) + sum(stated)
    for section in sections:
        if section.kind not in ("header", "summary", "objective"):
            continue
        for line in section.lines:
            match = _STATED_EXPERIENCE.search(line.text)
            if match and int(match.group(1)) <= _MAX_STATED_YEARS:
                return int(match.group(1)) * 12
    return None
