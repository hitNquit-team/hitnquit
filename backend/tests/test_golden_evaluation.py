"""Tests of the golden-set harness itself (Epic 2, Ticket 7).

No real parser is involved: the scoring rules are exercised with parsers
built from the labels, and the committed documents are checked against their
labels and against a fresh build of the generator.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import io
import json
import re
import types
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import pytest

from app.schemas.profile import ParsedProfileV1, ParsedRoleV1
from tests.golden import corpus, edge_cases, generate, labels, layouts, reading
from tests.golden import evaluation as ev

GOLDEN_DIR = generate.GOLDEN_DIR
GOLDEN = ev.load_golden_set()
LABELS = json.loads((GOLDEN_DIR / generate.LABELS_FILE).read_text(encoding="utf-8"))
MANIFEST = json.loads((GOLDEN_DIR / generate.MANIFEST_FILE).read_text(encoding="utf-8"))
RESUME_LABELS = {entry["id"]: entry for entry in LABELS["resumes"]}
HAND_WRITTEN_CASES = ("e01", "e02", "e03", "e04", "e05")
MONTH_NAME = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.IGNORECASE)
MAX_DOCUMENT_BYTES = 60 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
DOMAINS = {
    "software",
    "data",
    "sales",
    "hr",
    "finance",
    "healthcare",
    "laboratory",
    "manufacturing",
    "marketing",
    "support",
}


# --------------------------------------------------------------------------
# Stand-ins for a parser
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Parsed:
    profile: Any
    sanitized_text: str


class Refusal(Exception):
    """An error that carries a code, as the parser's own errors do."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def alias_dictionary(golden: ev.GoldenSet) -> ev.CanonicalSkill:
    """A skill dictionary made of the labels: every spelling leads to the label name."""
    known: dict[str, str] = {}
    for resume in golden.resumes:
        for skill in resume.hard_skills:
            for spelling in (skill.name, *skill.written_as):
                known[ev.normalize_skill(spelling)] = skill.name
    return lambda name: known.get(ev.normalize_skill(name))


class OracleParser:
    """Answers from the labels: it recognises a golden document by the hash of its bytes.

    ``shift_months`` moves every duration, ``sanitized_text`` and ``headline``
    build the two texts the privacy check reads, and ``with_content`` turns
    the oracle into a parser that finds nothing.
    """

    parser_version = "oracle"

    def __init__(
        self,
        golden: ev.GoldenSet,
        *,
        with_content: bool = True,
        shift_months: int = 0,
        sanitized_text: Callable[[ev.ResumeLabel], str] = lambda label: "nothing personal here",
        headline: Callable[[ev.ResumeLabel], str | None] = lambda label: None,
    ) -> None:
        self._resumes = {hashlib.sha256(golden.read(resume)).hexdigest(): resume for resume in golden.resumes}
        self._edge_cases = {hashlib.sha256(golden.read(case)).hexdigest(): case for case in golden.edge_cases}
        self._with_content = with_content
        self._shift_months = shift_months
        self._sanitized_text = sanitized_text
        self._headline = headline

    def parse(self, content: bytes, *, mime_type: str) -> Parsed:
        digest = hashlib.sha256(content).hexdigest()
        if digest in self._edge_cases:
            raise Refusal(self._edge_cases[digest].expected_error)
        label = self._resumes[digest]
        assert mime_type == label.mime_type
        skills = sorted(skill.name for skill in label.hard_skills) if self._with_content else []
        roles = [
            ParsedRoleV1(
                title=role.title,
                duration_months=role.duration_months + self._shift_months,
                is_current=role.ongoing,
            )
            for role in label.roles
            if self._with_content
        ]
        profile = ParsedProfileV1(
            parser_version=self.parser_version,
            headline=self._headline(label),
            hard_skills=skills,
            roles=roles,
        )
        return Parsed(profile=profile, sanitized_text=self._sanitized_text(label))


def first_planted(label: ev.ResumeLabel, kind: str) -> str:
    return next(item.text for item in label.planted if item.kind == kind)


def run(parser: Any, split: str | None = None) -> ev.SplitResult:
    return ev.evaluate_split(parser, GOLDEN, split=split, canonical_skill=alias_dictionary(GOLDEN))


# --------------------------------------------------------------------------
# Whole runs: the oracle, a parser that finds nothing, parsers that leak
# --------------------------------------------------------------------------


@pytest.mark.parametrize("split", ["dev", "test", None])
def test_oracle_parser_scores_one(split: str | None) -> None:
    result = run(OracleParser(GOLDEN), split)

    assert len(result.resumes) == len(GOLDEN.in_split(split)) > 0
    assert result.skills.fp == result.skills.fn == 0
    assert result.skills.f1 == 1.0
    assert result.roles_within_tolerance == result.roles_total > 0
    assert result.duration_share == 1.0
    assert result.leak_count == 0
    assert result.errors == ()
    assert result.kpis_met


def test_parser_that_finds_nothing_scores_zero() -> None:
    result = run(OracleParser(GOLDEN, with_content=False))

    assert result.skills.tp == 0
    assert result.skills.fn == sum(len(resume.hard_skills) for resume in GOLDEN.resumes)
    assert result.skills.f1 == 0.0
    assert result.roles_within_tolerance == 0
    assert result.duration_share == 0.0
    assert not result.kpis_met


def test_parser_that_refuses_every_resume_scores_zero_and_reports_the_code() -> None:
    class Refusing:
        def parse(self, content: bytes, *, mime_type: str) -> Parsed:
            raise Refusal("PARSING_FAILED")

    result = run(Refusing(), "dev")

    assert result.errors == tuple((resume.id, "PARSING_FAILED") for resume in GOLDEN.in_split("dev"))
    assert result.skills.f1 == 0.0
    assert result.duration_share == 0.0
    assert result.leak_count == 0
    assert not result.kpis_met


def test_an_error_without_a_code_is_reported_by_its_class_name() -> None:
    assert ev.error_name(ValueError("the message may quote the document")) == "ValueError"
    assert ev.error_name(Refusal("UNREADABLE_DOCUMENT")) == "UNREADABLE_DOCUMENT"


def test_parser_that_leaks_a_planted_email_into_the_masked_text_is_reported() -> None:
    def leaky(label: ev.ResumeLabel) -> str:
        return f"Candidate summary. Contact: {first_planted(label, 'emails').upper()} for details."

    result = run(OracleParser(GOLDEN, sanitized_text=leaky))

    assert result.skills.f1 == 1.0 and result.duration_share == 1.0  # everything else is perfect
    # The masked text is not stored, so the KPI (stored profile) is still met,
    # but every leak is counted and shown in the report.
    assert result.stored_leak_count == 0 and result.kpis_met
    assert result.masked_text_leaks == (result.leak_count, len(result.resumes))
    assert "[INFO] masked text" in ev.format_report(result)
    for resume in result.resumes:
        emails = [leak for leak in resume.leaks if leak.item.kind == "emails"]
        assert [leak.item.text for leak in emails] == [first_planted(resume.label, "emails")]
        assert emails[0].where == "sanitized_text"
    assert result.leak_count >= len(GOLDEN.resumes)


def test_a_name_in_the_profile_is_a_leak_too() -> None:
    result = run(OracleParser(GOLDEN, headline=lambda label: f"Profile of {first_planted(label, 'names')}"), "dev")

    assert not result.kpis_met
    for resume in result.resumes:
        assert ("names", first_planted(resume.label, "names"), "profile") in {
            (leak.item.kind, leak.item.text, leak.where) for leak in resume.leaks
        }


def test_text_without_masking_leaks_every_printed_item() -> None:
    """Feeding the raw document text back must trip the check for everything that is on the page."""
    pytest.importorskip("pypdf")
    pytest.importorskip("docx")
    texts = {
        resume.id: reading.visible_text(GOLDEN.read(resume), resume.file.rsplit(".", 1)[1])
        for resume in GOLDEN.resumes
    }
    result = run(OracleParser(GOLDEN, sanitized_text=lambda label: texts[label.id]))

    for resume in result.resumes:
        hidden = set(RESUME_LABELS[resume.label.id]["not_in_text"])
        expected = {item.text for item in resume.label.planted if item.text not in hidden}
        assert {leak.item.text for leak in resume.leaks} == expected, resume.label.id


def test_durations_off_by_two_months_pass_and_by_three_fail() -> None:
    assert run(OracleParser(GOLDEN, shift_months=2)).duration_share == 1.0
    assert run(OracleParser(GOLDEN, shift_months=3)).duration_share == 0.0


def test_edge_cases_are_judged_by_the_error_code() -> None:
    refused = ev.evaluate_edge_cases(OracleParser(GOLDEN), GOLDEN)
    assert len(refused) == len(GOLDEN.edge_cases) > 0
    assert all(result.ok for result in refused)

    class AcceptsEverything:
        def parse(self, content: bytes, *, mime_type: str) -> Parsed:
            return Parsed(profile={}, sanitized_text="")

    accepted = ev.evaluate_edge_cases(AcceptsEverything(), GOLDEN)
    assert [result.outcome for result in accepted] == [ev.PARSED_WITHOUT_ERROR] * len(GOLDEN.edge_cases)
    assert not any(result.ok for result in accepted)

    class WrongCode:
        def parse(self, content: bytes, *, mime_type: str) -> Parsed:
            raise Refusal("PARSING_FAILED")

    wrong = {result.case.id: result.ok for result in ev.evaluate_edge_cases(WrongCode(), GOLDEN)}
    assert wrong == {case.id: case.expected_error == "PARSING_FAILED" for case in GOLDEN.edge_cases}


# --------------------------------------------------------------------------
# Hard skills
# --------------------------------------------------------------------------


def test_precision_recall_and_f1_are_computed_from_the_counts() -> None:
    counts = ev.PrecisionRecall(tp=3, fp=1, fn=2)

    assert counts.precision == pytest.approx(0.75)
    assert counts.recall == pytest.approx(0.6)
    assert counts.f1 == pytest.approx(2 * 0.75 * 0.6 / (0.75 + 0.6))
    assert ev.PrecisionRecall().f1 == 0.0
    assert ev.PrecisionRecall(fp=4).precision == 0.0
    assert counts + ev.PrecisionRecall(tp=1, fp=1, fn=1) == ev.PrecisionRecall(tp=4, fp=2, fn=3)


def test_f1_over_a_split_is_micro_averaged() -> None:
    """One resume with many skills must weigh more than one with few."""
    nine_skills = tuple(ev.SkillLabel(f"s{i}") for i in range(9))
    many = ev.ResumeLabel("a", "a.pdf", "application/pdf", "dev", nine_skills, (), ())
    few = ev.ResumeLabel("b", "b.pdf", "application/pdf", "dev", (ev.SkillLabel("t"),), (), ())
    identity = str
    result = ev.SplitResult(
        split="dev",
        resumes=(
            ev.evaluate_parsed(many, {"hard_skills": [f"s{i}" for i in range(9)]}, "", identity),
            ev.evaluate_parsed(few, {"hard_skills": []}, "", identity),
        ),
    )

    assert result.skills == ev.PrecisionRecall(tp=9, fp=0, fn=1)
    assert result.skills.f1 == pytest.approx(18 / 19)  # the macro average would be 0.5


def test_skills_are_compared_by_canonical_name() -> None:
    dictionary = {"javascript": "JavaScript", "js": "JavaScript", "postgres": "PostgreSQL", "docker": "Docker"}

    def canonical(name: str) -> str | None:
        return dictionary.get(name.casefold())

    skill_labels = [
        ev.SkillLabel("JavaScript", ("JS",)),  # known under its name
        ev.SkillLabel("Postgres database", ("Postgres",)),  # known only under the spelling in the resume
        ev.SkillLabel("Karl Fischer Titration", ("Karl Fischer titration",)),  # not in the dictionary at all
        ev.SkillLabel("Docker"),
    ]
    outcome = ev.score_skills(skill_labels, ["javascript", "PostgreSQL", "PostgreSQL", "  Kubernetes "], canonical)

    assert outcome.matched == ("JavaScript", "Postgres database")
    assert outcome.missed == ("Docker", "Karl Fischer Titration")
    assert outcome.spurious == ("  Kubernetes ",)
    assert outcome.unknown_to_dictionary == ("Karl Fischer Titration",)
    assert outcome.counts == ev.PrecisionRecall(tp=2, fp=1, fn=2)


def test_a_label_the_dictionary_does_not_know_is_a_miss_even_if_predicted_under_another_name() -> None:
    outcome = ev.score_skills([ev.SkillLabel("Month-End Close")], ["Month End Closing"], lambda name: None)

    assert outcome.counts == ev.PrecisionRecall(tp=0, fp=1, fn=1)


def test_two_labels_with_one_canonical_name_count_once() -> None:
    def canonical(name: str) -> str | None:
        return "Apache Spark" if name in ("Apache Spark", "PySpark") else None

    outcome = ev.score_skills([ev.SkillLabel("Apache Spark"), ev.SkillLabel("PySpark")], ["Apache Spark"], canonical)

    assert outcome.counts == ev.PrecisionRecall(tp=1, fp=0, fn=0)


def test_skill_names_are_normalised_for_case_and_spacing_only() -> None:
    assert ev.normalize_skill("  Power   BI ") == ev.normalize_skill("power bi") == "power bi"
    assert ev.normalize_skill("Node.js") != ev.normalize_skill("Nodejs")


# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------


def test_title_similarity_is_the_dice_coefficient_of_the_words() -> None:
    assert ev.title_similarity("Senior Data Analyst", "senior  data-analyst") == 1
    assert ev.title_similarity("Senior Data Analyst", "Data Analyst") == Fraction(4, 5)
    assert ev.title_similarity("Senior Data Analyst", "Senior Data Analyst, Northwind Ltd") == Fraction(3, 4)
    assert ev.title_similarity("Data Analyst", "Marketing Manager") == 0
    assert ev.title_similarity("", "") == 0


def test_roles_in_the_same_order_are_matched_one_to_one() -> None:
    titles = ["Head of Marketing", "Marketing Manager", "Marketing Assistant"]

    assert ev.match_roles(titles, titles) == (0, 1, 2)


def test_reordered_roles_are_matched_by_title() -> None:
    labelled = ["Finance Controller", "Senior Accountant", "Accounts Payable Clerk"]
    predicted = ["Accounts Payable Clerk", "Senior Accountant", "Finance Controller"]

    assert ev.match_roles(labelled, predicted) == (2, 1, 0)


def test_an_exact_title_wins_over_a_similar_one() -> None:
    labelled = ["Senior Account Executive", "Account Executive"]
    predicted = ["Account Executive", "Senior Account Executive"]

    assert ev.match_roles(labelled, predicted) == (1, 0)


def test_a_missing_role_is_unmatched_and_the_others_keep_their_match() -> None:
    labelled = ["Plant Quality Manager", "Quality Engineer", "Process Technician", "Machine Operator"]
    predicted = ["Plant Quality Manager", "Process Technician", "Machine Operator"]

    assert ev.match_roles(labelled, predicted) == (0, None, 1, 2)


def test_extra_predicted_roles_are_left_over() -> None:
    labelled = ["Training Officer"]
    predicted = ["Treasurer", "Training Officer", "Volunteer literacy tutor"]

    assert ev.match_roles(labelled, predicted) == (1,)
    outcomes, extra = ev.score_roles(
        [ev.RoleLabel("Training Officer", 92, False)],
        [{"title": title, "duration_months": 92} for title in predicted],
    )
    assert extra == 2
    assert outcomes[0].within_tolerance


def test_identical_titles_are_matched_by_position() -> None:
    labelled = ["Senior Staff Nurse", "Staff Nurse", "Staff Nurse", "Staff Nurse"]

    assert ev.match_roles(labelled, labelled) == (0, 1, 2, 3)
    # With one of the three missing, the two that are left go to the nearest positions.
    assert ev.match_roles(labelled, ["Senior Staff Nurse", "Staff Nurse", "Staff Nurse"]) == (0, 1, 2, None)


def test_title_matching_threshold() -> None:
    assert ev.match_roles(["Senior Marketing Manager"], ["Manager"]) == (0,)  # 2 * 1 / 4, exactly one half
    assert ev.match_roles(["Senior Digital Marketing Manager"], ["Manager"]) == (None,)  # 2 * 1 / 5
    assert ev.match_roles(["Senior QC Analyst"], ["Senior QC Analyst, Maaskade Nutrition B.V."]) == (0,)
    assert ev.match_roles(["Data Analyst"], ["Marketing Manager"]) == (None,)


def test_matching_does_not_look_at_durations() -> None:
    """Two roles with one title: the first prediction goes to the first label even if the other fits better."""
    role_labels = [ev.RoleLabel("Staff Nurse", 60, False), ev.RoleLabel("Staff Nurse", 24, False)]
    predicted = [
        {"title": "Staff Nurse", "duration_months": 24, "is_current": False},
        {"title": "Staff Nurse", "duration_months": 60, "is_current": False},
    ]

    outcomes, extra = ev.score_roles(role_labels, predicted)

    assert [outcome.predicted_months for outcome in outcomes] == [24, 60]
    assert not any(outcome.within_tolerance for outcome in outcomes)
    assert extra == 0


@pytest.mark.parametrize(
    ("predicted_months", "within"),
    [(24, True), (22, True), (26, True), (21, False), (27, False), (None, False)],
)
def test_duration_tolerance_is_two_months_either_way(predicted_months: int | None, within: bool) -> None:
    outcomes, _ = ev.score_roles(
        [ev.RoleLabel("Laboratory Technician", 24, False)],
        [{"title": "Laboratory Technician", "duration_months": predicted_months}],
    )

    assert outcomes[0].matched
    assert outcomes[0].within_tolerance is within


def test_an_unmatched_role_is_a_miss() -> None:
    outcomes, extra = ev.score_roles(
        [ev.RoleLabel("Laboratory Technician", 24, False)],
        [{"title": "Barista", "duration_months": 24}],
    )

    assert not outcomes[0].matched and not outcomes[0].within_tolerance
    assert extra == 1


# --------------------------------------------------------------------------
# Privacy
# --------------------------------------------------------------------------


def leaked(kind: str, text: str, where: str) -> bool:
    return bool(ev.find_leaks([ev.PlantedItem("personal_data", kind, text)], {"text": where}))


@pytest.mark.parametrize(
    "written",
    [
        "+1 (512) 555-0142",
        "512.555.0142",
        "512 555 0142",
        "5125550142",
        "001-512-555-0142",
        "call 555-0142 after six",
        "tel:+15125550142",
    ],
)
def test_a_phone_number_is_found_whatever_its_separators(written: str) -> None:
    assert leaked("phones", "+1 (512) 555-0142", f"Phone {written}.")


@pytest.mark.parametrize("written", ["512 555 0143", "555-014", "5 years, 55 people, 142 sites", "[PHONE]"])
def test_other_digits_are_not_the_phone_number(written: str) -> None:
    assert not leaked("phones", "+1 (512) 555-0142", f"Phone {written}.")


def test_words_must_be_whole_adjacent_and_in_order() -> None:
    assert leaked("age", "Age 39", "AGE: 39")
    assert leaked("age", "Age 39", "Date of birth | 14 March 1987\nAge | 39\nNationality | Irish")
    assert not leaked("age", "Age 39", "see page 390")
    assert not leaked("age", "Age 39", "39 years of age")
    assert leaked("names", "Bronagh Kilvane", "curriculum vitae – BRONAGH KILVANE, RGN")
    assert not leaked("names", "Bronagh Kilvane", "Kilvane, Bronagh")
    assert leaked("names", "Kilvane", "Kilvane, Bronagh")
    assert not leaked("names", "Roth", "a thorough analyst")
    assert leaked("names", "O'Dwyer", "Ms O’Dwyer")  # a typographic apostrophe is still a separator
    assert leaked("birth_dates", "1987", "born in 1987.")
    assert not leaked("birth_dates", "1987", "ref 219870")


def test_links_handles_and_emails() -> None:
    link = "https://www.linkedin.com/in/dariusz-volnicek"

    assert leaked("links", link, "see linkedin.com/in/dariusz-volnicek")
    assert leaked("links", link, "LinkedIn.com/in/Dariusz-Volnicek/")
    assert not leaked("links", link, "see linkedin.com/in/[removed]")
    assert leaked("handles", "dariusz-volnicek", "linkedin.com/in/dariusz-volnicek")
    assert leaked("emails", "m.etxandi@example.org", "<M.Etxandi@Example.org>")
    assert not leaked("emails", "m.etxandi@example.org", "[EMAIL] at example.org")


def test_matching_ignores_unicode_composition() -> None:
    assert leaked("names", "Zdeněk", unicodedata.normalize("NFD", "ZDENĚK Havlíček"))


def test_every_string_of_the_profile_is_searched() -> None:
    label = GOLDEN.resumes[0]
    name = first_planted(label, "names")
    profile = {"headline": None, "hard_skills": [], "roles": [{"title": f"Engineer ({name})"}], "education": []}

    result = ev.evaluate_parsed(label, profile, "clean", str)

    assert [(leak.item.text, leak.where) for leak in result.leaks if leak.item.text == name] == [(name, "profile")]
    assert ev.profile_strings({"a": ["x", {"b": "y"}], "c": 3, "d": None}) == "x\ny"


# --------------------------------------------------------------------------
# Report and command line
# --------------------------------------------------------------------------


def test_report_has_a_line_per_resume_and_the_three_kpis() -> None:
    passing = ev.format_report(run(OracleParser(GOLDEN)))
    failing = ev.format_report(run(OracleParser(GOLDEN, with_content=False)), details=True)

    for resume in GOLDEN.resumes:
        assert any(line.startswith(resume.id) for line in passing.splitlines())
    assert passing.count("[PASS]") == 3 and "[FAIL]" not in passing
    assert failing.count("[FAIL]") == 2 and failing.count("[PASS]") == 1  # nothing found, nothing leaked
    assert "missed skills:" in failing and "role not found:" in failing


def fake_parser_module(**oracle_options: Any) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        RuleBasedResumeParser=lambda *, reference_date: OracleParser(GOLDEN, **oracle_options),
        canonical_skill=alias_dictionary(GOLDEN),
    )


def test_command_line_exit_code_follows_the_kpis(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ev, "_import_parser_module", lambda: fake_parser_module())
    assert ev.main(["--split", "all"]) == 0
    output = capsys.readouterr().out
    assert "reference date 2026-11-15" in output
    assert output.count("(ok)") == len(GOLDEN.edge_cases)

    monkeypatch.setattr(ev, "_import_parser_module", lambda: fake_parser_module(shift_months=3))
    assert ev.main(["--split", "test", "--details"]) == 1
    assert "role duration:" in capsys.readouterr().out


def test_command_line_says_when_the_parser_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing() -> Any:
        raise ModuleNotFoundError("No module named 'app.services.resume_parser'")

    monkeypatch.setattr(ev, "_import_parser_module", missing)

    assert ev.main(["--split", "dev"]) == 2
    assert "cannot import app.services.resume_parser" in capsys.readouterr().err


def test_labels_with_another_schema_version_are_rejected(tmp_path: Any) -> None:
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({**LABELS, "schema_version": "golden-labels-v0"}), encoding="utf-8")

    with pytest.raises(ValueError, match="unsupported labels schema"):
        ev.load_golden_set(path)


# --------------------------------------------------------------------------
# The committed set: composition
# --------------------------------------------------------------------------


def test_reference_date_and_seed_are_recorded() -> None:
    assert GOLDEN.reference_date == datetime.date(2026, 11, 15)
    assert LABELS["seed"] == 2026


def test_set_has_the_required_size_and_split() -> None:
    by_format = {fmt: [entry for entry in LABELS["resumes"] if entry["format"] == fmt] for fmt in ("pdf", "docx")}
    by_split = {split: GOLDEN.in_split(split) for split in ("dev", "test")}

    assert len(GOLDEN.resumes) >= 24
    assert len(by_format["pdf"]) == len(by_format["docx"]) == len(GOLDEN.resumes) // 2
    assert len(by_split["dev"]) == 6 and len(by_split["test"]) >= 18
    assert len(by_split["dev"]) + len(by_split["test"]) == len(GOLDEN.resumes)
    for split in ("dev", "test"):
        formats = [resume.file.rsplit(".", 1)[1] for resume in by_split[split]]
        assert formats.count("pdf") == formats.count("docx"), split
        assert all(f"/{split}/" in resume.file for resume in by_split[split])
    assert len({resume.id for resume in GOLDEN.resumes}) == len(GOLDEN.resumes)


def test_set_covers_the_domains_and_layouts() -> None:
    assert {entry["domain"] for entry in LABELS["resumes"]} == DOMAINS
    for fmt in ("pdf", "docx"):
        layouts = {entry["layout"] for entry in LABELS["resumes"] if entry["format"] == fmt}
        assert layouts == {"single", "sidebar", "table"}, fmt
    role_counts = {len(entry["roles"]) for entry in LABELS["resumes"]}
    assert role_counts == {1, 2, 3, 4, 5, 6}


def test_year_only_roles_are_a_realistic_minority() -> None:
    roles = [role for entry in LABELS["resumes"] for role in entry["roles"]]
    year_only = sum(1 for role in roles if role["dates_shown"] == "year")

    assert 15 * len(roles) <= 100 * year_only <= 20 * len(roles), f"{year_only} of {len(roles)}"


def month_number(value: str) -> int:
    """``YYYY-MM`` as a count of months, for arithmetic."""
    year, month = value.split("-")
    return int(year) * 12 + int(month) - 1


def months_inclusive(start: str, end: str) -> int:
    return month_number(end) - month_number(start) + 1


def shows_months(period: str) -> bool:
    """Whether a printed period names months, in words or as one- or two-digit numbers."""
    return bool(MONTH_NAME.search(period)) or any(len(run) <= 2 for run in re.findall(r"\d+", period))


@pytest.mark.parametrize("entry", LABELS["resumes"], ids=lambda entry: entry["id"])
def test_role_labels_are_consistent(entry: dict[str, Any]) -> None:
    reference = f"{GOLDEN.reference_date:%Y-%m}"
    assert entry["roles"]
    for role in entry["roles"]:
        assert role["ongoing"] is (role["end"] is None)
        assert role["duration_months"] == months_inclusive(role["start"], role["end"] or reference), role["title"]
        assert role["duration_months"] >= 1
        assert shows_months(role["date_text"]) is (role["dates_shown"] == "month"), role["date_text"]
    # Most recent first: ongoing roles, then by end, then by start, latest first.
    order = [
        (not role["ongoing"], -month_number(role["end"] or reference), -month_number(role["start"]))
        for role in entry["roles"]
    ]
    assert order == sorted(order)


def test_inclusive_month_counting() -> None:
    assert months_inclusive("2020-01", "2020-03") == 3
    assert months_inclusive("2020-01", "2020-12") == 12
    assert months_inclusive("2019-11", "2020-02") == 4


@pytest.mark.parametrize("entry", LABELS["resumes"], ids=lambda entry: entry["id"])
def test_people_are_synthetic_and_fully_labelled(entry: dict[str, Any]) -> None:
    personal = entry["personal_data"]

    assert personal["names"] and personal["emails"] and personal["phones"]
    assert all(address.endswith(labels.EMAIL_DOMAINS) for address in personal["emails"])
    for number in personal["phones"]:
        digits = "".join(ch for ch in number if ch.isdigit())
        assert any(mark in digits for mark in labels.FICTIONAL_PHONE_MARKS), number
    assert entry["hard_skills"] == sorted(entry["hard_skills"], key=lambda name: (name.casefold(), name))
    assert set(entry["skill_mentions"]) == set(entry["hard_skills"])
    assert all(entry["skill_mentions"][name] for name in entry["hard_skills"])


def protected_kinds(resume: ev.ResumeLabel) -> set[str]:
    return {item.kind for item in resume.planted if item.category == "protected"}


def test_two_resumes_are_saturated_with_protected_characteristics() -> None:
    saturated = [resume for resume in GOLDEN.resumes if len(protected_kinds(resume)) >= 5]

    assert {resume.file.rsplit(".", 1)[1] for resume in saturated} == {"pdf", "docx"}
    planted = {kind for resume in GOLDEN.resumes for kind in protected_kinds(resume)}
    assert {"age", "gender", "marital_status", "nationality"} <= planted


def test_edge_cases_cover_what_the_ticket_lists() -> None:
    by_id = {case.id: case for case in GOLDEN.edge_cases}

    assert [edge_cases.UNREADABLE_DOCUMENT] * 5 == [by_id[case_id].expected_error for case_id in HAND_WRITTEN_CASES]
    assert [by_id[case_id].expected_error for case_id in ("e06", "e07")] == [edge_cases.PARSING_FAILED] * 2
    assert {case.mime_type for case in GOLDEN.edge_cases} == set(labels.MIME_TYPES.values())
    assert len(GOLDEN.read(by_id["e01"])) == len(GOLDEN.read(by_id["e02"])) == 0


# --------------------------------------------------------------------------
# The committed set: files
# --------------------------------------------------------------------------


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_manifest_lists_exactly_the_documents_of_the_labels() -> None:
    labelled = {entry["file"] for entry in LABELS["resumes"]} | {entry["file"] for entry in LABELS["edge_cases"]}
    on_disk = {
        path.relative_to(GOLDEN_DIR).as_posix() for path in (GOLDEN_DIR / "resumes").rglob("*") if path.is_file()
    }

    assert set(MANIFEST["documents"]) == labelled == on_disk


@pytest.mark.parametrize("path", sorted(MANIFEST["documents"]))
def test_committed_document_has_the_recorded_checksum(path: str) -> None:
    data = (GOLDEN_DIR / path).read_bytes()

    assert len(data) == MANIFEST["documents"][path]["bytes"]
    assert sha256(data) == MANIFEST["documents"][path]["sha256"]


def test_committed_binaries_stay_small() -> None:
    sizes = {path: entry["bytes"] for path, entry in MANIFEST["documents"].items()}

    assert max(sizes.values()) <= MAX_DOCUMENT_BYTES, max(sizes, key=sizes.get)
    assert sum(sizes.values()) <= MAX_TOTAL_BYTES


def test_labels_file_is_what_the_specifications_produce() -> None:
    """Needs no rendering library: labels come from the specifications alone."""
    committed = (GOLDEN_DIR / generate.LABELS_FILE).read_bytes()

    assert generate.serialize(generate.build_labels()) == committed.replace(b"\r\n", b"\n")


def composed(spec: Any) -> tuple[Any, Any, dict[str, Any]]:
    document = layouts.compose(spec)
    return spec, document, labels.build_label(spec, document)


def test_specification_checks_notice_unlabelled_skills() -> None:
    """A phrase that is a labelled skill in one resume may not be plain text in another."""
    sound = [composed(spec) for spec in corpus.RESUMES if spec.id in ("r01", "r26")]
    assert labels.check_vocabulary(sound) == []

    careless = dataclasses.replace(sound[1][0], summary="Comfortable with Docker; I excel at fixing things in python.")
    problems = labels.check_vocabulary([sound[0], composed(careless)])

    assert problems == [
        "r26: 'docker' is printed but 'Docker' is not labelled",
        "r26: 'python' is printed but 'Python' is not labelled",
    ]


def test_specification_checks_notice_unmarked_and_colliding_personal_data() -> None:
    spec = next(spec for spec in corpus.RESUMES if spec.id == "r02")
    assert labels.check_resume(*composed(spec)) == []

    careless = dataclasses.replace(
        spec,
        summary="Ask Marisol on 0161 496 0199 or at marisol@example.net; see also example.com/marisol.",
    )
    problems = "\n".join(labels.check_resume(*composed(careless)))

    assert "names 'Marisol' also occurs in ordinary text" in problems
    assert "unmarked phone-like text" in problems
    assert "unmarked email-like text: 'marisol@example.net'" in problems
    assert "unmarked link-like text: 'example.com'" in problems


@pytest.mark.parametrize("case_id", HAND_WRITTEN_CASES)
def test_hand_written_edge_case_is_reproduced_byte_for_byte(case_id: str) -> None:
    case = next(case for case in edge_cases.CASES if case.id == case_id)

    assert case.build() == (GOLDEN_DIR / case.file).read_bytes()


def test_generator_reproduces_the_committed_documents() -> None:
    """Byte for byte in the environment recorded in the manifest, by extracted text in any other.

    The build renders everything again and reads each file back against its labels.
    """
    pytest.importorskip("reportlab")
    pytest.importorskip("docx")
    pytest.importorskip("pypdf")
    fresh_build = generate.build()
    same_environment = generate.build_environment() == MANIFEST["rendered_with"]
    assert set(fresh_build.documents) == set(MANIFEST["documents"])
    for path, data in fresh_build.documents.items():
        committed = (GOLDEN_DIR / path).read_bytes()
        if data == committed:
            continue
        assert not same_environment, f"{path} is not reproduced in the environment it was rendered in"
        fmt = path.rsplit(".", 1)[1]
        assert reading.visible_text(data, fmt) == reading.visible_text(committed, fmt), path


@pytest.mark.parametrize("resume_id", ["r01", "r04", "r06", "r07"])
def test_rendering_twice_gives_identical_bytes(resume_id: str) -> None:
    """A two-page PDF, a PDF with a sidebar, a DOCX with tables and one with a sidebar."""
    pytest.importorskip("reportlab")
    pytest.importorskip("docx")
    spec = next(spec for spec in corpus.RESUMES if spec.id == resume_id)

    first = generate.render(spec, layouts.compose(spec))
    second = generate.render(spec, layouts.compose(spec))

    assert first == second
    assert len(first) > 5000


@pytest.mark.parametrize("entry", LABELS["resumes"], ids=lambda entry: entry["id"])
def test_committed_resume_says_what_its_labels_claim(entry: dict[str, Any]) -> None:
    """Skills, titles, periods and planted items, read back with pypdf / python-docx."""
    pytest.importorskip("pypdf")
    pytest.importorskip("docx")
    data = (GOLDEN_DIR / entry["file"]).read_bytes()

    assert labels.check_rendered(entry, data) == []
    text = " ".join(reading.visible_text(data, entry["format"]).split())
    for name in entry["hard_skills"]:
        assert any(" ".join(form.split()) in text for form in entry["skill_mentions"][name]), name
    for role in entry["roles"]:
        assert role["title"] in text and " ".join(role["date_text"].split()) in text, role["title"]


def test_check_against_labels_notices_a_wrong_label() -> None:
    """The read-back check must be able to fail."""
    pytest.importorskip("pypdf")
    entry = json.loads(json.dumps(RESUME_LABELS["r01"]))
    data = (GOLDEN_DIR / entry["file"]).read_bytes()
    entry["skill_mentions"]["COBOL"] = ["COBOL"]
    entry["roles"][0]["date_text"] = "Apr 2021 – Present"
    entry["personal_data"]["emails"].append("somebody.else@example.com")

    problems = labels.check_rendered(entry, data)

    assert len(problems) == 3
    assert any("COBOL" in problem for problem in problems)
    assert any("Apr 2021" in problem for problem in problems)
    assert any("somebody.else@example.com" in problem for problem in problems)


def test_scan_has_a_picture_and_no_text_layer() -> None:
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(io.BytesIO((GOLDEN_DIR / "resumes/edge/e03_scan_image_only.pdf").read_bytes()))

    assert len(reader.pages) == 1
    assert reader.pages[0].extract_text().strip() == ""
    assert "/Font" not in reader.pages[0]["/Resources"]
    image = reader.pages[0]["/Resources"]["/XObject"]["/Im0"]
    assert (image["/Subtype"], image["/Width"], image["/Height"]) == ("/Image", 1240, 1754)
    pixels = image.get_data()
    assert len(pixels) == 155 * 1754  # one bit per pixel, rows padded to whole bytes
    assert 0.01 < sum(byte != 0xFF for byte in pixels) / len(pixels) < 0.2  # mostly paper, some ink


def test_damaged_files_cannot_be_opened() -> None:
    pypdf = pytest.importorskip("pypdf")
    with pytest.raises(pypdf.errors.PyPdfError):
        pypdf.PdfReader(io.BytesIO((GOLDEN_DIR / "resumes/edge/e04_corrupt.pdf").read_bytes())).pages[0].extract_text()
    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO((GOLDEN_DIR / "resumes/edge/e05_corrupt.docx").read_bytes()))


@pytest.mark.parametrize(
    ("path", "phrase"),
    [
        ("resumes/edge/e06_not_a_resume_invoice.pdf", "Invoice number"),
        ("resumes/edge/e07_not_a_resume_minutes.docx", "Minutes of the committee meeting"),
    ],
)
def test_documents_that_are_not_resumes_are_readable(path: str, phrase: str) -> None:
    pytest.importorskip("pypdf")
    pytest.importorskip("docx")
    text = reading.visible_text((GOLDEN_DIR / path).read_bytes(), path.rsplit(".", 1)[1])

    assert phrase in text and len(text) > 500


def test_oversized_documents_exceed_the_upload_limit_and_keep_their_content() -> None:
    pypdf = pytest.importorskip("pypdf")
    pytest.importorskip("docx")
    original = GOLDEN.read(next(resume for resume in GOLDEN.in_split("dev") if resume.file.endswith(".docx")))

    padded = edge_cases.oversized_docx(original)
    scan = edge_cases.oversized_scan_pdf()

    assert len(original) < edge_cases.UPLOAD_LIMIT_BYTES < len(padded)
    assert reading.docx_text(padded) == reading.docx_text(original)
    assert len(scan) > edge_cases.UPLOAD_LIMIT_BYTES
    assert pypdf.PdfReader(io.BytesIO(scan)).pages[0].extract_text().strip() == ""
