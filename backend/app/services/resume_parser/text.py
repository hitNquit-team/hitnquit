"""Text normalisation shared by extraction and analysis.

Extraction returns whatever the document libraries produce: ligatures,
non-breaking spaces, icon-font glyphs, tabs, a dozen bullet characters. The
functions here reduce that to one predictable shape — plain lines, one bullet
marker, one cell separator — so every later rule has a single form to match.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence

BULLET = "•"
BULLET_PREFIX = BULLET + " "
# Table cells and tab stops both become this separator.
CELL_SEPARATOR = " | "

# Upper bounds that keep every later regular expression cheap on hostile input.
MAX_TEXT_CHARS = 200_000
MAX_LINE_CHARS = 2_000

_LINE_BREAKS = re.compile(r"\r\n|[\r\x0b\x0c\x85  ]")
# Control and format characters, private-use glyphs of icon fonts, the replacement character.
_INVISIBLE = re.compile(
    "[\x00-\x08\x0e-\x1f\x7f-\x9f­؜​-‏‪-‮⁠-⁤﻿"
    "-￹-�]"
)
_TRANSLATION = str.maketrans(
    {
        "‐": "-",
        "‑": "-",
        "−": "-",
        "‒": "–",
        "―": "—",
        "‘": "'",
        "’": "'",
        "‚": "'",
        "ʼ": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        " ": " ",
    }
)
_BULLET_GLYPHS = "•●▪◦‣∙⁃➢➤❖◆■□✓✔➔►▶○◾◽·*"
_LINE_BULLET = re.compile(
    r"^(?:[" + re.escape(_BULLET_GLYPHS) + r"]\s*|[-–—]\s+|o\s+(?=[A-Z]))(?=\S)"
)
_SPACES = re.compile(r"[  -   　]+")
_EMPTY_CELLS = re.compile(r"(?:\s*\|\s*){2,}")
_EDGE_CELLS = re.compile(r"^(?:\s*\|\s*)+|(?:\s*\|\s*)+$")
_LETTER_SPACED = re.compile(r"^(?:[^\W\d_] ){3,}[^\W\d_]$")
_WORD_GAP = re.compile(r" {2,}")
_SENTENCE_END = re.compile(r"[.!?:;]$")
_CONTINUATION_END = re.compile(r"(?:[,&/\-]|\b(?:and|or|of|the|in|to|for|with|a|an|on|at|by|from|as))$", re.IGNORECASE)
_CONTACT_START = re.compile(r"^\S*(?:@|://|www\.)|^\+?\d")

# A line shorter than this is assumed to end where its author ended it.
_MIN_WRAPPED_LENGTH = 35


def normalize_text(raw: str) -> str:
    """Return ``raw`` as clean lines joined by ``\\n``.

    Deterministic and idempotent. The result is at most ``MAX_TEXT_CHARS``
    long and no line exceeds ``MAX_LINE_CHARS``.
    """
    text = unicodedata.normalize("NFKC", raw[: MAX_TEXT_CHARS * 2])
    text = _LINE_BREAKS.sub("\n", text)
    text = _INVISIBLE.sub("", text).translate(_TRANSLATION)

    lines: list[str] = []
    blank_pending = False
    for raw_line in text.split("\n"):
        for line in _split_long(_normalize_line(raw_line)):
            if not line:
                blank_pending = bool(lines)
                continue
            if blank_pending:
                lines.append("")
                blank_pending = False
            lines.append(line)
    return _truncate("\n".join(lines))


def _normalize_line(line: str) -> str:
    line = _collapse_letter_spacing(line.replace("\t", CELL_SEPARATOR))
    line = _SPACES.sub(" ", line).strip()
    line = _EDGE_CELLS.sub("", _EMPTY_CELLS.sub(CELL_SEPARATOR, line)).strip()
    bullet = _LINE_BULLET.match(line)
    if bullet:
        rest = _EDGE_CELLS.sub("", line[bullet.end():]).strip()
        return BULLET_PREFIX + rest if rest else ""
    return line


def _collapse_letter_spacing(line: str) -> str:
    """Turn ``J O H N   D O E`` into ``JOHN DOE``."""
    stripped = line.strip()
    words = _WORD_GAP.split(stripped)
    if not all(_LETTER_SPACED.match(word) for word in words):
        return line
    return " ".join(word.replace(" ", "") for word in words)


def _split_long(line: str) -> list[str]:
    if len(line) <= MAX_LINE_CHARS:
        return [line]
    parts: list[str] = []
    rest = line
    while len(rest) > MAX_LINE_CHARS:
        cut = rest.rfind(" ", 0, MAX_LINE_CHARS)
        if cut <= 0:
            cut = MAX_LINE_CHARS
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        parts.append(rest)
    return parts


def _truncate(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    cut = text.rfind("\n", 0, MAX_TEXT_CHARS)
    return text[: cut if cut > 0 else MAX_TEXT_CHARS].rstrip()


def is_bullet(line: str) -> bool:
    return line.startswith(BULLET_PREFIX)


def strip_bullet(line: str) -> str:
    return line[len(BULLET_PREFIX):] if is_bullet(line) else line


def unwrap_lines(lines: Sequence[str], is_boundary: Callable[[str], bool]) -> list[str]:
    """Join the visual lines of a PDF back into paragraphs and bullets.

    A PDF stores a wrapped sentence as separate lines. A line is appended to
    the one before it only when that is very likely a wrap: the previous line
    is long, and the new one starts in lower case or the previous one ends on
    a comma or a connective. ``is_boundary`` marks lines (headings, dated
    entries) that must never be merged.
    """
    result: list[str] = []
    for line in lines:
        previous = result[-1] if result else ""
        if previous and line and _is_wrap(previous, line) and not is_boundary(previous) and not is_boundary(line):
            joiner = "" if previous.endswith("-") and not previous.endswith(" -") else " "
            result[-1] = previous + joiner + line
        else:
            result.append(line)
    return result


def _is_wrap(previous: str, line: str) -> bool:
    if len(previous) < _MIN_WRAPPED_LENGTH or is_bullet(line) or _CONTACT_START.match(line):
        return False
    if CELL_SEPARATOR.strip() in line or len(previous) + len(line) + 1 > MAX_LINE_CHARS:
        return False
    if line[0].islower():
        return True
    return bool(_CONTINUATION_END.search(previous)) and not _SENTENCE_END.search(previous)
