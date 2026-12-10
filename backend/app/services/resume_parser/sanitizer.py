"""Masking of personal data, the first thing that happens to the extracted text.

Everything after this module - sections, roles, skills, evidence quotes - reads
only the sanitized text, so nothing personal can reach the profile.

What is masked, and with which placeholder:

* ``[NAME]`` - the person's name: the name line of the header, a ``Name:``
  label, and every later repetition of the name or of its parts;
* ``[EMAIL]``, ``[PHONE]``, ``[LINK]`` (URLs, bare domains, @handles);
* ``[ADDRESS]`` - street lines, postal codes, ``Address:`` labels, and the
  city / country line of the header block;
* ``[DATE_OF_BIRTH]``;
* ``[REDACTED]`` - statements of protected characteristics (gender, age,
  marital status, nationality, religion, pronouns ...), and the sections that
  are about other people (references, publications with co-authors).

The text before the first heading and the "contact" and "personal details"
sections are the *personal zone*: there the rules are stricter, because a bare
number is a phone and a bare place is a home address.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.services.resume_parser.dates import find_periods
from app.services.resume_parser.lexicon import (
    PrivacyLexicon,
    alternation,
    get_lexicon,
    get_privacy_lexicon,
    normalize_label,
)
from app.services.resume_parser.roles import title_score
from app.services.resume_parser.sections import HEADER, heading_kind, split_sections
from app.services.resume_parser.skills import is_skill_term
from app.services.resume_parser.text import BULLET_PREFIX, CELL_SEPARATOR

NAME = "[NAME]"
EMAIL = "[EMAIL]"
PHONE = "[PHONE]"
ADDRESS = "[ADDRESS]"
DATE_OF_BIRTH = "[DATE_OF_BIRTH]"
LINK = "[LINK]"
REDACTED = "[REDACTED]"
PLACEHOLDERS = (NAME, EMAIL, PHONE, ADDRESS, DATE_OF_BIRTH, LINK, REDACTED)

_PERSONAL_KINDS = frozenset({HEADER, "contact", "personal"})
# Sections about other people: referees, co-authors.
_THIRD_PARTY_KINDS = frozenset({"references", "publications"})
_MAX_HEADER_LINES = 12
_NAME_LINES = 8
_NAME_THRESHOLD = 2
_MAX_NAME_CHARS = 60
_MAX_LABEL_VALUE_WORDS = 6

_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_OBFUSCATED_EMAIL = re.compile(
    r"[\w.+\-]+\s*(?:\(at\)|\[at\])\s*[\w\-]+(?:\s*(?:\(dot\)|\[dot\]|\.)\s*[\w\-]+)+", re.IGNORECASE
)
_URL = re.compile(r"(?:https?://|www\.)[^\s|<>\"]+", re.IGNORECASE)
_PROFILE_PATH = re.compile(r"(?<![\w/.])(?:in|pub)/[\w\-%.]{3,}")
_HANDLE = re.compile(r"(?<![\w@/.])@[A-Za-z_][\w.\-]{2,}")
_TRAILING_PUNCTUATION = ".,;:)]"

_PHONE_STRONG = (
    re.compile(r"(?<![\w+])\+\d[\d\s().\-–]{6,22}\d"),
    re.compile(r"(?<!\w)\(\d{2,5}\)[\s.\-]?\d[\d\s.\-–]{4,14}\d"),
    re.compile(r"(?<![\w.\-/])(?:1[\s.\-])?\d{3}[\s.\-]\d{3}[\s.\-]\d{4}(?![\w\-/]|\.\d)"),
    re.compile(r"(?<![\w.\-/])0\d{1,4}[\s\-]\d{2,4}(?:[\s\-]\d{2,4}){1,3}(?![\w\-/]|\.\d)"),
)
_PHONE_WEAK = (
    re.compile(r"(?<![\w.\-/])\d{2,4}(?:[\s.\-]\d{2,4}){2,4}(?![\w\-/])"),
    re.compile(r"(?<![\w.\-/])\d{3,6}[\s.\-]\d{4,8}(?![\w\-/])"),
    re.compile(r"(?<![\w.\-/])\d{9,13}(?![\w\-/])"),
)
_MIN_PHONE_DIGITS, _MAX_PHONE_DIGITS = 7, 15
_MIN_STRONG_PHONE_DIGITS = 9

_PO_BOX = re.compile(r"\bP\.?\s?O\.?\s+Box\s+\d+", re.IGNORECASE)
_UNIT = r"(?:,?\s*(?:Apt|Apartment|Suite|Ste|Unit|Flat|Floor|Fl|#)\.?\s*#?\s*\w+)?"
_POSTCODES = (
    re.compile(r"(?<!\w)[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}(?!\w)"),  # UK
    re.compile(r"(?<!\w)[AC-FHKNPRTV-Y]\d{2}\s[0-9AC-FHKNPRTV-Y]{4}(?!\w)"),  # Ireland
    re.compile(r"(?<!\w)[A-Z]\d[A-Z]\s\d[A-Z]\d(?!\w)"),  # Canada
)
# Codes that look like ordinary numbers: trusted only in the personal zone or next to a street.
_ZONE_POSTCODES = (
    re.compile(r"(?<![\w\-])\d{2}-\d{3}(?![\w\-])"),
    re.compile(r"(?<![\w\-.,])\d{5}(?:-\d{4})?(?![\w\-]|[.,]\d)"),
    re.compile(r"(?<![\w\-])\d{3}\s\d{2}(?![\w\-])"),
    re.compile(r"(?<![\w\-])\d{4}\s?[A-Z]{2}(?!\w)"),
)
# A bare number of postcode length: enough for an address only in the personal zone.
_LOOSE_POSTCODE = re.compile(r"(?<![\w\-.,/#$€£])\d{4,6}(?![\w\-/%]|[.,]\d)")
_US_ZIP = re.compile(r"(?<!\w)(?:[A-Z][\w.'\-]+(?:\s+[A-Z][\w.'\-]+){0,2},\s*)?([A-Z]{2})\s+\d{5}(?:-\d{4})?(?![\w\-])")

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[(])")
_AGE = re.compile(
    r"\b(?:aged?\s*:?\s*\d{2}|\d{2}\s*-?\s*(?:years?|yrs?)(?:\s+|-)old|\d{2}\s?y\.?/?o\.?)(?!\w)", re.IGNORECASE
)
_ITEM_BREAK = re.compile(r"\s*[,;•|]\s*|\s+and\s+")
# A capitalised word in any alphabet ("Wiśniewski", "O'Connor", "Adebayo-Williams") or an initial ("K.").
_NAME_TOKEN = re.compile(r"^(?:[^\W\d_]+(?:['’\-][^\W\d_]+)*|[^\W\d_]\.?)$")
_CAPITALISED = r"[A-Z\u00C0-\u00DE\u0100-\u024F][^\W\d_]*(?:['’\-][^\W\d_]+)*"
_CELL_BREAK = re.compile(r"\s+[|•·–—\-]\s+|\s*\|\s*")
_WORD = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
_DIGITS = re.compile(r"\d")
_REPEATED = re.compile(r"(\[[A-Z_]+\])(?:\s*(?:\||,|/|·|•|-|–|—)?\s*\1)+")
_DATE_NUMERIC = r"\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|\d{4}[./\-]\d{1,2}[./\-]\d{1,2}"


@dataclass(frozen=True, slots=True)
class Sanitized:
    """The masked text, and the name parts that were found.

    ``names`` exists only for the parser's last check of the finished profile;
    it is never stored or logged.
    """

    text: str
    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Patterns:
    label: re.Pattern[str]
    label_kinds: dict[str, str]
    domain: re.Pattern[str]
    street: re.Pattern[str]
    street_prefixed: re.Pattern[str]
    date: re.Pattern[str]
    birth: re.Pattern[str]
    protected: re.Pattern[str]
    native_language: re.Pattern[str]
    language: re.Pattern[str]
    honorific: re.Pattern[str]
    document_title: re.Pattern[str]
    credentials: re.Pattern[str]


def _flexible(label: str) -> str:
    """``date of birth`` also written ``Date-of-Birth`` or ``D.O.B.``: words may be joined by punctuation."""
    return r"[\s.\-'’_/]{0,3}".join(re.escape(word) for word in label.split())


@lru_cache(maxsize=1)
def _patterns() -> _Patterns:
    privacy = get_privacy_lexicon()
    label_kinds: dict[str, str] = {}
    for kind in sorted(privacy.labels):
        for label in privacy.labels[kind]:
            label_kinds.setdefault(label, kind)
            label_kinds.setdefault(label.replace(" ", ""), kind)
    labels = sorted(label_kinds, key=lambda label: (-len(label), label))
    months = alternation(tuple(get_lexicon().months))
    date = (
        rf"(?:{_DATE_NUMERIC}|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{months})\.?,?\s+\d{{4}}"
        rf"|(?:{months})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}|(?:{months})\.?,?\s+\d{{4}}|(?:19|20)\d{{2}})"
    )
    capitalised = "|".join(sorted({re.escape(word.capitalize()) for word in privacy.street_suffixes}))
    spelled = "|".join(sorted({re.escape(word) for word in privacy.street_suffixes if len(word) > 3}))
    prefixes = "|".join(
        sorted({rf"{re.escape(word)}\." for word in privacy.street_prefixes})
        + sorted({rf"{re.escape(word.capitalize())}\.?" for word in privacy.street_prefixes})
    )
    titles = alternation(tuple(privacy.document_titles))
    credentials = alternation(tuple(privacy.credential_suffixes))
    return _Patterns(
        label=re.compile(rf"^(?:{'|'.join(_flexible(label) for label in labels)})(?![^\W_])", re.IGNORECASE),
        label_kinds=label_kinds,
        domain=re.compile(
            rf"(?<![\w@.\-/])(?:[A-Za-z0-9\-]+\.)+(?P<tld>{alternation(tuple(privacy.tlds))})(?![\w\-])(?P<path>/[^\s|<>\"]*)?",
            re.IGNORECASE,
        ),
        street=re.compile(
            rf"(?<!\w)\d{{1,5}}[A-Za-z]?(?:[\-/]\d{{1,4}}[A-Za-z]?)?,?\s+(?:[A-Z][\w'’.\-]*\s+){{1,4}}?"
            rf"(?:{capitalised}|{spelled})\b\.?{_UNIT}"
        ),
        street_prefixed=re.compile(
            rf"(?<!\w)(?:{prefixes})\s+[A-Z][\w'’\-]+(?:\s+[A-Z][\w'’\-]+){{0,3}}\s*,?\s*\d{{1,4}}[A-Za-z]?"
            rf"(?:\s*[/\-]\s*\d{{1,4}})?(?:\s*,\s*(?:apt|ap|kv|flat|office|m)\.?\s*\d+)?"
        ),
        date=re.compile(date, re.IGNORECASE),
        birth=re.compile(
            rf"\b(?:born|d\.?o\.?b\.?|date\s+of\s+birth|birth\s?date|birthday)\b[^.\n|]{{0,25}}?{date}", re.IGNORECASE
        ),
        protected=re.compile(rf"(?<![\w/])(?:{alternation(privacy.protected_phrases)})(?![\w/])", re.IGNORECASE),
        native_language=re.compile(rf"(?<!\w)(?:{alternation(privacy.native_language_cues)})(?!\w)", re.IGNORECASE),
        language=re.compile(rf"(?<!\w)(?:{alternation(tuple(privacy.natural_languages))})(?!\w)", re.IGNORECASE),
        honorific=re.compile(
            rf"(?<!\w)(?:{'|'.join(sorted(re.escape(word.capitalize()) for word in privacy.honorifics))})\.?\s+"
            rf"(?:[A-Z]\.\s*)*{_CAPITALISED}(?:\s+{_CAPITALISED}){{0,2}}"
        ),
        document_title=re.compile(
            rf"^(?:{titles})\b[\s:\-–—]*|[\s:\-–—']*s?\s*\b(?:{titles})$",
            re.IGNORECASE,
        ),
        credentials=re.compile(rf"(?:,\s*|\s+)(?:{credentials})\.?$", re.IGNORECASE),
    )


# --- zones -------------------------------------------------------------------------------------


def _line_kinds(lines: Sequence[str]) -> list[str | None]:
    """Section kind of every line; None for the heading lines themselves."""
    kinds: list[str | None] = [None] * len(lines)
    header_lines = 0
    for section in split_sections("\n".join(lines)):
        for line in section.lines:
            kind = section.kind
            if kind == HEADER:
                header_lines += 1
                if header_lines > _MAX_HEADER_LINES:
                    kind = "body"
            kinds[line.number] = kind
    return kinds


# --- names -------------------------------------------------------------------------------------


def _email_keys(lines: Sequence[str]) -> list[tuple[str, ...]]:
    """Letter groups of the local part of each email address: ``j.doe@`` -> ``("j", "doe")``."""
    keys: list[tuple[str, ...]] = []
    for line in lines:
        for match in _EMAIL.finditer(line):
            local = match.group().split("@")[0].lower()
            parts = tuple(part for part in re.split(r"[^a-z]+", local) if part)
            if parts and parts not in keys:
                keys.append(parts)
    return keys


def _matches_email(tokens: Sequence[str], keys: Sequence[tuple[str, ...]]) -> bool:
    words = [token.lower().strip(".") for token in tokens]
    full = [word for word in words if len(word) > 1]
    if not full:
        return False
    first, last = words[0], words[-1]
    spellings = {first + last, last + first, first[:1] + last, first + last[:1], last + first[:1]}
    for parts in keys:
        long_parts = [part for part in parts if len(part) > 2]
        if long_parts and all(part in full for part in long_parts):
            return True
        if "".join(parts) in spellings:
            return True
    return False


def _name_tokens(text: str, privacy: PrivacyLexicon, *, minimum: int = 2) -> list[str] | None:
    """The words of ``text`` when it has the shape of a personal name, else None."""
    patterns = _patterns()
    candidate = text.strip().strip(",;:")
    previous = None
    while previous != candidate:
        previous = candidate
        candidate = patterns.document_title.sub("", candidate).strip().strip(",;:")
        candidate = patterns.credentials.sub("", candidate).strip().strip(",;:")
    if not candidate or len(candidate) > _MAX_NAME_CHARS or _DIGITS.search(candidate) or "[" in candidate:
        return None
    tokens = candidate.replace(",", " ").split()
    if tokens and tokens[0].lower().rstrip(".") in privacy.honorifics:
        tokens = tokens[1:]
    if not minimum <= len(tokens) <= 5:
        return None
    words = 0
    for token in tokens:
        if token.lower() in privacy.name_particles:
            continue
        if not (_NAME_TOKEN.match(token) and token[0].isupper()):
            return None
        if len(token.rstrip(".")) > 1:
            words += 1
    return tokens if words >= 1 and (words >= 2 or len(tokens) >= minimum) else None


def _name_score(tokens: Sequence[str], privacy: PrivacyLexicon) -> int:
    lexicon = get_lexicon()
    lowered = [token.lower().strip(".") for token in tokens]
    text = " ".join(tokens)
    if heading_kind(text) is not None or is_skill_term(text) or title_score(text) >= 2:
        return -9
    score = 1
    if any(word in privacy.first_names for word in lowered):
        score += 2
    if any(word in lexicon.title_heads or word in lexicon.title_modifiers for word in lowered):
        score -= 2
    if any(len(word) > 1 and is_skill_term(word) for word in lowered):
        score -= 2
    if any(word in lexicon.organisation_suffixes for word in lowered):
        score -= 3
    if normalize_label(text) in privacy.places or all(word in privacy.place_words for word in lowered):
        score -= 3
    return score


def _labelled_value(cell: str, following: str | None) -> tuple[str, str, str, bool] | None:
    """Split ``Label: value`` into ``(kind, label, value, value is the next cell)``."""
    patterns = _patterns()
    body = cell.removeprefix(BULLET_PREFIX).strip()
    match = patterns.label.match(body)
    if match is None:
        return None
    label = normalize_label(match.group())
    kind = patterns.label_kinds.get(label) or patterns.label_kinds.get(label.replace(" ", ""))
    if kind is None:
        return None
    rest = re.sub(r"^\.(?=\s|$|[:=])", "", body[match.end():])  # "D.O.B. 12 Mar 1988", "Tel. 555 ..."
    separated = re.match(r"^\s*(?:\([^)]{0,20}\)\s*)?(?:[:=]|[\-–—]\s)\s*", rest)
    if separated:
        value = rest[separated.end():].strip()
        if value:
            return kind, label, value, False
        return (kind, label, following.strip(), True) if following else None
    if not rest.strip():
        return (kind, label, following.strip(), True) if following and following.strip() else None
    if not rest[0].isspace():
        return None
    if not _separatorless_ok(kind, label, rest.strip()):
        return None
    return kind, label, rest.strip(), False


def _separatorless_ok(kind: str, label: str, value: str) -> bool:
    """``Age 39`` and ``Tel +1 555 ...`` are labels without a colon; ``Health and safety`` is not."""
    privacy = get_privacy_lexicon()
    digits = len(_DIGITS.findall(value))
    if kind == "phone":
        return digits >= _MIN_PHONE_DIGITS
    if kind == "email":
        return "@" in value
    if label not in privacy.separatorless_labels:
        return False
    if label == "age":
        return bool(re.match(r"^\d{2}\b", value))
    if kind == "date_of_birth":
        return bool(_patterns().date.match(value))
    return len(value.split()) <= 3 and value[:1].isupper()


def _find_names(lines: Sequence[str], kinds: Sequence[str | None]) -> list[list[str]]:
    """Personal names stated in the document: by label, in the header, or matching an email address."""
    privacy = get_privacy_lexicon()
    keys = _email_keys(lines)
    found: list[list[str]] = []
    best: tuple[int, int, list[str]] | None = None
    header_position = 0
    for index, line in enumerate(lines):
        if not line or kinds[index] in _THIRD_PARTY_KINDS:
            continue
        cells = line.split(CELL_SEPARATOR)
        for position, cell in enumerate(cells):
            labelled = _labelled_value(cell, cells[position + 1] if position + 1 < len(cells) else None)
            if labelled is not None and labelled[0] == "name":
                tokens = _name_tokens(labelled[2], privacy, minimum=1)
                if tokens:
                    found.append(tokens)
        in_header = kinds[index] == HEADER
        if in_header:
            header_position += 1
        personal = kinds[index] in _PERSONAL_KINDS
        pieces = [piece for piece in _CELL_BREAK.split(line.removeprefix(BULLET_PREFIX)) if piece.strip()]
        parts = [part for whole in pieces if "," in whole for part in whole.split(",")]
        for piece in [*pieces, *parts]:
            tokens = _name_tokens(piece, privacy)
            if tokens is None:
                continue
            score = _name_score(tokens, privacy)
            if _matches_email(tokens, keys):
                score += 3
            elif not personal:
                continue
            if in_header and header_position <= _NAME_LINES:
                score += 1 if header_position == 1 else 0
                score += 1 if header_position <= 3 and len(pieces) == 1 else 0
            if score >= _NAME_THRESHOLD and (best is None or score > best[0]):
                best = (score, index, tokens)
        if in_header and header_position == 1 and _patterns().document_title.sub("", line).strip() == "":
            header_position = 0  # "Curriculum Vitae" on top does not count as a line
    if best is not None:
        found.append(best[2])
    return found


def _name_parts(names: Sequence[Sequence[str]]) -> tuple[str, ...]:
    """Single words of the names that are safe to mask wherever they occur."""
    privacy = get_privacy_lexicon()
    parts: list[str] = []
    for tokens in names:
        for token in tokens:
            # "Adebayo-Williams" is masked as written and under each of its halves.
            for word in dict.fromkeys([token.strip("."), *token.strip(".").split("-")]):
                lowered = word.lower()
                if len(word) < 3 or lowered in privacy.name_particles or lowered in privacy.ambiguous_name_tokens:
                    continue
                if is_skill_term(word) or lowered in parts:
                    continue
                parts.append(lowered)
    return tuple(parts)


def _mask_names(text: str, names: Sequence[Sequence[str]]) -> str:
    for tokens in sorted(names, key=lambda item: (-len(item), item)):
        words = [re.escape(token.strip(".")) for token in tokens]
        sequence = r"\.?[\s,]+".join(words) + r"\.?"
        text = re.sub(rf"(?<!\w){sequence}(?:'s)?(?!\w)", NAME, text, flags=re.IGNORECASE)
        full = [token.strip(".") for token in tokens if len(token.strip(".")) > 1]
        if len(full) >= 2:
            first, last = re.escape(full[0]), re.escape(full[-1])
            # "Doe, John", "J. Doe", "jdoe", "john.doe", "john_doe"
            text = re.sub(rf"(?<!\w){last}\s*,?\s+{first}(?!\w)", NAME, text, flags=re.IGNORECASE)
            text = re.sub(rf"(?<!\w){re.escape(full[0][0])}\.?\s?{last}(?!\w)", NAME, text)
            text = re.sub(rf"(?<![^\W_]){first}[._\-]?{last}(?![^\W_])", NAME, text, flags=re.IGNORECASE)
            if len(full[-1]) >= 5:
                initial = re.escape(full[0][0])
                text = re.sub(rf"(?<![^\W_]){initial}[._\-]?{last}(?![^\W_])", NAME, text, flags=re.IGNORECASE)
    for part in _name_parts(names):
        spelled = "|".join(sorted({re.escape(part.capitalize()), re.escape(part.upper()), re.escape(part.title())}))
        text = re.sub(rf"(?<![^\W_])(?:{spelled})(?:'s)?(?![^\W_])", NAME, text)
    return text


# --- pattern masks -----------------------------------------------------------------------------


def _replace(pattern: re.Pattern[str], text: str, replacement: str, accept: Callable[[re.Match[str]], bool]) -> str:
    def substitute(match: re.Match[str]) -> str:
        if not accept(match):
            return match.group()
        matched = match.group()
        trailing = matched[len(matched.rstrip(_TRAILING_PUNCTUATION)):] if replacement == LINK else ""
        return replacement + trailing

    return pattern.sub(substitute, text)


def _is_link(match: re.Match[str], personal: bool) -> bool:
    privacy = get_privacy_lexicon()
    host = match.group().split("/")[0]
    lowered = host.lower()
    if any(lowered == known or lowered.endswith("." + known) for known in privacy.profile_hosts):
        return True
    if is_skill_term(host) or is_skill_term(match.group()):
        return False
    if (match.group("path") or "").strip("/") and host == lowered:
        return True
    if personal:
        return True
    return host == lowered and match.group("tld").lower() in privacy.strong_tlds


def _mask_links(line: str, personal: bool) -> str:
    patterns = _patterns()
    line = _EMAIL.sub(EMAIL, line)
    line = _OBFUSCATED_EMAIL.sub(EMAIL, line)
    line = _replace(_URL, line, LINK, lambda match: True)
    line = _replace(patterns.domain, line, LINK, lambda match: _is_link(match, personal))
    if personal:
        line = _PROFILE_PATH.sub(LINK, line)
    return _replace(_HANDLE, line, LINK, lambda match: personal or not match.group()[1:].istitle())


def _mask_phones(line: str, personal: bool) -> str:
    ranges = [period.span for period in find_periods(line) if not period.is_single]

    def acceptable(match: re.Match[str], minimum: int) -> bool:
        digits = len(_DIGITS.findall(match.group()))
        if not minimum <= digits <= _MAX_PHONE_DIGITS:
            return False
        if re.fullmatch(_DATE_NUMERIC, match.group().strip()):
            return False
        return not any(start < match.end() and match.start() < end for start, end in ranges)

    for pattern in _PHONE_STRONG:
        line = _replace(pattern, line, PHONE, lambda match: acceptable(match, _MIN_STRONG_PHONE_DIGITS))
    if personal:
        for pattern in _PHONE_WEAK:
            line = _replace(pattern, line, PHONE, lambda match: acceptable(match, _MIN_PHONE_DIGITS))
    return line


def _has_street(text: str) -> bool:
    patterns = _patterns()
    return bool(patterns.street.search(text) or patterns.street_prefixed.search(text) or _PO_BOX.search(text))


def _mask_addresses(line: str) -> str:
    patterns = _patterns()
    privacy = get_privacy_lexicon()
    near_street = _has_street(line)
    for pattern in (patterns.street, patterns.street_prefixed, _PO_BOX, *_POSTCODES):
        line = pattern.sub(ADDRESS, line)
    line = _replace(_US_ZIP, line, ADDRESS, lambda match: match.group(1) in privacy.region_codes)
    if near_street:
        for pattern in _ZONE_POSTCODES:
            line = pattern.sub(ADDRESS, line)
    return line


def _is_place(cell: str) -> bool:
    """True for a cell that is nothing but a location: ``Kyiv, Ukraine``, ``Austin, TX 78701``."""
    privacy = get_privacy_lexicon()
    parts = [part.strip() for part in cell.strip().strip(".").split(",") if part.strip()]
    if not parts or len(parts) > 4:
        return False
    known = 0
    for part in parts:
        normalized = normalize_label(part)
        bare = re.sub(r"\s*\d[\d\s\-]*[A-Z]{0,2}$", "", part).strip()
        if normalized in privacy.places or normalize_label(bare) in privacy.places:
            known += 1
        elif bare in privacy.region_codes or re.fullmatch(r"[\dA-Z][\dA-Z\s\-]{3,8}", part) and _DIGITS.search(part):
            continue
        elif not re.fullmatch(r"[A-Z][\w'’.\-]+(?:\s+[A-Z][\w'’.\-]+){0,2}", part):
            return False
    return known >= 1


def _mask_sentences(line: str, pattern: re.Pattern[str], replacement: str) -> str:
    """Replace every sentence of ``line`` that matches ``pattern`` as a whole."""
    if not pattern.search(line):
        return line
    prefix = BULLET_PREFIX if line.startswith(BULLET_PREFIX) else ""
    sentences = _SENTENCE_BREAK.split(line.removeprefix(BULLET_PREFIX))
    return prefix + " ".join(replacement if pattern.search(sentence) else sentence for sentence in sentences)


def _mask_native_language(cell: str) -> str:
    patterns = _patterns()
    if not (patterns.native_language.search(cell) and patterns.language.search(cell)):
        return cell
    pieces = re.split(f"({_ITEM_BREAK.pattern})", cell)
    for index in range(0, len(pieces), 2):
        if patterns.native_language.search(pieces[index]) and patterns.language.search(pieces[index]):
            pieces[index] = REDACTED
    return "".join(pieces)


def _mask_labelled_cells(cells: list[str]) -> list[str]:
    """Apply the ``Label: value`` rules to the cells of one line."""
    result = list(cells)
    position = 0
    while position < len(result):
        following = result[position + 1] if position + 1 < len(result) else None
        labelled = _labelled_value(result[position], following)
        if labelled is None:
            position += 1
            continue
        kind, _label, value, in_next = labelled
        placeholder = _label_placeholder(kind, value)
        if placeholder is None:
            position += 1
            continue
        cell = result[position]
        if kind == "protected":
            result[position] = REDACTED
            if in_next:
                result[position + 1] = REDACTED
        elif in_next:
            result[position + 1] = placeholder
        else:
            result[position] = _keep_label(cell, value, placeholder)
        position += 2 if in_next else 1
    return result


def _keep_label(cell: str, value: str, placeholder: str) -> str:
    cut = cell.rfind(value)
    return (cell[:cut] if cut > 0 else "") + placeholder


def _label_placeholder(kind: str, value: str) -> str | None:
    """Placeholder for the value of a label, or None when the value is not what the label promises."""
    words = len(value.split())
    digits = len(_DIGITS.findall(value))
    if kind == "protected":
        return REDACTED
    if kind == "date_of_birth":
        return DATE_OF_BIRTH
    if kind == "name":
        return NAME if _name_tokens(value, get_privacy_lexicon(), minimum=1) else None
    if kind == "email":
        return EMAIL if "@" in value or words <= _MAX_LABEL_VALUE_WORDS else None
    if kind == "phone":
        return PHONE if digits >= _MIN_PHONE_DIGITS else None
    if kind == "link":
        return LINK if words <= _MAX_LABEL_VALUE_WORDS - 1 else None
    if kind == "address":
        return ADDRESS if words <= 12 else None
    return None


def _mask_personal_cell(cell: str) -> str:
    """Stricter rules for a cell of the personal zone."""
    patterns = _patterns()
    privacy = get_privacy_lexicon()
    stripped = cell.strip()
    if not stripped or stripped in PLACEHOLDERS:
        return cell
    if _has_street(stripped) or _is_place(stripped):
        return ADDRESS
    items = [normalize_label(item) for item in _ITEM_BREAK.split(stripped) if item.strip()]
    if any(item in privacy.standalone_protected_values for item in items) and len(stripped.split()) <= 8:
        return REDACTED
    if patterns.date.fullmatch(stripped) and not re.fullmatch(r"(?:19|20)\d{2}", stripped):
        return DATE_OF_BIRTH
    if _LOOSE_POSTCODE.search(stripped) and not find_periods(stripped) and title_score(stripped) < 2:
        # "Musterstraße 12, 10115 Berlin", "12 rue de la Paix, 75002 Paris": where a person lives, in any format.
        return ADDRESS
    for pattern in _ZONE_POSTCODES[:1]:
        cell = pattern.sub(ADDRESS, cell)
    return cell


def _sanitize_line(line: str, personal: bool) -> str:
    patterns = _patterns()
    cells = _mask_labelled_cells(line.split(CELL_SEPARATOR))
    masked: list[str] = []
    for cell in cells:
        cell = _mask_links(cell, personal)
        cell = patterns.birth.sub(DATE_OF_BIRTH, cell)
        cell = _mask_phones(cell, personal)
        if personal:
            cell = _mask_personal_cell(cell)
        cell = _mask_addresses(cell)
        cell = _mask_sentences(cell, _AGE, REDACTED)
        cell = _mask_sentences(cell, patterns.protected, REDACTED)
        cell = _mask_native_language(cell)
        cell = patterns.honorific.sub(lambda match: match.group() if is_skill_term(match.group()) else NAME, cell)
        masked.append(cell)
    return CELL_SEPARATOR.join(masked)


def sanitize(text: str) -> Sanitized:
    """Mask personal data in normalised resume text. Idempotent: placeholders are left alone."""
    lines = text.split("\n")
    kinds = _line_kinds(lines)
    names = _find_names(lines, kinds)

    kept: list[str] = []
    dropping = False
    for line, kind in zip(lines, kinds, strict=True):
        if kind in _THIRD_PARTY_KINDS:
            if not dropping:
                kept.append(REDACTED)
            dropping = True
            continue
        dropping = False
        kept.append(_sanitize_line(line, kind in _PERSONAL_KINDS) if line else line)

    masked = _mask_names("\n".join(kept), names)
    masked = _REPEATED.sub(r"\1", masked)
    return Sanitized(text=masked, names=_name_parts(names))


def contains_personal_data(value: str, names: Sequence[str]) -> bool:
    """Last line of defence for a string that is about to enter the profile."""
    if _EMAIL.search(value) or _URL.search(value) or any(pattern.search(value) for pattern in _PHONE_STRONG[:2]):
        return True
    if any(_is_link(match, False) for match in _patterns().domain.finditer(value)):
        return True
    if any(placeholder in value for placeholder in (NAME, EMAIL, PHONE, ADDRESS, DATE_OF_BIRTH, LINK)):
        return True
    words = {word.lower() for word in _WORD.findall(value)}
    return any(name in words for name in names)
