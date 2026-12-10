"""Education entries: the level of each degree and its field of study.

Institutions and years are deliberately left out: the profile has no field
for them, and graduation years are a proxy for age.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import cast

from app.schemas.profile import EducationLevel, ParsedEducationV1
from app.services.resume_parser.lexicon import alternation, get_lexicon, get_privacy_lexicon, normalize_label
from app.services.resume_parser.sections import EDUCATION, Section
from app.services.resume_parser.skills import is_skill_term
from app.services.resume_parser.text import strip_bullet

MAX_FIELD_CHARS = 100
_MAX_FIELD_WORDS = 7
_LEVEL_ORDER = ("doctorate", "master", "bachelor", "vocational", "secondary", "other")
_DEFAULT_FIELDS = {"mba": "Business Administration", "emba": "Business Administration"}
_SMALL_WORDS = frozenset({"and", "of", "in", "for", "the", "to", "with"})

# What may stand between a degree name and its field: "Bachelor's degree (Hons) in ...".
_DEGREE_TAIL = re.compile(
    r"^(?:'s|s')?(?:\s+degree)?(?:\s*\(\s*(?:hons|honours|honors)\.?\s*\))?(?:\s+with\s+hono[u]?rs)?",
    re.IGNORECASE,
)
_OF = re.compile(r"^\s+of\s+", re.IGNORECASE)
_IN = re.compile(r"^\s*(?:,|:|-|–|—)?\s*(?:in|majoring\s+in|major\s+in|specializing\s+in)\s+", re.IGNORECASE)
_ADJACENT = re.compile(r"^\s*(?:,|:|-|–|—|\()?\s*")
_FIELD_END = re.compile(r"\s*(?:[,;|():\[\]\d]|\s[-–—]\s|\s(?:at|from|with)\s|\.\s|\.$|$)", re.IGNORECASE)
_FIELD_SHAPE = re.compile(r"^[^\W\d_][^\W\d_ &/'\-.]*(?: [^\W\d_&/][^\W\d_ &/'\-.]*| &| /)*$")
_NEXT_WORD = re.compile(r"^\s+([A-Za-z]+)")
_FIELD_JOIN = re.compile(r"\s+(?:and|&)\s+", re.IGNORECASE)
_CITY_BEFORE = re.compile(r"[A-Za-z.]\s*,\s*$")


@dataclass(frozen=True, slots=True)
class _Patterns:
    levels: re.Pattern[str]
    level_of: dict[str, str]
    cased: re.Pattern[str]
    cased_of: dict[str, str]
    fields: re.Pattern[str]
    field_names: dict[str, str]
    institution: re.Pattern[str]


@lru_cache(maxsize=1)
def _patterns() -> _Patterns:
    lexicon = get_lexicon()
    level_of = {" ".join(phrase.split()): level for phrase, level in lexicon.education_levels}
    cased_of = dict(lexicon.education_levels_cased)
    field_names = {name.lower(): name for name in lexicon.fields_of_study}
    return _Patterns(
        levels=re.compile(rf"(?<![A-Za-z.])(?:{alternation(tuple(level_of))})(?![A-Za-z])", re.IGNORECASE),
        level_of=level_of,
        cased=re.compile(rf"(?<![A-Za-z.])(?:{alternation(tuple(cased_of))})(?![A-Za-z])"),
        cased_of=cased_of,
        fields=re.compile(rf"(?<![A-Za-z])(?:{alternation(tuple(field_names))})(?![A-Za-z])", re.IGNORECASE),
        field_names=field_names,
        institution=re.compile(rf"(?<![A-Za-z])(?:{alternation(tuple(lexicon.institution_words))})(?![A-Za-z])", re.I),
    )


@dataclass(frozen=True, slots=True)
class _LevelHit:
    level: str
    phrase: str
    end: int


def _level_hits(line: str) -> list[_LevelHit]:
    patterns = _patterns()
    hits: list[_LevelHit] = []
    for match in patterns.levels.finditer(line):
        phrase = " ".join(match.group().lower().split())
        hits.append(_LevelHit(patterns.level_of[phrase], phrase, match.end()))
    for match in patterns.cased.finditer(line):
        abbreviation = match.group()
        if _is_not_a_degree(line, match.start(), match.end(), abbreviation):
            continue
        hits.append(_LevelHit(patterns.cased_of[abbreviation], abbreviation.lower(), match.end()))
    return hits


def _is_not_a_degree(line: str, start: int, end: int, abbreviation: str) -> bool:
    """Rule out "MS Office" (a product) and "Boston, MA" (a state) for two-letter degree names."""
    following = _NEXT_WORD.match(line[end:])
    if following is not None:
        if following.group(1).lower() == "in":
            return False
        if is_skill_term(f"{abbreviation} {following.group(1)}"):
            return True
    is_region = abbreviation.replace(".", "") in get_privacy_lexicon().region_codes
    return is_region and bool(_CITY_BEFORE.search(line[:start]))


def _known_field(text: str) -> str | None:
    """The longest known field of study mentioned in ``text``, in its dictionary spelling."""
    patterns = _patterns()
    best: str | None = None
    for match in patterns.fields.finditer(text):
        name = patterns.field_names[" ".join(match.group().lower().split())]
        if best is None or len(name) > len(best):
            best = name
    return best


def _tidy_field(text: str) -> str | None:
    field = re.sub(r"\s+", " ", text).strip(" .,;:-–—/&'\"")
    if not field or len(field) > MAX_FIELD_CHARS or len(field.split()) > _MAX_FIELD_WORDS:
        return None
    if "[" in field or not _FIELD_SHAPE.match(field) or _patterns().institution.search(field):
        return None
    if field.isupper() or field.islower():
        words = field.lower().split()
        field = " ".join(
            word if position and word in _SMALL_WORDS else word.capitalize() for position, word in enumerate(words)
        )
    return field


def _until_delimiter(text: str) -> str:
    end = _FIELD_END.search(text)
    return text[: end.start()] if end else text


def _after(pattern: re.Pattern[str], text: str) -> str:
    """``text`` without the leading part ``pattern`` matches."""
    match = pattern.match(text)
    return text[match.end():] if match else text


def _leading_fields(text: str) -> str | None:
    """Known fields of study at the start of ``text``: "Accounting and Finance", "Chemistry"."""
    field_names = _patterns().field_names
    parts = [" ".join(part.lower().split()) for part in _FIELD_JOIN.split(text.strip())]
    if len(parts) > 1 and all(part in field_names for part in parts):
        return " and ".join(field_names[part] for part in parts)
    known = _known_field(text)
    if known and text.lower().startswith(known.lower()):
        return known
    return None


def _field_after(line: str, hit: _LevelHit) -> str | None:
    """Field of study written after the degree name on the same line."""
    lexicon = get_lexicon()
    rest = _after(_DEGREE_TAIL, line[hit.end:])

    named: str | None = None
    of = _OF.match(rest)
    if of:
        subject = _until_delimiter(rest[of.end():])
        head, _, tail = re.sub(r"\s+in\s+", "\0", subject, count=1, flags=re.IGNORECASE).partition("\0")
        rest = rest[of.end() + len(head):]
        if normalize_label(head) not in lexicon.generic_degree_fields:
            named = _tidy_field(head) or _known_field(head)
        if named and not tail:
            return named
    stated = _IN.match(rest)
    if stated:
        free = _until_delimiter(rest[stated.end():])
        known = _known_field(free)
        if known and free[:1].islower():
            return known  # "in progress, computer science": free text in lower case is not a title
        return _tidy_field(free) or known or named
    if named:
        return named
    # Without "in" or "of" the next words may as well be the institution: only known fields count.
    return _leading_fields(_until_delimiter(_after(_ADJACENT, rest)))


def _entry_for(lines: Sequence[str], index: int, hits: Sequence[_LevelHit]) -> ParsedEducationV1:
    hit = min(hits, key=lambda candidate: (_LEVEL_ORDER.index(candidate.level), candidate.end))
    line = lines[index]
    field = _field_after(line, hit) or _DEFAULT_FIELDS.get(hit.phrase) or _known_field(line)
    if field is None:
        for neighbour in (index + 1, index - 1):
            if 0 <= neighbour < len(lines) and not _level_hits(lines[neighbour]):
                field = _known_field(lines[neighbour])
                if field:
                    break
    return ParsedEducationV1(level=cast(EducationLevel, hit.level), field=field)


def extract_education(sections: Sequence[Section]) -> list[ParsedEducationV1]:
    """Education entries of a resume, highest level first, without duplicates."""
    entries: list[ParsedEducationV1] = []
    for section in sections:
        if section.kind != EDUCATION:
            continue
        lines = [strip_bullet(line.text) for line in section.lines]
        hits = [_level_hits(line) for line in lines]
        for index, line in enumerate(lines):
            if hits[index]:
                entries.append(_entry_for(lines, index, hits[index]))
            elif _patterns().institution.search(line) and not _has_neighbouring_degree(hits, index):
                # A school without a named degree still tells the field of study, when it names one.
                field = _known_field(line)
                if field:
                    entries.append(ParsedEducationV1(level="other", field=field))

    unique: list[ParsedEducationV1] = []
    for entry in sorted(entries, key=lambda item: _LEVEL_ORDER.index(item.level)):
        if entry not in unique:
            unique.append(entry)
    return unique


def _has_neighbouring_degree(hits: Sequence[Sequence[_LevelHit]], index: int) -> bool:
    neighbours = (index - 2, index - 1, index + 1, index + 2)
    return any(hits[neighbour] for neighbour in neighbours if 0 <= neighbour < len(hits))
