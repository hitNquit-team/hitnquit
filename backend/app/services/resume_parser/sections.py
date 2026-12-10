"""Split resume text into its sections by their headings."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.resume_parser.dates import find_periods
from app.services.resume_parser.lexicon import get_lexicon, normalize_label
from app.services.resume_parser.text import BULLET_PREFIX, is_bullet

HEADER = "header"
EXPERIENCE = "experience"
EDUCATION = "education"
SKILLS = "skills"

_MAX_HEADING_CHARS = 60
_MAX_HEADING_WORDS = 6
# "Skills: Python, SQL" - a heading with its content on the same line.
_INLINE_HEADING = re.compile(r"^([^:|]{2,40}?)\s*[:|]\s*(\S.*)$")
_LABEL = re.compile(r"^([^:|]{2,40}?)\s*:\s*(?:\|\s*)?(\S.*)$")

# Inside a role entry these words are labels ("Achievements:", "Tools: ..."),
# not the start of a new section.
_ENTRY_SECTIONS = frozenset({EXPERIENCE, "projects", "volunteering"})
_INLINE_LABEL_KINDS = frozenset({SKILLS, "awards", "summary", "objective", "projects"})
_STANDALONE_LABEL_KINDS = frozenset({"awards", "summary", "objective"})


@dataclass(frozen=True, slots=True)
class Line:
    """One line of the sanitized text with its position in it."""

    number: int
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    """A run of lines under one heading; the lines before the first heading form the header."""

    kind: str
    lines: tuple[Line, ...]


def heading_kind(line: str) -> str | None:
    """Kind of section ``line`` opens, or None when it is not a heading on its own."""
    if not line or len(line) > _MAX_HEADING_CHARS or is_bullet(line):
        return None
    label = normalize_label(line)
    if not label or len(label.split()) > _MAX_HEADING_WORDS:
        return None
    return get_lexicon().section_kinds.get(label)


def inline_heading(line: str) -> tuple[str, str] | None:
    """Return ``(kind, content)`` for a heading followed by its content on the same line."""
    match = _INLINE_HEADING.match(line)
    if match is None or is_bullet(line):
        return None
    kind = get_lexicon().section_kinds.get(normalize_label(match.group(1)))
    if kind is None:
        return None
    return kind, match.group(2).strip()


def skill_label_content(line: str) -> str | None:
    """Content of a ``Tools: ...`` style line, or None when the line has no skill label."""
    match = _LABEL.match(line.removeprefix(BULLET_PREFIX))
    if match is None:
        return None
    label = normalize_label(match.group(1))
    lexicon = get_lexicon()
    if label in lexicon.skill_labels or lexicon.section_kinds.get(label) == SKILLS:
        return match.group(2).strip()
    return None


def has_dated_entry(line: str) -> bool:
    """True when ``line`` looks like the header of a dated entry: not a bullet, with a period."""
    if is_bullet(line):
        return False
    return any(not period.is_single for period in find_periods(line))


def split_sections(text: str) -> list[Section]:
    """Split ``text`` into sections in document order.

    The heading line itself is not part of a section. An inline heading
    contributes its content as the first line of the section it opens.
    """
    lines = [Line(number, raw.strip()) for number, raw in enumerate(text.split("\n")) if raw.strip()]
    standalone = [heading_kind(line.text) for line in lines]
    inline = [None if standalone[i] else inline_heading(line.text) for i, line in enumerate(lines)]

    sections: list[Section] = []
    kind = HEADER
    current: list[Line] = []
    for position, line in enumerate(lines):
        opened = standalone[position]
        inline_match = inline[position]
        if opened is not None and not _is_entry_label(kind, opened, lines, standalone, inline, position):
            sections.append(Section(kind, tuple(current)))
            kind, current = opened, []
        elif inline_match is not None and not (kind in _ENTRY_SECTIONS and inline_match[0] in _INLINE_LABEL_KINDS):
            sections.append(Section(kind, tuple(current)))
            kind, current = inline_match[0], [Line(line.number, inline_match[1])]
        else:
            current.append(line)
    sections.append(Section(kind, tuple(current)))
    return [section for section in sections if section.lines or section.kind != HEADER]


def _is_entry_label(
    kind: str,
    opened: str,
    lines: list[Line],
    standalone: list[str | None],
    inline: list[tuple[str, str] | None],
    position: int,
) -> bool:
    """Tell an "Achievements" label inside a role entry from a real "Achievements" section.

    It is a label when another dated entry follows before the next heading.
    """
    if kind != EXPERIENCE or opened not in _STANDALONE_LABEL_KINDS:
        return False
    for later in range(position + 1, len(lines)):
        if standalone[later] is not None:
            return False
        following = inline[later]
        if following is not None and following[0] not in _INLINE_LABEL_KINDS:
            return False
        if has_dated_entry(lines[later].text):
            return True
    return False
