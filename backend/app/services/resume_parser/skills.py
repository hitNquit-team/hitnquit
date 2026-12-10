"""The skill dictionary and the matcher that finds its entries in resume text.

Skills are data: ``data/skills/*.json`` (hard skills, one file per domain) and
``data/soft_skills.json``. Each skill has one canonical name and any number of
aliases. An alias is one of

* free (``aliases``) - counts wherever it appears: ``postgres``, ``k8s``;
* cased (``cased``) - counts only in the exact spelling given: ``REST``, not ``rest``;
* contextual (``contextual``, ``cased_contextual``) - a name that is also an
  ordinary word (``Go``, ``R``, ``Word``, ``Excel``, ``Spring``, ``Swift``). It
  counts in a list of skills, next to another skill in an enumeration, after a
  cue such as "in" or "using" when capitalised, or when the resume has several
  other skills of the same domain;
* in-domain (``in_domain``) - a technique whose name is also an ordinary word
  (``triage``, ``calibration``, ``forecasting``). It counts in a list of skills,
  in an enumeration of skills, or when the resume has several other skills of
  the same or a neighbouring domain;
* listed (``listed``) - the name of a whole field (``sales``, ``research``) that
  is a skill only where skills are being listed.

Matching works on tokens, not substrings, so ``Java`` never matches inside
``JavaScript`` and ``C`` never matches ``C++`` or ``C#``.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.services.resume_parser.lexicon import DATA_DIR, get_lexicon, load_data
from app.services.resume_parser.roles import is_description_cell, title_score
from app.services.resume_parser.sections import HEADER, SKILLS, Section, skill_label_content
from app.services.resume_parser.text import CELL_SEPARATOR, is_bullet

HARD = "hard"
SOFT = "soft"
_FREE, _CONTEXTUAL, _IN_DOMAIN, _LISTED = "free", "contextual", "in_domain", "listed"

# A word, optionally with the punctuation that belongs to names like C++, C#, .NET, Node.js, P&L.
_TOKEN = re.compile(r"\.?[^\W_]+(?:[.&+#'][^\W_]+)*[+#]*")
_INNER_PUNCTUATION = re.compile(r"[.&+#']")
_AMPERSAND = re.compile(r"\s&\s")
_SOFT_GAP = re.compile(r"^[ \-/_]*$")
_LIST_BREAK = re.compile(r"[,;|/()\[\]{}:•·]|\.\s|\.$")
_LIST_JOIN = re.compile(r"^\s*[,/&]?\s*$")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")
_LINE_END_PUNCTUATION = (".", "!", "?", ":", ";", ",")
_MIN_WRAPPED_LENGTH = 35
_CONJUNCTIONS = frozenset({"and", "or"})
# A contextual or in-domain alias is trusted when this many other skills of its domain are present.
_DOMAIN_SUPPORT = 3
# A lower-case hyphenated compound before one of these still names the skill ("machine-learning and ...").
_AFTER_COMPOUND = frozenset({
    "and", "or", "in", "on", "at", "of", "for", "to", "with", "by", "from", "under", "as", "via", "using",
    "is", "was", "are", "were", "across", "within", "into", "through", "during", "while", "where", "which", "that",
})

# Sections whose lines are lists of skills by nature.
_SKILL_CONTEXT_KINDS = frozenset({SKILLS, "certifications"})
# Hobbies, referees, prizes, spoken languages, degree subjects, licences and memberships are not professional skills.
_IGNORED_KINDS = frozenset(
    {"interests", "references", "awards", "languages", "education", "publications", "memberships"}
)
# A job title may put this many words between a skill's name and its head noun: "Customer Support Team Lead".
_TITLE_REACH = 2
# An employer-like line next to a role heading is read only when it clearly lists skills.
_MIN_SKILLS_ON_NEARBY_LINE = 2


@dataclass(frozen=True, slots=True)
class SkillAlias:
    canonical: str
    kind: str
    domain: str
    cased: tuple[str, ...] | None
    context: str
    deny_next: frozenset[str]


@dataclass(frozen=True, slots=True)
class SkillDictionary:
    aliases: dict[tuple[str, ...], SkillAlias]
    known_tokens: frozenset[str]
    first_tokens: frozenset[str]
    max_tokens: int
    domains: dict[str, str]
    kinds: dict[str, str]
    cues_before: frozenset[tuple[str, ...]]
    cues_after: frozenset[str]
    neighbours: dict[str, frozenset[str]]
    tool_nouns: frozenset[str]


@dataclass(frozen=True, slots=True)
class _Token:
    norm: str
    text: str
    line: int
    gap: str  # text between the previous token and this one; starts with "\n" at a hard line start


@dataclass(slots=True)
class _Candidate:
    alias: SkillAlias
    start: int
    end: int
    line: int
    capitalised: bool
    accepted: bool = False
    # May still be accepted when the whole resume supports its domain.
    pending: bool = False


def term_tokens(term: str) -> tuple[str, ...]:
    """Normalised tokens of a skill name: ``CI/CD`` -> ``("ci", "cd")``, ``C++`` -> ``("c++",)``."""
    text = _AMPERSAND.sub(" and ", term.strip())
    return tuple(match.group().lower() for match in _TOKEN.finditer(text))


def _register(aliases: dict[tuple[str, ...], SkillAlias], spelling: str, alias: SkillAlias) -> None:
    key = term_tokens(spelling)
    if not key:
        raise ValueError(f"skill alias {spelling!r} of {alias.canonical!r} has no tokens")
    existing = aliases.get(key)
    if existing is not None and existing.canonical != alias.canonical:
        raise ValueError(f"skill alias {spelling!r} belongs to both {existing.canonical!r} and {alias.canonical!r}")
    if existing is None:
        aliases[key] = alias


def _add_skill(
    aliases: dict[tuple[str, ...], SkillAlias],
    domains: dict[str, str],
    kinds: dict[str, str],
    entry: dict[str, Any],
    *,
    kind: str,
    domain: str,
) -> None:
    name = str(entry["name"]).strip()
    if name in domains:
        raise ValueError(f"skill {name!r} is defined twice")
    deny_next = frozenset(str(word).lower() for word in entry.get("deny_next", ()))
    special: set[tuple[str, ...]] = set()

    def add(key: str, *, cased: bool, context: str) -> None:
        for spelling in entry.get(key, ()):
            text = str(spelling)
            special.add(term_tokens(text))
            exact = tuple(match.group() for match in _TOKEN.finditer(text)) if cased else None
            _register(aliases, text, SkillAlias(name, kind, domain, exact, context, deny_next))

    add("cased", cased=True, context=_FREE)
    add("contextual", cased=False, context=_CONTEXTUAL)
    add("cased_contextual", cased=True, context=_CONTEXTUAL)
    add("in_domain", cased=False, context=_IN_DOMAIN)
    add("listed", cased=False, context=_LISTED)
    free = SkillAlias(name, kind, domain, None, _FREE, deny_next)
    for spelling in [name, *entry.get("aliases", ())]:
        if term_tokens(str(spelling)) not in special:
            _register(aliases, str(spelling), free)
    domains[name] = domain
    kinds[name] = kind


@lru_cache(maxsize=1)
def get_skill_dictionary() -> SkillDictionary:
    """Load and index the dictionary. Raises ``ValueError`` when two skills claim one alias."""
    aliases: dict[tuple[str, ...], SkillAlias] = {}
    domains: dict[str, str] = {}
    kinds: dict[str, str] = {}
    for path in sorted((DATA_DIR / "skills").glob("*.json")):
        table = load_data(f"skills/{path.name}")
        for entry in table["skills"]:
            _add_skill(aliases, domains, kinds, entry, kind=HARD, domain=str(table["domain"]))
    for entry in load_data("soft_skills.json")["skills"]:
        _add_skill(aliases, domains, kinds, entry, kind=SOFT, domain=SOFT)
    context = load_data("skill_context.json")
    return SkillDictionary(
        aliases=aliases,
        known_tokens=frozenset(token for key in aliases for token in key),
        first_tokens=frozenset(key[0] for key in aliases),
        max_tokens=max(len(key) for key in aliases),
        domains=domains,
        kinds=kinds,
        cues_before=frozenset(tuple(str(cue).lower().split()) for cue in context["cues_before"]),
        cues_after=frozenset(str(word).lower() for word in context["cues_after"]),
        neighbours={
            str(domain): frozenset(str(other) for other in others)
            for domain, others in sorted(context["domain_neighbours"].items())
        },
        tool_nouns=frozenset(str(word).lower() for word in context["tool_nouns"]),
    )


def canonical_skill(name: str) -> str | None:
    """The dictionary's canonical name for a skill name or alias, or None when it is not in the dictionary.

    The lookup ignores case, context and the difference between ``-``, ``/``
    and a space, so ``k8s``, ``postgres``, ``MS-Excel`` and ``go`` all resolve.
    Hard and soft skills share one dictionary.
    """
    alias = get_skill_dictionary().aliases.get(term_tokens(name))
    return alias.canonical if alias is not None else None


def is_skill_term(text: str) -> bool:
    """True when ``text`` is, as a whole, a name or alias from the dictionary."""
    return term_tokens(text) in get_skill_dictionary().aliases


def _split_unknown(raw: str, known: frozenset[str]) -> list[str]:
    """Break a token like ``sales.Managed`` apart unless the dictionary knows it as written."""
    if raw.lower() in known:
        return [raw]
    stripped = raw.rstrip("+#")
    if stripped.lower() in known:
        return [stripped]
    return [piece for piece in _INNER_PUNCTUATION.split(stripped) if len(piece) > 1 or piece.isdigit()]


def _tokenize(lines: Sequence[str], known: frozenset[str]) -> list[_Token]:
    tokens: list[_Token] = []
    previous_line = ""
    for line_index, line in enumerate(lines):
        text = _AMPERSAND.sub(" and ", line)
        # A long line without closing punctuation runs on into the next one: a wrapped phrase.
        wrapped = (
            len(previous_line) >= _MIN_WRAPPED_LENGTH
            and not previous_line.endswith(_LINE_END_PUNCTUATION)
            and not is_bullet(line)
        )
        position = 0
        first = True
        for match in _TOKEN.finditer(text):
            gap = text[position:match.start()]
            position = match.end()
            for piece_index, piece in enumerate(_split_unknown(match.group(), known)):
                if piece_index:
                    piece_gap = "."
                elif first:
                    piece_gap = (" " if wrapped else "\n") + gap
                else:
                    piece_gap = gap
                tokens.append(_Token(piece.lower(), piece, line_index, piece_gap))
                first = False
        previous_line = line
    return tokens


def _singular_forms(token: str) -> list[str]:
    if len(token) < 4 or not token.endswith("s") or token.endswith("ss"):
        return []
    forms = [token[:-1]]
    if token.endswith("ies"):
        forms.append(token[:-3] + "y")
    if token.endswith("es"):
        forms.append(token[:-2])
    return forms


def _lookup(tokens: Sequence[_Token], start: int, size: int, dictionary: SkillDictionary) -> SkillAlias | None:
    key = tuple(token.norm for token in tokens[start:start + size])
    alias = dictionary.aliases.get(key)
    if alias is None:
        # "REST APIs", "pivot tables": a plural of a free alias is the same skill.
        for singular in _singular_forms(key[-1]):
            folded = dictionary.aliases.get((*key[:-1], singular))
            if folded is not None and folded.cased is None and folded.context == _FREE:
                return folded
        return None
    if alias.cased is not None and alias.cased != tuple(token.text for token in tokens[start:start + size]):
        return None
    return alias


def _candidates(tokens: Sequence[_Token], dictionary: SkillDictionary) -> list[_Candidate]:
    """Leftmost-longest dictionary matches over the token stream."""
    found: list[_Candidate] = []
    index = 0
    while index < len(tokens):
        first = tokens[index].norm
        if first not in dictionary.first_tokens and not any(
            form in dictionary.first_tokens for form in _singular_forms(first)
        ):
            index += 1  # no name or alias starts with this word
            continue
        size = 1
        limit = min(dictionary.max_tokens, len(tokens) - index)
        while size < limit and _SOFT_GAP.match(tokens[index + size].gap):
            size += 1
        matched = None
        while size >= 1:
            matched = _lookup(tokens, index, size, dictionary)
            if matched is not None:
                break
            size -= 1
        if matched is None:
            index += 1
            continue
        capitalised = matched.cased is not None or tokens[index].text[:1].isupper()
        found.append(_Candidate(matched, index, index + size, tokens[index].line, capitalised))
        index += size
    return found


def _same_line_next(tokens: Sequence[_Token], end: int) -> _Token | None:
    if end < len(tokens) and not tokens[end].gap.startswith("\n"):
        return tokens[end]
    return None


def _list_break_before(tokens: Sequence[_Token], index: int) -> bool:
    token = tokens[index]
    if token.gap.startswith("\n") or _LIST_BREAK.search(token.gap):
        return True
    return index > 0 and tokens[index - 1].norm in _CONJUNCTIONS


def _list_break_after(tokens: Sequence[_Token], end: int) -> bool:
    following = _same_line_next(tokens, end)
    if following is None or _LIST_BREAK.search(following.gap):
        return True
    return following.norm in _CONJUNCTIONS


def _has_cue(candidate: _Candidate, tokens: Sequence[_Token], dictionary: SkillDictionary) -> bool:
    first = tokens[candidate.start]
    if candidate.start > 0 and _SOFT_GAP.match(first.gap):
        previous = tokens[candidate.start - 1]
        if (previous.norm,) in dictionary.cues_before:
            return True
        if candidate.start > 1 and _SOFT_GAP.match(previous.gap):
            if (tokens[candidate.start - 2].norm, previous.norm) in dictionary.cues_before:
                return True
    following = _same_line_next(tokens, candidate.end)
    return following is not None and bool(_SOFT_GAP.match(following.gap)) and following.norm in dictionary.cues_after


def _joined_in_list(left: _Candidate, right: _Candidate, tokens: Sequence[_Token]) -> bool:
    """True for "X, Y", "X/Y", "X and Y", "X, and Y" on one line."""
    if left.line != right.line:
        return False
    between = right.start - left.end
    if between == 0:
        return bool(_LIST_JOIN.match(tokens[right.start].gap))
    if between == 1 and tokens[left.end].norm in _CONJUNCTIONS:
        return bool(_LIST_JOIN.match(tokens[left.end].gap)) and bool(_SOFT_GAP.match(tokens[right.start].gap))
    return False


def _heads_a_title(
    candidate: _Candidate,
    tokens: Sequence[_Token],
    starts: set[int],
    title_heads: frozenset[str],
    tool_nouns: frozenset[str],
) -> bool:
    """True for "Digital Marketing Specialist", "Python developers", "Customer Support Team Lead".

    A skill's name directly in front of a job-title noun is part of a job
    title, often somebody else's; it does not say the person has the skill.
    One capitalised word may stand in between. Nouns that are also parts of
    software ("Linux server", "Kafka consumers") do not make a title.
    """
    for position in range(candidate.end, min(candidate.end + _TITLE_REACH, len(tokens))):
        token = tokens[position]
        if position in starts or token.gap.startswith("\n") or not _SOFT_GAP.match(token.gap):
            return False
        if position > candidate.end and not (token.text[:1].isupper() and tokens[position - 1].text[:1].isupper()):
            return False
        if token.norm in tool_nouns:
            return False
        if token.norm in title_heads or token.norm.removesuffix("s") in title_heads:
            return True
    return False


def _is_attributive(candidate: _Candidate, tokens: Sequence[_Token], following: _Token | None) -> bool:
    """True for "the order-picking zone", "a time-tracking tool".

    A lower-case compound written with hyphens and followed directly by a noun
    describes that noun; it does not say the person has the skill.
    """
    span = tokens[candidate.start:candidate.end]
    if len(span) < 2 or following is None or following.gap != " ":
        return False
    if any(token.gap != "-" for token in span[1:]) or not all(_is_plain_word(token.text) for token in span):
        return False
    return _is_plain_word(following.text) and following.norm not in _AFTER_COMPOUND


def _is_plain_word(text: str) -> bool:
    return text.isalpha() and text.islower()


def _judge(
    candidates: Sequence[_Candidate],
    tokens: Sequence[_Token],
    dictionary: SkillDictionary,
    *,
    skill_list_lines: frozenset[int],
    allow_cues: bool,
) -> None:
    """Decide which candidates count; sets ``accepted`` and ``pending`` in place."""
    per_line: dict[int, set[str]] = {}
    for candidate in candidates:
        per_line.setdefault(candidate.line, set()).add(candidate.alias.canonical)

    starts = {candidate.start for candidate in candidates}
    title_heads = get_lexicon().title_heads
    for candidate in candidates:
        alias = candidate.alias
        following = _same_line_next(tokens, candidate.end)
        listed_here = candidate.line in skill_list_lines
        in_title = _heads_a_title(candidate, tokens, starts, title_heads, dictionary.tool_nouns)
        if alias.context == _FREE:
            described = in_title or (candidate.end not in starts and _is_attributive(candidate, tokens, following))
            candidate.accepted = listed_here or not described
            continue
        if following is not None and (following.norm in alias.deny_next or _YEAR.match(following.norm)):
            continue
        others = len(per_line[candidate.line] - {alias.canonical})
        if listed_here:
            candidate.accepted = True
        elif alias.context == _LISTED:
            continue  # "experience in retail and logistics" names fields, not skills
        elif others >= 2 and _list_break_before(tokens, candidate.start) and _list_break_after(tokens, candidate.end):
            candidate.accepted = True
        elif alias.context == _CONTEXTUAL and candidate.capitalised and allow_cues:
            candidate.accepted = _has_cue(candidate, tokens, dictionary)
            candidate.pending = not candidate.accepted
        elif alias.context == _IN_DOMAIN:
            candidate.pending = not in_title

    # "in Word, Excel and PowerPoint": acceptance spreads along an enumeration.
    changed = True
    while changed:
        changed = False
        for left, right in zip(candidates, candidates[1:], strict=False):
            if left.accepted == right.accepted or not _joined_in_list(left, right, tokens):
                continue
            waiting = right if left.accepted else left
            if waiting.pending:
                waiting.accepted, waiting.pending, changed = True, False, True


def find_skills(
    lines: Sequence[str],
    *,
    skill_list_lines: frozenset[int] = frozenset(),
    allow_cues: bool = True,
) -> list[_Candidate]:
    """Dictionary matches in ``lines`` with their verdicts; ``skill_list_lines`` index lines that list skills."""
    dictionary = get_skill_dictionary()
    tokens = _tokenize(lines, dictionary.known_tokens)
    candidates = _candidates(tokens, dictionary)
    _judge(candidates, tokens, dictionary, skill_list_lines=skill_list_lines, allow_cues=allow_cues)
    return candidates


def _prose_cells(text: str) -> str:
    """What is left of a role heading once the cells for title, employer, place and dates are gone."""
    cells = [cell for cell in text.split(CELL_SEPARATOR) if is_description_cell(cell.strip())]
    return CELL_SEPARATOR.join(cells)


def _without_titles(text: str) -> str:
    """A header line without the cells that are a job title ("Senior Data Analyst")."""
    cells = [cell for cell in text.split(CELL_SEPARATOR) if title_score(cell) < 2]
    return CELL_SEPARATOR.join(cells)


def _section_candidates(
    section: Section, title_lines: frozenset[int], nearby_lines: frozenset[int]
) -> list[_Candidate]:
    if section.kind in _IGNORED_KINDS:
        return []
    texts: list[str] = []
    for line in section.lines:
        if line.number in title_lines:
            texts.append(_prose_cells(line.text))
        elif section.kind == HEADER:
            texts.append(_without_titles(line.text))
        else:
            texts.append(line.text)
    whole_section = section.kind in _SKILL_CONTEXT_KINDS
    skill_lines = frozenset(
        index for index, text in enumerate(texts) if whole_section or skill_label_content(text) is not None
    )
    candidates = find_skills(texts, skill_list_lines=skill_lines)
    nearby = {index for index, line in enumerate(section.lines) if line.number in nearby_lines}
    per_line: dict[int, set[str]] = {}
    for candidate in candidates:
        if candidate.accepted:
            per_line.setdefault(candidate.line, set()).add(candidate.alias.canonical)
    return [
        candidate
        for candidate in candidates
        if candidate.line not in nearby or len(per_line.get(candidate.line, ())) >= _MIN_SKILLS_ON_NEARBY_LINE
    ]


def _domain_support(domain: str, per_domain: dict[str, int], dictionary: SkillDictionary) -> int:
    """How many accepted skills the resume has in ``domain`` and the domains next to it."""
    related = sorted({domain, *dictionary.neighbours.get(domain, ())})
    return sum(per_domain.get(name, 0) for name in related)


def extract_hard_skills(
    sections: Iterable[Section],
    *,
    title_lines: frozenset[int] = frozenset(),
    nearby_lines: frozenset[int] = frozenset(),
) -> list[str]:
    """Canonical names of the hard skills in ``sections``: deduplicated, alphabetical.

    ``title_lines`` and ``nearby_lines`` are the line numbers of role headings
    (see ``roles.role_header_lines``): job titles and employer names are not
    skills of the person.
    """
    candidates = [
        candidate for section in sections for candidate in _section_candidates(section, title_lines, nearby_lines)
    ]
    accepted = {candidate.alias.canonical for candidate in candidates if candidate.accepted}
    dictionary = get_skill_dictionary()
    per_domain: dict[str, int] = {}
    for name in sorted(accepted):
        if dictionary.kinds[name] == HARD:
            per_domain[dictionary.domains[name]] = per_domain.get(dictionary.domains[name], 0) + 1
    supported = {
        candidate.alias.canonical
        for candidate in candidates
        if candidate.pending and _domain_support(candidate.alias.domain, per_domain, dictionary) >= _DOMAIN_SUPPORT
    }
    names = {name for name in accepted | supported if dictionary.kinds[name] == HARD}
    return sorted(names, key=lambda name: (name.casefold(), name))
