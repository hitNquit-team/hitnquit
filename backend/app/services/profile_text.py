"""Profile text template ``profile-text-v2``, shared by candidates and history.

Model 2 compares a candidate with historical employees by the cosine
similarity of their profile vectors, so both sides have to be described by
the same facts in the same layout. This module is the only place that turns
a person into profile text: a candidate and a historical employee are first
reduced to the same ``ProfileFeatures`` and then rendered by one function.

The template holds only what is known on the day of hiring:

    Position: <the position the person is hired for>
    Department: <its department>
    Experience: <whole years of work experience before hiring>
    Education: <highest level>, <field of study>
    Previous roles: <earlier job titles, most recent first>
    Skills: <hard skills>
    Soft skills: <soft skills>

A line is written only when its feature is known; nothing is rendered as
"unknown" and nothing is invented. The text has no place for:

* the target or anything recorded after hiring - tenure, exit date or reason,
  satisfaction and performance scores, promotions;
* the person's own income, overtime or work-life balance. Working conditions
  may only come from the vacancy, and ``profile-text-v2`` renders none: the
  historical side has no vacancy description to pair them with, so they would
  move every candidate vector away from every historical one;
* protected characteristics and their proxies (age, gender, marital status,
  distance from home);
* free resume text: of a soft skill only its dictionary name is rendered,
  never the quote that supports it.

The lines are ordered from the most to the least important and the lists are
capped, because the embedding model reads at most 256 word pieces: a typical
profile stays far below that, and when a very long one is cut, the tail of
the skill list goes first.

The version constant travels with every stored vector
(``resumes.profile_text_version``). Any change to the lines, labels, caps or
value formatting needs a new version, because vectors built from different
templates are not comparable.
"""
from __future__ import annotations

import numbers
from dataclasses import dataclass
from typing import Iterable

from app.schemas.profile import EducationLevel, ParsedProfileV1

PROFILE_TEXT_VERSION = "profile-text-v2"

MAX_VALUE_LENGTH = 200
MAX_PREVIOUS_ROLES = 5
MAX_HARD_SKILLS = 30
MAX_SOFT_SKILLS = 10

# Lowest to highest; "other" says nothing about the level, so it ranks last.
EDUCATION_RANK: dict[str, int] = {
    "other": 0,
    "secondary": 1,
    "vocational": 2,
    "bachelor": 3,
    "master": 4,
    "doctorate": 5,
}


@dataclass(frozen=True, slots=True)
class VacancyContext:
    """The vacancy a candidate is considered for.

    ``description`` is accepted so that a vacancy row can be passed as it is,
    but ``profile-text-v2`` does not render it (see the module docstring).
    """

    title: str
    department: str | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True)
class HistoricalHiringRecord:
    """What an HR record says about an employee as of the day of hiring.

    The fields are the complete list of what historical data may contribute to
    a profile. There is deliberately no field for tenure, exit information,
    pay, overtime, survey scores or personal attributes, so an importer cannot
    pass them into the text by mistake.
    """

    position: str | None = None
    department: str | None = None
    prior_experience_months: int | None = None
    education_level: EducationLevel | None = None
    education_field: str | None = None


@dataclass(frozen=True, slots=True)
class ProfileFeatures:
    """Hiring-time facts about one person: the only input of the renderer."""

    position: str | None = None
    department: str | None = None
    experience_months: int | None = None
    education_level: EducationLevel | None = None
    education_field: str | None = None
    previous_roles: tuple[str, ...] = ()
    hard_skills: tuple[str, ...] = ()
    soft_skills: tuple[str, ...] = ()


def candidate_profile_features(profile: ParsedProfileV1, vacancy: VacancyContext) -> ProfileFeatures:
    """Describe a candidate: the vacancy gives the position, the resume the background.

    Not used from the parsed profile: ``headline`` (it repeats the latest role
    or states a wish, while the position is the vacancy), role durations (the
    total is rendered once as experience) and soft-skill quotes (free resume
    text). Of several education entries the highest level is kept, the first
    one on a tie, which is what an HR record holds for a historical employee.
    """
    if _clean(vacancy.title) is None:
        raise ValueError("vacancy title is required to build a candidate profile text")

    highest = max(
        profile.education,
        key=lambda entry: EDUCATION_RANK[entry.level],
        default=None,
    )
    return ProfileFeatures(
        position=vacancy.title,
        department=vacancy.department,
        experience_months=profile.total_experience_months,
        education_level=None if highest is None else highest.level,
        education_field=None if highest is None else highest.field,
        previous_roles=tuple(role.title for role in profile.roles),
        hard_skills=tuple(profile.hard_skills),
        soft_skills=tuple(item.skill for item in profile.soft_skills),
    )


def historical_profile_features(record: HistoricalHiringRecord) -> ProfileFeatures:
    """Describe a historical employee by the same features as a candidate."""
    return ProfileFeatures(
        position=record.position,
        department=record.department,
        experience_months=record.prior_experience_months,
        education_level=record.education_level,
        education_field=record.education_field,
    )


def render_profile_text(features: ProfileFeatures) -> str:
    """Render features into ``profile-text-v2``; the same features give the same text."""
    lines: list[str] = []

    def add(label: str, value: str | None) -> None:
        if value:
            lines.append(f"{label}: {value}")

    add("Position", _clean(features.position))
    add("Department", _clean(features.department))
    add("Experience", _experience(features.experience_months))
    add("Education", _education(features.education_level, features.education_field))
    add("Previous roles", "; ".join(_unique(features.previous_roles, limit=MAX_PREVIOUS_ROLES)))
    add("Skills", ", ".join(_unique(features.hard_skills, limit=MAX_HARD_SKILLS, ordered=True)))
    add("Soft skills", ", ".join(_unique(features.soft_skills, limit=MAX_SOFT_SKILLS, ordered=True)))

    if not lines:
        raise ValueError("profile has no features to render")
    return "\n".join(lines)


def build_candidate_profile_text(profile: ParsedProfileV1, vacancy: VacancyContext) -> str:
    """Profile text of a candidate considered for ``vacancy``."""
    return render_profile_text(candidate_profile_features(profile, vacancy))


def build_historical_profile_text(record: HistoricalHiringRecord) -> str:
    """Profile text of a historical employee, in the layout used for candidates."""
    return render_profile_text(historical_profile_features(record))


def _clean(value: str | None) -> str | None:
    """Collapse whitespace (a value can never start a new line) and bound the length."""
    if value is None:
        return None
    text = " ".join(str(value).split())[:MAX_VALUE_LENGTH].strip()
    return text or None


def _unique(values: Iterable[str], *, limit: int, ordered: bool = False) -> list[str]:
    """Clean values and drop case-insensitive duplicates.

    Without ``ordered`` the given order is kept (most recent role first) and
    the first spelling wins. With it the result does not depend on the input
    order at all: values are sorted and, of two spellings that differ only in
    case, the one that sorts first is kept.
    """
    chosen: dict[str, str] = {}
    for value in values:
        text = _clean(value)
        if text is None:
            continue
        key = text.casefold()
        if key not in chosen:
            chosen[key] = text
        elif ordered:
            chosen[key] = min(chosen[key], text)
    result = sorted(chosen.items()) if ordered else list(chosen.items())
    return [text for _, text in result[:limit]]


def _experience(months: int | None) -> str | None:
    """Whole years: resumes give months and HR tables whole years, both end up the same."""
    if months is None:
        return None
    if isinstance(months, bool) or not isinstance(months, numbers.Integral) or months < 0:
        raise ValueError("experience_months must be a non-negative integer")
    years = int(months) // 12
    if years == 0:
        return "less than 1 year"
    return "1 year" if years == 1 else f"{years} years"


def _education(level: str | None, field: str | None) -> str | None:
    if level is None:
        return None
    if level not in EDUCATION_RANK:
        raise ValueError("education_level is not a parsed-profile-v1 education level")
    study = _clean(field)
    if level == "other":
        return study
    return level if study is None else f"{level}, {study}"
