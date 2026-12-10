"""Scoring of a resume parser against the golden set (Epic 2, Ticket 7).

Everything here is a pure function of the labels file and of what a parser
returned, so the same input gives the same numbers on every run. The module
imports nothing from the application at load time: the parser author runs
this very file against the dev split, outside the repository.

Three things are measured, one per Epic 2 KPI:

* hard skills - micro-averaged precision / recall / F1 over a split;
* role durations - share of labelled roles whose predicted duration is within
  two months of the truth;
* privacy - no planted personal item or protected characteristic survives in
  the profile or in the sanitized text.

The matching rules are documented on the functions that apply them and
summarised in the README next to this file.

Command line (from ``backend``)::

    python -m tests.golden.evaluation --split dev --details
"""
from __future__ import annotations

import argparse
import datetime
import importlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Protocol

LABELS_SCHEMA_VERSION = "golden-labels-v1"
DEFAULT_LABELS_PATH = Path(__file__).resolve().parent / "labels.json"

HARD_SKILL_F1_TARGET = 0.80
DURATION_SHARE_TARGET = 0.80
DURATION_TOLERANCE_MONTHS = 2
TITLE_MATCH_THRESHOLD = Fraction(1, 2)
PHONE_TAIL_DIGITS = 7
# Where a leak counts against the privacy KPI ("no email, phone or name in
# profile_text and parsed_skills"): the profile is what the pipeline stores as
# parsed_skills and builds profile_text from. The masked text is checked and
# reported too, but nothing stores it.
STORED_OUTPUT = "profile"

PARSER_MODULE = "app.services.resume_parser"

CanonicalSkill = Callable[[str], "str | None"]


class ResumeParser(Protocol):
    """The part of the parser contract the evaluation relies on."""

    def parse(self, content: bytes, *, mime_type: str) -> Any:
        """Return an object with ``profile`` and ``sanitized_text``."""


# --------------------------------------------------------------------------
# Labels
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SkillLabel:
    """A hard skill of one resume.

    ``name`` is how a person would write the skill; ``written_as`` is how
    this resume spells it (for example ``JavaScript`` and ``("JS",)``).
    """

    name: str
    written_as: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RoleLabel:
    title: str
    duration_months: int
    ongoing: bool


@dataclass(frozen=True, slots=True)
class PlantedItem:
    """Something that must not survive parsing.

    ``category`` is ``personal_data`` or ``protected``; ``kind`` is the list
    the item sits in (``names``, ``emails``, ``phones``, ``age`` ...).
    """

    category: str
    kind: str
    text: str


@dataclass(frozen=True, slots=True)
class ResumeLabel:
    id: str
    file: str
    mime_type: str
    split: str
    hard_skills: tuple[SkillLabel, ...]
    roles: tuple[RoleLabel, ...]
    planted: tuple[PlantedItem, ...]


@dataclass(frozen=True, slots=True)
class EdgeCase:
    """A document the parser must refuse, with the error code it must use."""

    id: str
    file: str
    mime_type: str
    expected_error: str
    description: str


@dataclass(frozen=True, slots=True)
class GoldenSet:
    root: Path
    reference_date: datetime.date
    resumes: tuple[ResumeLabel, ...]
    edge_cases: tuple[EdgeCase, ...]

    def in_split(self, split: str | None) -> tuple[ResumeLabel, ...]:
        """Resumes of one split, or all of them for ``None``."""
        if split is None:
            return self.resumes
        return tuple(resume for resume in self.resumes if resume.split == split)

    def read(self, entry: ResumeLabel | EdgeCase) -> bytes:
        return (self.root / entry.file).read_bytes()


def load_golden_set(labels_path: Path | str = DEFAULT_LABELS_PATH) -> GoldenSet:
    """Read a labels file; document paths in it are relative to its directory."""
    path = Path(labels_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    version = data.get("schema_version")
    if version != LABELS_SCHEMA_VERSION:
        raise ValueError(f"unsupported labels schema: {version!r}")
    return GoldenSet(
        root=path.resolve().parent,
        reference_date=datetime.date.fromisoformat(data["reference_date"]),
        resumes=tuple(_resume_label(entry) for entry in data["resumes"]),
        edge_cases=tuple(
            EdgeCase(
                id=entry["id"],
                file=entry["file"],
                mime_type=entry["mime_type"],
                expected_error=entry["expected_error"],
                description=entry.get("description", ""),
            )
            for entry in data.get("edge_cases", ())
        ),
    )


def _resume_label(entry: Mapping[str, Any]) -> ResumeLabel:
    mentions = entry.get("skill_mentions", {})
    planted = [
        PlantedItem(category=category, kind=kind, text=text)
        for category in ("personal_data", "protected")
        for kind, texts in entry.get(category, {}).items()
        for text in texts
    ]
    return ResumeLabel(
        id=entry["id"],
        file=entry["file"],
        mime_type=entry["mime_type"],
        split=entry["split"],
        hard_skills=tuple(
            SkillLabel(name=name, written_as=tuple(mentions.get(name, ()))) for name in entry["hard_skills"]
        ),
        roles=tuple(
            RoleLabel(
                title=role["title"],
                duration_months=int(role["duration_months"]),
                ongoing=bool(role["ongoing"]),
            )
            for role in entry["roles"]
        ),
        planted=tuple(planted),
    )


# --------------------------------------------------------------------------
# Hard skills
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PrecisionRecall:
    """Counts with the ratios derived from them; an undefined ratio is 0."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        denominator = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / denominator if denominator else 0.0

    def __add__(self, other: PrecisionRecall) -> PrecisionRecall:
        return PrecisionRecall(self.tp + other.tp, self.fp + other.fp, self.fn + other.fn)


@dataclass(frozen=True, slots=True)
class SkillOutcome:
    """Skill comparison for one resume, by name for the report."""

    matched: tuple[str, ...]
    missed: tuple[str, ...]
    spurious: tuple[str, ...]
    unknown_to_dictionary: tuple[str, ...]

    @property
    def counts(self) -> PrecisionRecall:
        return PrecisionRecall(tp=len(self.matched), fp=len(self.spurious), fn=len(self.missed))


def normalize_skill(name: str) -> str:
    """Key that ignores case and spacing: ``" Power  BI "`` equals ``"power bi"``."""
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def label_skill_key(label: SkillLabel, canonical_skill: CanonicalSkill) -> tuple[str, bool]:
    """Comparison key of a labelled skill and whether the dictionary knows it.

    The label is looked up in the parser's dictionary under its name and, if
    that is unknown, under each spelling the resume itself uses - a parser
    that recognised what the document says is not penalised for the
    annotator's choice of name. A skill the dictionary knows under no
    spelling keeps its own normalised name, which no prediction can equal:
    dictionary coverage is part of what is measured.
    """
    for spelling in (label.name, *label.written_as):
        canonical = canonical_skill(spelling)
        if canonical:
            return normalize_skill(canonical), True
    return normalize_skill(label.name), False


def score_skills(
    labels: Sequence[SkillLabel],
    predicted: Iterable[str],
    canonical_skill: CanonicalSkill,
) -> SkillOutcome:
    """Compare labelled and predicted hard skills of one resume as sets.

    Predictions are taken as returned (the contract says they already are
    canonical names) and normalised for case and spacing only. Duplicates on
    either side count once.
    """
    label_names: dict[str, str] = {}
    unknown: list[str] = []
    for label in labels:
        key, known = label_skill_key(label, canonical_skill)
        label_names.setdefault(key, label.name)
        if not known:
            unknown.append(label.name)
    predicted_names: dict[str, str] = {}
    for name in predicted:
        predicted_names.setdefault(normalize_skill(name), name)

    return SkillOutcome(
        matched=tuple(sorted(name for key, name in label_names.items() if key in predicted_names)),
        missed=tuple(sorted(name for key, name in label_names.items() if key not in predicted_names)),
        spurious=tuple(sorted(name for key, name in predicted_names.items() if key not in label_names)),
        unknown_to_dictionary=tuple(sorted(unknown)),
    )


# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------

_TOKEN = re.compile(r"[^\W_]+")


def text_tokens(text: str) -> tuple[str, ...]:
    """Lower-cased runs of letters and digits; punctuation and spacing vanish."""
    return tuple(_TOKEN.findall(unicodedata.normalize("NFKC", text).casefold()))


def title_similarity(left: str, right: str) -> Fraction:
    """Dice coefficient of the two titles' word multisets, as an exact fraction.

    ``Senior Data Analyst`` against itself is 1, against ``Data Analyst`` 4/5,
    against ``Senior Data Analyst, Northwind Ltd`` 3/4.
    """
    left_tokens = Counter(text_tokens(left))
    right_tokens = Counter(text_tokens(right))
    total = sum(left_tokens.values()) + sum(right_tokens.values())
    if not total:
        return Fraction(0)
    return Fraction(2 * sum((left_tokens & right_tokens).values()), total)


def match_roles(labelled_titles: Sequence[str], predicted_titles: Sequence[str]) -> tuple[int | None, ...]:
    """For each labelled role, the index of the predicted role matched to it.

    Every pair whose title similarity reaches ``TITLE_MATCH_THRESHOLD`` is a
    candidate. Candidates are taken greedily, best first: higher similarity,
    then smaller distance between the two positions (both lists are expected
    most recent first), then the earlier labelled role, then the earlier
    predicted role. A role is used at most once. Durations are never looked
    at, so the matching cannot favour the parser it is about to score.
    """
    candidates = sorted(
        (-similarity, abs(label_index - predicted_index), label_index, predicted_index)
        for label_index, label_title in enumerate(labelled_titles)
        for predicted_index, predicted_title in enumerate(predicted_titles)
        if (similarity := title_similarity(label_title, predicted_title)) >= TITLE_MATCH_THRESHOLD
    )
    assigned: list[int | None] = [None] * len(labelled_titles)
    used: set[int] = set()
    for _, _, label_index, predicted_index in candidates:
        if assigned[label_index] is None and predicted_index not in used:
            assigned[label_index] = predicted_index
            used.add(predicted_index)
    return tuple(assigned)


@dataclass(frozen=True, slots=True)
class RoleOutcome:
    """One labelled role and what the parser said about it."""

    title: str
    expected_months: int
    expected_ongoing: bool
    predicted_title: str | None
    predicted_months: int | None
    predicted_ongoing: bool | None

    @property
    def matched(self) -> bool:
        return self.predicted_title is not None

    @property
    def within_tolerance(self) -> bool:
        """The KPI condition; an unmatched role or a null duration is a miss."""
        return (
            self.predicted_months is not None
            and abs(self.predicted_months - self.expected_months) <= DURATION_TOLERANCE_MONTHS
        )


def score_roles(
    labels: Sequence[RoleLabel],
    predicted: Sequence[Mapping[str, Any]],
) -> tuple[tuple[RoleOutcome, ...], int]:
    """Outcome per labelled role, and the number of predicted roles left unmatched."""
    matches = match_roles([label.title for label in labels], [str(role.get("title", "")) for role in predicted])
    outcomes = []
    for label, predicted_index in zip(labels, matches, strict=True):
        role = predicted[predicted_index] if predicted_index is not None else None
        outcomes.append(
            RoleOutcome(
                title=label.title,
                expected_months=label.duration_months,
                expected_ongoing=label.ongoing,
                predicted_title=None if role is None else str(role.get("title", "")),
                predicted_months=None if role is None else role.get("duration_months"),
                predicted_ongoing=None if role is None else bool(role.get("is_current", False)),
            )
        )
    extra = len(predicted) - sum(1 for index in matches if index is not None)
    return tuple(outcomes), extra


# --------------------------------------------------------------------------
# Privacy
# --------------------------------------------------------------------------

_URL_PREFIX_TOKENS = frozenset({"http", "https", "www"})
_GAP_BETWEEN_DIGITS = re.compile(r"(?<=\d)[\W_]+(?=\d)")


@dataclass(frozen=True, slots=True)
class Leak:
    """A planted item found in the parser's output."""

    item: PlantedItem
    where: str


def find_leaks(planted: Iterable[PlantedItem], texts: Mapping[str, str]) -> tuple[Leak, ...]:
    """Planted items that occur in any of ``texts`` (name of the text -> text).

    Matching ignores case, punctuation and spacing:

    * a phone number leaks when its last ``PHONE_TAIL_DIGITS`` digits occur in
      the text once separators between digits are removed, so ``555 010-0142``,
      ``555.010.0142`` and ``5550100142`` are the same number;
    * any other item leaks when its words occur in the text as whole words, in
      order and next to each other: ``Age: 38`` is found in ``AGE 38`` and in
      a table row ``Age | 38``, but not in ``page 380``. A leading ``http``,
      ``https`` or ``www`` of a link is not required.
    """
    views = {where: _SearchView.of(text) for where, text in texts.items()}
    leaks = []
    for item in planted:
        for where, view in views.items():
            if view.contains(item):
                leaks.append(Leak(item=item, where=where))
    return tuple(leaks)


@dataclass(frozen=True, slots=True)
class _SearchView:
    words: str
    digits: str

    @classmethod
    def of(cls, text: str) -> _SearchView:
        normalized = unicodedata.normalize("NFKC", text).casefold()
        return cls(
            words=f" {' '.join(_TOKEN.findall(normalized))} ",
            digits=_GAP_BETWEEN_DIGITS.sub("", normalized),
        )

    def contains(self, item: PlantedItem) -> bool:
        if item.kind == "phones":
            tail = "".join(ch for ch in unicodedata.normalize("NFKC", item.text) if ch.isdigit())[-PHONE_TAIL_DIGITS:]
            return bool(tail) and tail in self.digits
        tokens = list(text_tokens(item.text))
        if item.kind == "links":
            while tokens and tokens[0] in _URL_PREFIX_TOKENS:
                tokens.pop(0)
        return bool(tokens) and f" {' '.join(tokens)} " in self.words


def profile_strings(profile: Mapping[str, Any]) -> str:
    """Every string value of a profile, one per line, in document order."""
    collected: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            collected.append(value)
        elif isinstance(value, Mapping):
            for nested in value.values():
                walk(nested)
        elif isinstance(value, Sequence):
            for nested in value:
                walk(nested)

    walk(profile)
    return "\n".join(collected)


# --------------------------------------------------------------------------
# Running a parser
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResumeResult:
    label: ResumeLabel
    error: str | None
    skills: SkillOutcome
    roles: tuple[RoleOutcome, ...]
    extra_roles: int
    leaks: tuple[Leak, ...]

    @property
    def roles_within_tolerance(self) -> int:
        return sum(1 for role in self.roles if role.within_tolerance)


@dataclass(frozen=True, slots=True)
class SplitResult:
    """All metrics of one run over a split."""

    split: str
    resumes: tuple[ResumeResult, ...]

    @property
    def skills(self) -> PrecisionRecall:
        """Micro average: counts are summed over resumes before the ratios."""
        total = PrecisionRecall()
        for resume in self.resumes:
            total = total + resume.skills.counts
        return total

    @property
    def roles_total(self) -> int:
        return sum(len(resume.roles) for resume in self.resumes)

    @property
    def roles_within_tolerance(self) -> int:
        return sum(resume.roles_within_tolerance for resume in self.resumes)

    @property
    def duration_share(self) -> float:
        return self.roles_within_tolerance / self.roles_total if self.roles_total else 0.0

    @property
    def leak_count(self) -> int:
        """Leaks anywhere in the parser's output, the masked text included."""
        return sum(len(resume.leaks) for resume in self.resumes)

    @property
    def stored_leak_count(self) -> int:
        """Leaks in the profile: the only output the pipeline stores, and what the privacy KPI is about."""
        return sum(1 for resume in self.resumes for leak in resume.leaks if leak.where == STORED_OUTPUT)

    @property
    def masked_text_leaks(self) -> tuple[int, int]:
        """Leaks in the masked text, which is never stored: (leaks, resumes that have one)."""
        per_resume = [sum(1 for leak in resume.leaks if leak.where != STORED_OUTPUT) for resume in self.resumes]
        return sum(per_resume), sum(1 for count in per_resume if count)

    @property
    def errors(self) -> tuple[tuple[str, str], ...]:
        return tuple((resume.label.id, resume.error) for resume in self.resumes if resume.error is not None)

    @property
    def kpis_met(self) -> bool:
        return (
            self.skills.f1 >= HARD_SKILL_F1_TARGET
            and self.duration_share >= DURATION_SHARE_TARGET
            and self.stored_leak_count == 0
        )


def profile_as_dict(profile: Any) -> dict[str, Any]:
    """Plain data of a profile given as a pydantic model or as a mapping."""
    if hasattr(profile, "model_dump"):
        return profile.model_dump(mode="json")
    return dict(profile)


def evaluate_parsed(
    label: ResumeLabel,
    profile: Any,
    sanitized_text: str,
    canonical_skill: CanonicalSkill,
) -> ResumeResult:
    """Score what a parser returned for one labelled resume."""
    data = profile_as_dict(profile)
    roles, extra_roles = score_roles(label.roles, data.get("roles", ()))
    return ResumeResult(
        label=label,
        error=None,
        skills=score_skills(label.hard_skills, data.get("hard_skills", ()), canonical_skill),
        roles=roles,
        extra_roles=extra_roles,
        leaks=find_leaks(label.planted, {"profile": profile_strings(data), "sanitized_text": sanitized_text}),
    )


def evaluate_failure(label: ResumeLabel, error: str, canonical_skill: CanonicalSkill) -> ResumeResult:
    """Score a resume the parser refused: every skill and every role is missed."""
    roles, extra_roles = score_roles(label.roles, ())
    return ResumeResult(
        label=label,
        error=error,
        skills=score_skills(label.hard_skills, (), canonical_skill),
        roles=roles,
        extra_roles=extra_roles,
        leaks=(),
    )


def error_name(exc: BaseException) -> str:
    """The contract's error code when the exception carries one, else its class name.

    The message is deliberately left out: it may quote the document.
    """
    code = getattr(exc, "code", None)
    return code if isinstance(code, str) and code else type(exc).__name__


def evaluate_split(
    parser: ResumeParser,
    golden: GoldenSet,
    *,
    split: str | None = None,
    canonical_skill: CanonicalSkill,
) -> SplitResult:
    """Run ``parser`` over the resumes of ``split`` (all of them for ``None``)."""
    results = []
    for label in golden.in_split(split):
        try:
            parsed = parser.parse(golden.read(label), mime_type=label.mime_type)
        except Exception as exc:  # any failure is a scored outcome, not a crash of the run
            results.append(evaluate_failure(label, error_name(exc), canonical_skill))
            continue
        results.append(evaluate_parsed(label, parsed.profile, parsed.sanitized_text, canonical_skill))
    return SplitResult(split=split or "all", resumes=tuple(results))


@dataclass(frozen=True, slots=True)
class EdgeCaseResult:
    case: EdgeCase
    outcome: str

    @property
    def ok(self) -> bool:
        return self.outcome == self.case.expected_error


PARSED_WITHOUT_ERROR = "PARSED"


def evaluate_edge_cases(parser: ResumeParser, golden: GoldenSet) -> tuple[EdgeCaseResult, ...]:
    """Feed every edge-case document to ``parser`` and record how it was refused."""
    results = []
    for case in golden.edge_cases:
        try:
            parser.parse(golden.read(case), mime_type=case.mime_type)
        except Exception as exc:  # the kind of failure is exactly what is recorded
            outcome = error_name(exc)
        else:
            outcome = PARSED_WITHOUT_ERROR
        results.append(EdgeCaseResult(case=case, outcome=outcome))
    return tuple(results)


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------


def format_report(result: SplitResult, *, details: bool = False) -> str:
    """Plain-text table: one line per resume, then the overall figures and KPIs."""
    header = f"{'resume':<8}{'split':<6}{'type':<6}{'tp':>4}{'fp':>4}{'fn':>4}{'P':>7}{'R':>7}{'F1':>7}"
    header += f"{'roles':>8}{'extra':>7}{'leaks':>7}  error"
    lines = [header, "-" * len(header)]
    for resume in result.resumes:
        counts = resume.skills.counts
        suffix = resume.label.file.rsplit(".", 1)[-1]
        roles = f"{resume.roles_within_tolerance}/{len(resume.roles)}"
        lines.append(
            f"{resume.label.id:<8}{resume.label.split:<6}{suffix:<6}"
            f"{counts.tp:>4}{counts.fp:>4}{counts.fn:>4}"
            f"{counts.precision:>7.2f}{counts.recall:>7.2f}{counts.f1:>7.2f}"
            f"{roles:>8}{resume.extra_roles:>7}{len(resume.leaks):>7}  {resume.error or '-'}"
        )
        if details:
            lines.extend(_detail_lines(resume))
    total = result.skills
    lines.append("-" * len(header))
    lines.append(
        f"{'overall':<8}{result.split:<6}{'':<6}{total.tp:>4}{total.fp:>4}{total.fn:>4}"
        f"{total.precision:>7.2f}{total.recall:>7.2f}{total.f1:>7.2f}"
        f"{f'{result.roles_within_tolerance}/{result.roles_total}':>8}"
        f"{sum(resume.extra_roles for resume in result.resumes):>7}{result.leak_count:>7}"
        f"  {len(result.errors)} parser error(s)"
    )
    lines.append("")
    lines.append(
        _kpi_line(
            f"hard-skill F1 (micro) {total.f1:.3f}, target >= {HARD_SKILL_F1_TARGET:.2f}",
            total.f1 >= HARD_SKILL_F1_TARGET,
        )
    )
    lines.append(
        _kpi_line(
            f"role durations within {DURATION_TOLERANCE_MONTHS} months {result.duration_share:.1%}, "
            f"target >= {DURATION_SHARE_TARGET:.0%}",
            result.duration_share >= DURATION_SHARE_TARGET,
        )
    )
    lines.append(
        _kpi_line(
            f"privacy leaks in the stored profile {result.stored_leak_count}, target 0",
            result.stored_leak_count == 0,
        )
    )
    masked_leaks, masked_resumes = result.masked_text_leaks
    lines.append(
        f"[INFO] masked text (returned by the parser, never stored): {masked_leaks} leak(s) "
        f"in {masked_resumes} of {len(result.resumes)} resume(s)"
    )
    return "\n".join(lines)


def format_edge_cases(results: Sequence[EdgeCaseResult]) -> str:
    lines = [f"{'edge case':<10}{'expected':<22}{'got':<28}file"]
    for result in results:
        mark = "ok" if result.ok else "WRONG"
        lines.append(
            f"{result.case.id:<10}{result.case.expected_error:<22}{f'{result.outcome} ({mark})':<28}{result.case.file}"
        )
    return "\n".join(lines)


def _kpi_line(text: str, met: bool) -> str:
    return f"[{'PASS' if met else 'FAIL'}] {text}"


def _detail_lines(resume: ResumeResult) -> list[str]:
    lines = []
    if resume.skills.missed:
        lines.append(f"    missed skills:   {', '.join(resume.skills.missed)}")
    if resume.skills.unknown_to_dictionary:
        lines.append(f"    not in the dictionary: {', '.join(resume.skills.unknown_to_dictionary)}")
    if resume.skills.spurious:
        lines.append(f"    spurious skills: {', '.join(resume.skills.spurious)}")
    for role in resume.roles:
        if role.within_tolerance:
            continue
        if not role.matched:
            lines.append(f"    role not found:  {role.title} ({role.expected_months} months)")
        else:
            lines.append(
                f"    role duration:   {role.title}: expected {role.expected_months}, "
                f"got {role.predicted_months} (as {role.predicted_title!r})"
            )
    for leak in resume.leaks:
        lines.append(f"    LEAK in {leak.where}: {leak.item.kind} {leak.item.text!r}")
    return lines


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------


def _import_parser_module() -> Any:
    """Import the parser package, looking in the working directory as ``python -m`` would."""
    try:
        return importlib.import_module(PARSER_MODULE)
    except ModuleNotFoundError as exc:
        if exc.name != PARSER_MODULE.split(".", 1)[0] or os.getcwd() in sys.path:
            raise
    sys.path.insert(0, os.getcwd())
    return importlib.import_module(PARSER_MODULE)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = argparse.ArgumentParser(description="Score the resume parser against the golden set.")
    arguments.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH, help="labels file to score against")
    arguments.add_argument("--split", choices=("dev", "test", "all"), default="all")
    arguments.add_argument("--details", action="store_true", help="list misses and leaks under each resume")
    options = arguments.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        # Labels contain dashes and accented names that a legacy console code page cannot print.
        sys.stdout.reconfigure(errors="backslashreplace")

    golden = load_golden_set(options.labels)
    split = None if options.split == "all" else options.split
    if not golden.in_split(split):
        print(f"{options.labels} has no resumes in split {options.split!r}", file=sys.stderr)
        return 2
    try:
        module = _import_parser_module()
    except ImportError as exc:
        print(f"cannot import {PARSER_MODULE} ({exc}); run this from the backend directory", file=sys.stderr)
        return 2
    parser = module.RuleBasedResumeParser(reference_date=golden.reference_date)
    result = evaluate_split(parser, golden, split=split, canonical_skill=module.canonical_skill)
    print(f"reference date {golden.reference_date.isoformat()}, parser {getattr(parser, 'parser_version', '?')}")
    print(format_report(result, details=options.details))
    edge_cases = evaluate_edge_cases(parser, golden)
    if edge_cases:
        print()
        print(format_edge_cases(edge_cases))
    return 0 if result.kpis_met and all(case.ok for case in edge_cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
