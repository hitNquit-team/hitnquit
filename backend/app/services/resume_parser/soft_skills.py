"""Soft skills, each with the sentence of the resume that supports it.

A soft skill is a claim about behaviour, so it is reported only together with
a quote: the sentence or bullet of the sanitized text in which the skill is
named ("strong communication skills") or shown ("collaborated with ...").
Phrases live in ``data/soft_skills.json``; ``aliases`` name the skill,
``cues`` are wordings that demonstrate it.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.schemas.profile import ParsedSoftSkillV1
from app.services.resume_parser.dates import find_periods
from app.services.resume_parser.lexicon import load_data
from app.services.resume_parser.sections import SKILLS, Section, skill_label_content
from app.services.resume_parser.text import strip_bullet

MAX_EVIDENCE_CHARS = 500
_MIN_EVIDENCE_CHARS = 3

# Where a statement is worth most as evidence: what the person did, then what
# they say about themselves, then a bare list of skills.
_DEMONSTRATED = frozenset({"experience", "projects", "volunteering", "awards"})
_IGNORED = frozenset(
    {"references", "contact", "personal", "languages", "interests", "publications", "education", "memberships"}
)
_TIER_DEMONSTRATED, _TIER_STATED, _TIER_LISTED = 0, 1, 2

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[(])")
_WORD_SPLIT = re.compile(r"[\s\-]+")
_PLACEHOLDER = re.compile(r"\[[A-Z_]+\]")
_DIGIT_RUN = re.compile(r"\d{5,}")


@dataclass(frozen=True, slots=True)
class _SoftSkill:
    name: str
    pattern: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class _Evidence:
    tier: int
    has_placeholder: bool
    order: int
    quote: str


def _phrase_pattern(phrase: str) -> str:
    """Regex for one phrase: words may be joined by spaces or hyphens, a trailing ``*`` is any word ending."""
    parts = []
    for word in _WORD_SPLIT.split(phrase.strip()):
        if not word:
            continue
        parts.append(re.escape(word[:-1]) + r"\w*" if word.endswith("*") else re.escape(word))
    return r"[\s\-]+".join(parts)


@lru_cache(maxsize=1)
def _soft_skills() -> tuple[_SoftSkill, ...]:
    skills: list[_SoftSkill] = []
    for entry in load_data("soft_skills.json")["skills"]:
        phrases = {str(entry["name"]), *map(str, entry.get("aliases", ())), *map(str, entry.get("cues", ()))}
        ordered = sorted(phrases, key=lambda phrase: (-len(phrase), phrase))
        alternatives = "|".join(_phrase_pattern(phrase) for phrase in ordered)
        pattern = re.compile(rf"(?<![\w\-])(?:{alternatives})(?![\w\-])", re.IGNORECASE)
        skills.append(_SoftSkill(str(entry["name"]), pattern))
    return tuple(sorted(skills, key=lambda skill: skill.name))


def _sentences(line: str) -> list[str]:
    """Sentences of a line; each is an exact substring of the line."""
    return [part.strip() for part in _SENTENCE_BREAK.split(strip_bullet(line)) if part.strip()]


def _quote(sentence: str) -> str | None:
    """The sentence as evidence, or None when it must not be quoted (dates, long numbers)."""
    quote = sentence
    if len(quote) > MAX_EVIDENCE_CHARS:
        cut = quote.rfind(" ", 0, MAX_EVIDENCE_CHARS)
        quote = quote[: cut if cut > 0 else MAX_EVIDENCE_CHARS].rstrip(" ,;:-")
    if len(quote) < _MIN_EVIDENCE_CHARS or _DIGIT_RUN.search(quote) or find_periods(quote):
        return None
    return quote


def extract_soft_skills(sections: Sequence[Section]) -> list[ParsedSoftSkillV1]:
    """Soft skills found in ``sections``, alphabetical, each with its best supporting quote."""
    best: dict[str, _Evidence] = {}
    order = 0
    for section in sections:
        if section.kind in _IGNORED:
            continue
        for line in section.lines:
            listed = section.kind == SKILLS or skill_label_content(line.text) is not None
            if listed:
                tier = _TIER_LISTED
            elif section.kind in _DEMONSTRATED:
                tier = _TIER_DEMONSTRATED
            else:
                tier = _TIER_STATED
            for sentence in _sentences(line.text):
                order += 1
                quote = _quote(sentence)
                if quote is None:
                    continue
                candidate = _Evidence(tier, bool(_PLACEHOLDER.search(quote)), order, quote)
                for skill in _soft_skills():
                    if not skill.pattern.search(quote):
                        continue
                    current = best.get(skill.name)
                    if current is None or _rank(candidate) < _rank(current):
                        best[skill.name] = candidate
    return [ParsedSoftSkillV1(skill=name, evidence=best[name].quote) for name in sorted(best)]


def _rank(evidence: _Evidence) -> tuple[int, bool, int]:
    return (evidence.tier, evidence.has_placeholder, evidence.order)
