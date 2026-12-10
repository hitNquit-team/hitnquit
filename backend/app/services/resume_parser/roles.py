"""Role history: which jobs a resume lists, for how long, and which is current.

A role entry is anchored on a line that carries a period ("Jan 2020 - Mar
2022"). Its title is looked for on that line, then on the short lines directly
above and below it. Among the candidates the one that reads like a job title
wins: job-title vocabulary counts for it; company suffixes, place names and
digits count against it. The employer and the location are left behind - the
profile has no field for them.
"""
from __future__ import annotations

import datetime
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.services.resume_parser.dates import Measured, Period, find_periods, measure, stated_duration_months
from app.services.resume_parser.lexicon import alternation, get_lexicon, get_privacy_lexicon, normalize_label
from app.services.resume_parser.sections import EXPERIENCE, HEADER, Section
from app.services.resume_parser.text import CELL_SEPARATOR, is_bullet, strip_bullet

MAX_TITLE_CHARS = 100
_MAX_HEADER_REMAINDER = 110
_MAX_TITLE_LINE = 90
_MAX_TITLE_WORDS = 8
_MAX_STATED_DURATION_CHARS = 30
_BACKED = 2  # score from which a candidate counts as a job title on vocabulary alone
_HEADED = 3  # score of a title that ends on a job-title noun ("... Engineer", "Head of ...")
_NEIGHBOUR_REACH = 2

_OWN, _ABOVE, _BELOW = "own", "above", "below"
_SOURCES = (_OWN, _ABOVE, _BELOW)
_WORD = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*|\d+")
_SEGMENT_BREAK = re.compile(
    r"\s*(?:\||•|·|;|:|\(|\)|\[|\]|,(?=\s)|\s[-–—]+\s|\s@\s|\sat\s)\s*", re.IGNORECASE
)
_LEVEL_SUFFIX = re.compile(r"(?:\s+(?:i{1,3}|iv|v|\d{1,2}))+$", re.IGNORECASE)
_EDGE_JUNK = re.compile(r"^[\s\-–—,;:|/@•·.)\]]+|[\s\-–—,;:|/@•·(\[]+$")
_TRAILING_CONNECTOR = re.compile(r"\s+(?:at|for|with|in|of|and|@)$", re.IGNORECASE)
_OPENING_EDGE = " ([|:,-–—"
_CLOSING_EDGE = " )]|:,.;-–—·"
_LEGAL_FORMS = frozenset({"inc", "llc", "ltd", "limited", "corp", "corporation", "gmbh", "plc", "llp", "pty", "pvt"})
_HEAD_LINKS = frozenset({"of", "for", "in", "to", "on", "and"})
# Without an experience section only an unmistakable "Title, dates" line is taken, and only from here.
_STRICT_KINDS = frozenset({HEADER, "summary", "objective", "personal"})
# In a table row, a cell with more words than this is a description, not part of the entry's heading.
_MAX_HEADING_CELL_WORDS = 12
_MAX_HEADING_SENTENCE_WORDS = 5
_MAX_EMPLOYER_LINE_WORDS = 7
_POSITION_LABEL = re.compile(
    r"^(?:(?:target|desired|preferred|current)\s+)?(?:position|role|job\s+title|title)\s*:\s*(\S.*)$", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class RoleEntry:
    """One role as found in the text, before it is shaped for the profile."""

    title: str
    measured: Measured | None
    stated_months: int | None
    is_current: bool
    order: int
    # Lines the entry's heading was read from: the dated line and the title line.
    lines: tuple[int, ...] = ()

    @property
    def duration_months(self) -> int | None:
        if self.measured is not None:
            return self.measured.months
        return self.stated_months


@dataclass(frozen=True, slots=True)
class _Segment:
    text: str
    start: int
    end: int
    score: int


@dataclass(frozen=True, slots=True)
class _Anchor:
    index: int
    period: Period
    remainder: str
    # False when the period sits in the middle of the line: such a line heads
    # an entry only if job-title vocabulary says so.
    header_like: bool


@dataclass(frozen=True, slots=True)
class _Choice:
    title: str
    source: str
    line: int
    score: int

    @property
    def backed(self) -> bool:
        return self.score >= _BACKED


@lru_cache(maxsize=1)
def _open_start() -> re.Pattern[str]:
    words = alternation(get_lexicon().open_start_words)
    return re.compile(rf"(?<![A-Za-z])(?:{words})\s*:?\s*$", re.IGNORECASE)


@lru_cache(maxsize=1)
def _department_words() -> frozenset[str]:
    return frozenset(word for department in get_lexicon().departments for word in department.split())


def _words(text: str) -> list[str]:
    return [word.removesuffix("'s") for word in _WORD.findall(text.lower())]


def _has_title_head(parts: Sequence[str]) -> bool:
    """English job titles end on their head noun: "Field Engineer", "Head of Sales", "VP Marketing".

    A head noun followed by anything else ("Baker Hughes", "Cook Medical") is
    more likely a company name.
    """
    heads = get_lexicon().title_heads
    departments = _department_words()
    for position in range(len(parts) - 1, -1, -1):
        if parts[position] not in heads:
            continue
        tail = parts[position + 1:]
        if not tail or tail[0] in _HEAD_LINKS or all(word in departments for word in tail):
            return True
    return False


def title_score(text: str) -> int:
    """How much ``text`` reads like a job title; ``_BACKED`` and above means it does."""
    lexicon = get_lexicon()
    if "[" in text or "]" in text:
        return -9
    words = _words(_LEVEL_SUFFIX.sub("", text.strip()))
    parts = [part for word in words for part in word.split("-") if part]
    if not any(part.isalpha() for part in parts):
        return -9
    normalized = " ".join(parts)
    score = 0
    if _has_title_head(parts):
        score += 3
    elif any(re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", normalized) for phrase in lexicon.title_phrases):
        score += 2
    elif parts[-1] in lexicon.organisation_suffixes:
        score -= 3
    if any(part in lexicon.title_modifiers for part in parts):
        score += 1
    if any(part in _LEGAL_FORMS for part in parts):
        score -= 3
    places = get_privacy_lexicon()
    if normalize_label(text) in places.places or all(part in places.place_words for part in parts):
        score -= 3
    if any(part.isdigit() for part in parts):
        score -= 1
    if len(words) > _MAX_TITLE_WORDS:
        score -= 2
    if text[:1].islower():
        score -= 1
    return score


def _segments(text: str) -> list[_Segment]:
    """Split a line into the pieces separated by pipes, dashes, commas, brackets and "at"."""
    segments: list[_Segment] = []
    position = 0
    for match in [*_SEGMENT_BREAK.finditer(text), None]:
        end = match.start() if match is not None else len(text)
        piece = text[position:end]
        stripped = piece.strip()
        if stripped and not _is_stated_duration(stripped):
            start = position + (len(piece) - len(piece.lstrip()))
            segments.append(_Segment(stripped, start, start + len(stripped), title_score(stripped)))
        if match is not None:
            position = match.end()
    return segments


def _is_stated_duration(text: str) -> bool:
    return len(text) <= _MAX_STATED_DURATION_CHARS and stated_duration_months(text) is not None


def _clean_title(text: str) -> str | None:
    title = _EDGE_JUNK.sub("", text)
    title = _TRAILING_CONNECTOR.sub("", title)
    if title.count("(") != title.count(")"):
        title = title.replace("(", " ").replace(")", " ")
    title = re.sub(r"\s+", " ", title).strip()
    if not title or len(title) > MAX_TITLE_CHARS or "[" in title or not any(char.isalpha() for char in title):
        return None
    if find_periods(title):
        return None
    return title


def _with_department(text: str, segments: Sequence[_Segment], position: int) -> str:
    """Keep the department of "Director, Marketing" or "Sales Manager - EMEA" with the title."""
    segment = segments[position]
    if position + 1 >= len(segments):
        return segment.text
    following = segments[position + 1]
    if text[segment.end:following.start].strip() not in {",", "-", "–", "—"}:
        return segment.text
    if normalize_label(following.text) in get_lexicon().departments:
        return text[segment.start:following.end]
    return segment.text


def _is_plausible_unknown_title(segment: _Segment) -> bool:
    """Shape test for a title the vocabulary does not know ("Growth Hacker")."""
    words = [word for word in segment.text.split() if any(char.isalpha() for char in word)]
    if segment.score < 0 or not words or len(words) > _MAX_TITLE_WORDS - 2 or segment.text.endswith("."):
        return False
    modifiers = get_lexicon().title_modifiers
    if all(part in modifiers for word in _words(segment.text) for part in word.split("-")):
        return False
    capitalised = sum(1 for word in words if word[:1].isupper())
    return capitalised * 2 >= len(words) and segment.text[:1].isupper()


def _best_title(text: str, *, require_backed: bool) -> tuple[str, int] | None:
    """Pick the job title out of ``text``; returns ``(title, score)``.

    A score of ``_BACKED`` or more means the vocabulary recognises the title;
    below that it was accepted on its shape alone.
    """
    segments = _segments(text)
    if not segments:
        return None
    best = max(range(len(segments)), key=lambda position: (segments[position].score, -position))
    if segments[best].score >= _BACKED:
        title = _clean_title(_with_department(text, segments, best))
        return (title, segments[best].score) if title else None
    if require_backed:
        return None
    for segment in segments:
        if _is_plausible_unknown_title(segment):
            title = _clean_title(segment.text)
            if title:
                return title, min(segment.score, _BACKED - 1)
    return None


def _around(text: str, period: Period) -> tuple[str, str]:
    before, after = text[:period.span[0]], text[period.span[1]:]
    opener = _open_start().search(before)
    if opener:
        before = before[:opener.start()]
    return strip_bullet(before.strip()).rstrip(_OPENING_EDGE), after.lstrip(_CLOSING_EDGE).rstrip()


def _remainder(text: str, period: Period) -> str:
    """The line without its period: what is left to hold a title and an employer."""
    before, after = _around(text, period)
    cells = [cell.strip() for part in (before, after) for cell in part.split(CELL_SEPARATOR)]
    cells = [cell for cell in cells if cell]
    if len(cells) > 1:
        cells = [cell for cell in cells if not is_description_cell(cell)]
    return CELL_SEPARATOR.join(cells)


def is_description_cell(cell: str) -> bool:
    """A table cell that tells what was done in the job: a bullet, a sentence or a long run of words."""
    count = len(cell.split())
    if is_bullet(cell) or count > _MAX_HEADING_CELL_WORDS:
        return True
    return cell.endswith((".", ";")) and count > _MAX_HEADING_SENTENCE_WORDS


def _at_edge(text: str, period: Period) -> bool:
    before, after = _around(text, period)
    return not before or not after or _is_stated_duration(after.strip(_CLOSING_EDGE + "("))


def _anchor(index: int, text: str, *, strict: bool) -> _Anchor | None:
    """Describe ``text`` as the header of a role entry, or return None when it is not one."""
    periods = find_periods(text)
    if not periods:
        return None
    period = next((candidate for candidate in periods if not candidate.is_single), None)
    if period is None:
        # A lone date opens an entry only as "Title, 2020": at the edge of the line, next to a clear title.
        single = periods[-1]
        remainder = _remainder(text, single)
        if is_bullet(text) or not _at_edge(text, single) or _best_title(remainder, require_backed=True) is None:
            return None
        return _Anchor(index, single, remainder, header_like=False)
    remainder = _remainder(text, period)
    if len(remainder) > _MAX_HEADER_REMAINDER:
        return None
    header_like = (
        not strict
        and not is_bullet(text)
        and _at_edge(text, period)
        and not strip_bullet(text)[:1].islower()
    )
    if not header_like and _best_title(remainder, require_backed=True) is None:
        return None
    return _Anchor(index, period, remainder, header_like)


def _is_title_line(text: str, used: set[int], index: int) -> bool:
    if index in used or not text or is_bullet(text) or len(text) > _MAX_TITLE_LINE or text.endswith(":"):
        return False
    return not (text.endswith(".") and len(_words(text)) > _MAX_TITLE_WORDS)


def _neighbours(lines: Sequence[str], anchors: dict[int, _Anchor], index: int, step: int, used: set[int]) -> list[int]:
    found: list[int] = []
    position = index + step
    while 0 <= position < len(lines) and len(found) < _NEIGHBOUR_REACH:
        if position in anchors or not _is_title_line(lines[position], used, position):
            break
        found.append(position)
        position += step
    return found


def _choose(
    lines: Sequence[str],
    anchors: dict[int, _Anchor],
    anchor: _Anchor,
    used: set[int],
    *,
    preferred: str | None,
) -> _Choice | None:
    """Find the title of the entry ``anchor`` heads.

    Candidates the vocabulary backs come first: the dated line itself, then
    the lines above, then the lines below - unless the place where this resume
    usually keeps its titles offers one that is backed at least as strongly, or
    the winner is only a phrase and a full title stands next to it ("Freelance
    Translator" above "Self-employed | 2019 - 2023"). Without a backed
    candidate a plausible one is taken, again from the usual place.
    """
    sources: list[tuple[str, int, str]] = [(_OWN, anchor.index, anchor.remainder)]
    sources += [(_ABOVE, position, lines[position]) for position in _neighbours(lines, anchors, anchor.index, -1, used)]
    sources += [(_BELOW, position, lines[position]) for position in _neighbours(lines, anchors, anchor.index, 1, used)]

    backed: list[_Choice] = []
    fallbacks: list[_Choice] = []
    for source, position, text in sources:
        found = _best_title(text, require_backed=not anchor.header_like) if text else None
        if found is None:
            continue
        choice = _Choice(found[0], source, position, found[1])
        (backed if choice.backed else fallbacks).append(choice)
    if backed:
        first = backed[0]
        usual = next((choice for choice in backed if choice.source == preferred), first)
        best = usual if usual.score >= first.score else first
        if best.score < _HEADED:
            # Backed by a phrase only ("Self-employed"): a title with a head noun next to it is the real one.
            best = max(backed, key=lambda choice: choice.score)  # the first of equals
        return best
    for choice in fallbacks:
        if choice.source == preferred:
            return choice
    return fallbacks[0] if fallbacks else None


def _choose_all(
    lines: Sequence[str],
    anchors: dict[int, _Anchor],
    ordered: Sequence[_Anchor],
    preferred: str | None,
) -> list[_Choice | None]:
    used: set[int] = set()
    chosen: list[_Choice | None] = []
    for anchor in ordered:
        choice = _choose(lines, anchors, anchor, used, preferred=preferred)
        if choice is not None and choice.source != _OWN:
            used.add(choice.line)
        chosen.append(choice)
    return chosen


def _dominant_source(choices: Sequence[_Choice | None]) -> str | None:
    """Where this resume keeps its titles relative to the dates, judged by the entries that are certain."""
    counts = {source: 0 for source in _SOURCES}
    for choice in choices:
        if choice is not None and choice.backed:
            counts[choice.source] += 1
    best = max(_SOURCES, key=lambda source: (counts[source], -_SOURCES.index(source)))
    return best if counts[best] else None


def _dated_roles(lines: Sequence[str], reference_date: datetime.date, *, strict: bool) -> list[RoleEntry]:
    anchors: dict[int, _Anchor] = {}
    for index, text in enumerate(lines):
        anchor = _anchor(index, text, strict=strict)
        if anchor is not None:
            anchors[index] = anchor
    ordered = [anchors[index] for index in sorted(anchors)]
    preferred = _dominant_source(_choose_all(lines, anchors, ordered, None))
    chosen = _choose_all(lines, anchors, ordered, preferred)
    measured = [measure(anchor.period, reference_date) for anchor in ordered]

    roles: list[RoleEntry] = []
    for position, (anchor, choice) in enumerate(zip(ordered, chosen, strict=True)):
        if choice is None or (not choice.backed and _is_group_header(measured, chosen, position)):
            continue
        placed = measured[position]
        roles.append(
            RoleEntry(
                title=choice.title,
                measured=placed,
                stated_months=None,
                is_current=placed.is_current if placed is not None else anchor.period.is_current,
                order=anchor.index,
                lines=tuple(sorted({anchor.index, choice.line})),
            )
        )
    return roles


def _is_group_header(measured: Sequence[Measured | None], chosen: Sequence[_Choice | None], position: int) -> bool:
    """A company line with the total period, followed by the roles held there, is not a role itself."""
    outer = measured[position]
    if outer is None or position + 1 >= len(measured):
        return False
    inner = measured[position + 1]
    if inner is None or chosen[position + 1] is None:
        return False
    return outer.first_month <= inner.first_month and inner.last_month <= outer.last_month


def _undated_roles(lines: Sequence[str]) -> list[RoleEntry]:
    """Roles of an experience section that gives no dates at all: only clear job titles count."""
    roles: list[RoleEntry] = []
    for index, text in enumerate(lines):
        if not _is_title_line(text, set(), index):
            continue
        found = _best_title(text, require_backed=True)
        if found is None:
            continue
        roles.append(
            RoleEntry(
                title=found[0],
                measured=None,
                stated_months=stated_duration_months(text),
                is_current=False,
                order=index,
                lines=(index,),
            )
        )
    return roles


def extract_roles(sections: Sequence[Section], reference_date: datetime.date) -> list[RoleEntry]:
    """Roles of a resume in document order.

    Experience sections are read in full. When a resume has none, dated lines
    with an unmistakable job title are accepted from the text before the first
    heading and from the summary.
    """
    has_experience = any(section.kind == EXPERIENCE for section in sections)
    roles: list[RoleEntry] = []
    for section in sections:
        lines = [line.text for line in section.lines]
        if section.kind == EXPERIENCE:
            found = _dated_roles(lines, reference_date, strict=False) or _undated_roles(lines)
        elif not has_experience and section.kind in _STRICT_KINDS:
            found = _dated_roles(lines, reference_date, strict=True)
        else:
            continue
        roles.extend(
            RoleEntry(
                role.title,
                role.measured,
                role.stated_months,
                role.is_current,
                section.lines[role.order].number,
                tuple(section.lines[index].number for index in role.lines),
            )
            for role in found
        )
    return sorted(roles, key=lambda role: role.order)


def most_recent_first(roles: Sequence[RoleEntry]) -> list[RoleEntry]:
    """Order roles for the profile: latest end first, then latest start, then document order.

    A role without dates cannot be placed on the calendar. When there are
    such roles the document order is kept if the dated ones already run from
    recent to old, and reversed if they run from old to recent.
    """
    dated = [role for role in roles if role.measured is not None]
    if len(dated) == len(roles):
        return sorted(roles, key=_recency)
    pairs = list(zip(dated, dated[1:], strict=False))
    if all(_recency(earlier) <= _recency(later) for earlier, later in pairs):
        return list(roles)
    if all(_recency(earlier) >= _recency(later) for earlier, later in pairs):
        return list(reversed(roles))
    return sorted(dated, key=_recency) + [role for role in roles if role.measured is None]


def _recency(role: RoleEntry) -> tuple[int, int, int]:
    placed = role.measured
    if placed is None:
        return (0, 0, role.order)
    return (-placed.last_month, -placed.first_month, role.order)


def role_header_lines(sections: Sequence[Section], roles: Sequence[RoleEntry]) -> tuple[frozenset[int], frozenset[int]]:
    """Line numbers that hold role headings: ``(title and date lines, employer-like lines next to them)``.

    A heading names a job and an employer. Neither is a skill of the person,
    even when the words are in the skill dictionary ("Payroll Clerk",
    "Northwind Cold Storage"), so skill extraction treats these lines differently.
    """
    title_lines = frozenset(number for role in roles for number in role.lines)
    nearby: set[int] = set()
    for section in sections:
        numbers = [line.number for line in section.lines]
        for position, line in enumerate(section.lines):
            if line.number not in title_lines:
                continue
            for step in (-1, 1):
                neighbour = position + step
                while 0 <= neighbour < len(numbers) and abs(neighbour - position) <= _NEIGHBOUR_REACH:
                    text = section.lines[neighbour].text
                    if numbers[neighbour] in title_lines or not _is_employer_like(text):
                        break
                    nearby.add(numbers[neighbour])
                    neighbour += step
    return title_lines, frozenset(nearby)


def _is_employer_like(text: str) -> bool:
    """Short, mostly capitalised, no sentence: "Northwind Traders Ltd, Belfast"."""
    if not text or is_bullet(text) or text.endswith((".", ":")):
        return False
    words = [word for word in text.split() if any(char.isalpha() for char in word)]
    if not words or len(words) > _MAX_EMPLOYER_LINE_WORDS:
        return False
    return sum(1 for word in words if word[:1].isupper()) * 5 >= len(words) * 3


def stated_title(sections: Sequence[Section]) -> str | None:
    """The position a resume names outside its role history: a labelled target or the title under the name."""
    for section in sections:
        for line in section.lines:
            labelled = _POSITION_LABEL.match(strip_bullet(line.text))
            if labelled:
                found = _best_title(labelled.group(1), require_backed=False)
                if found:
                    return found[0]
    for section in sections:
        if section.kind not in (HEADER, "objective"):
            continue
        for line in section.lines:
            if _is_title_line(line.text, set(), -1):
                found = _best_title(line.text, require_backed=True)
                if found:
                    return found[0]
    return None
