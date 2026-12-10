"""Language tables of the rule-based parser, loaded from ``data/``.

Everything that depends on the language of a resume — section headings, month
names, the words for "present", degree names, job-title vocabulary, contact
labels — lives in JSON files next to this module. Supporting another language
means adding tables, not changing the rules that read them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"

_NON_WORD = re.compile(r"[^\w\s]|_", re.UNICODE)
_SPACES = re.compile(r"\s+")


def load_data(name: str) -> Any:
    """Read one JSON table from the package's data directory."""
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def normalize_label(text: str) -> str:
    """Reduce a heading or label to lower-case words: ``Skills & Tools:`` -> ``skills and tools``."""
    lowered = text.lower().replace("&", " and ")
    return _SPACES.sub(" ", _NON_WORD.sub(" ", lowered)).strip()


def alternation(phrases: list[str] | tuple[str, ...] | frozenset[str]) -> str:
    """Regex alternation of literal phrases, longest first, with flexible inner whitespace."""
    ordered = sorted(set(phrases), key=lambda phrase: (-len(phrase), phrase))
    return "|".join(r"\s+".join(re.escape(part) for part in phrase.split()) for phrase in ordered)


@dataclass(frozen=True, slots=True)
class Lexicon:
    """Vocabulary used to read the structure of a resume."""

    section_kinds: dict[str, str]
    skill_labels: frozenset[str]
    months: dict[str, int]
    present_phrases: tuple[str, ...]
    range_words: tuple[str, ...]
    open_start_words: tuple[str, ...]
    duration_units: dict[str, str]
    title_heads: frozenset[str]
    title_phrases: tuple[str, ...]
    title_modifiers: frozenset[str]
    organisation_suffixes: frozenset[str]
    departments: frozenset[str]
    education_levels: tuple[tuple[str, str], ...]
    education_levels_cased: tuple[tuple[str, str], ...]
    generic_degree_fields: frozenset[str]
    institution_words: frozenset[str]
    fields_of_study: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PrivacyLexicon:
    """Vocabulary used to find personal data."""

    labels: dict[str, tuple[str, ...]]
    protected_values: frozenset[str]
    standalone_protected_values: frozenset[str]
    separatorless_labels: frozenset[str]
    protected_phrases: tuple[str, ...]
    native_language_cues: tuple[str, ...]
    honorifics: frozenset[str]
    name_particles: frozenset[str]
    credential_suffixes: frozenset[str]
    document_titles: frozenset[str]
    street_suffixes: tuple[str, ...]
    street_prefixes: tuple[str, ...]
    region_codes: frozenset[str]
    places: frozenset[str]
    place_words: frozenset[str]
    first_names: frozenset[str]
    ambiguous_name_tokens: frozenset[str]
    natural_languages: frozenset[str]
    tlds: tuple[str, ...]
    strong_tlds: tuple[str, ...]
    profile_hosts: tuple[str, ...]


def _levels(table: dict[str, list[str]], *, lower: bool) -> tuple[tuple[str, str], ...]:
    pairs = {
        (phrase.lower() if lower else phrase, level)
        for level, phrases in table.items()
        for phrase in phrases
    }
    return tuple(sorted(pairs, key=lambda pair: (-len(pair[0]), pair[0], pair[1])))


@lru_cache(maxsize=1)
def get_lexicon() -> Lexicon:
    data = load_data("lexicon.json")
    section_kinds: dict[str, str] = {}
    for kind, headings in data["sections"].items():
        for heading in headings:
            section_kinds.setdefault(normalize_label(heading), kind)
    months = {
        name.lower(): int(number)
        for number, names in data["months"].items()
        for name in names
    }
    duration_units = {
        word.lower(): unit
        for unit, words in data["duration_units"].items()
        for word in words
    }
    return Lexicon(
        section_kinds=section_kinds,
        skill_labels=frozenset(normalize_label(label) for label in data["skill_labels"]),
        months=months,
        present_phrases=tuple(phrase.lower() for phrase in data["present_phrases"]),
        range_words=tuple(word.lower() for word in data["range_words"]),
        open_start_words=tuple(word.lower() for word in data["open_start_words"]),
        duration_units=duration_units,
        title_heads=frozenset(word.lower() for word in data["title_heads"]),
        title_phrases=tuple(sorted({phrase.lower() for phrase in data["title_phrases"]})),
        title_modifiers=frozenset(word.lower() for word in data["title_modifiers"]),
        organisation_suffixes=frozenset(word.lower().rstrip(".") for word in data["organisation_suffixes"]),
        departments=frozenset(normalize_label(name) for name in data["departments"]),
        education_levels=_levels(data["education_levels"], lower=True),
        education_levels_cased=_levels(data["education_levels_cased"], lower=False),
        generic_degree_fields=frozenset(name.lower() for name in data["generic_degree_fields"]),
        institution_words=frozenset(word.lower() for word in data["institution_words"]),
        fields_of_study=tuple(
            sorted(set(data["fields_of_study"]), key=lambda name: (-len(name), name))
        ),
    )


@lru_cache(maxsize=1)
def get_privacy_lexicon() -> PrivacyLexicon:
    data = load_data("privacy.json")
    places = {
        normalize_label(name)
        for key in ("countries", "regions", "cities")
        for name in data[key]
    }
    place_words = {word for place in places for word in place.split()}
    return PrivacyLexicon(
        labels={
            kind: tuple(sorted({normalize_label(label) for label in labels}, key=lambda label: (-len(label), label)))
            for kind, labels in data["labels"].items()
        },
        protected_values=frozenset(value.lower() for value in data["protected_values"]),
        standalone_protected_values=frozenset(value.lower() for value in data["standalone_protected_values"]),
        separatorless_labels=frozenset(normalize_label(label) for label in data["separatorless_labels"]),
        protected_phrases=tuple(sorted({phrase.lower() for phrase in data["protected_phrases"]})),
        native_language_cues=tuple(cue.lower() for cue in data["native_language_cues"]),
        honorifics=frozenset(word.lower() for word in data["honorifics"]),
        name_particles=frozenset(word.lower() for word in data["name_particles"]),
        credential_suffixes=frozenset(word.lower().rstrip(".") for word in data["credential_suffixes"]),
        document_titles=frozenset(normalize_label(title) for title in data["document_titles"]),
        street_suffixes=tuple(sorted({word.lower() for word in data["street_suffixes"]})),
        street_prefixes=tuple(sorted({word.lower() for word in data["street_prefixes"]})),
        region_codes=frozenset(data["us_state_codes"]),
        places=frozenset(places),
        place_words=frozenset(place_words),
        first_names=frozenset(name.lower() for name in data["first_names"]),
        ambiguous_name_tokens=frozenset(token.lower() for token in data["ambiguous_name_tokens"]),
        natural_languages=frozenset(name.lower() for name in data["natural_languages"]),
        tlds=tuple(sorted({tld.lower() for tld in data["tlds"]})),
        strong_tlds=tuple(sorted({tld.lower() for tld in data["strong_tlds"]})),
        profile_hosts=tuple(sorted({host.lower() for host in data["profile_hosts"]})),
    )
