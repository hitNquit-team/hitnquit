"""The resume parser measured against the golden set (Epic 2, Ticket 7).

Runs the real ``RuleBasedResumeParser`` over every golden resume and asserts
the Epic 2 KPIs, then feeds it the documents it must refuse. The whole module
is skipped while the parser package does not exist; it must not be skipped
for any other reason.

To see the numbers behind a failure, from ``backend``::

    python -m tests.golden.evaluation --split all --details
"""
from __future__ import annotations

import datetime
from typing import Any

import pytest

resume_parser = pytest.importorskip(
    "app.services.resume_parser",
    reason="the resume parser (app.services.resume_parser, Epic 2 Ticket 4) is not in this checkout",
)

from app.schemas.profile import PARSED_PROFILE_SCHEMA_VERSION, ParsedProfileV1  # noqa: E402
from tests.golden import edge_cases  # noqa: E402
from tests.golden import evaluation as ev  # noqa: E402

GOLDEN = ev.load_golden_set()
ERROR_CLASSES = {
    edge_cases.UNREADABLE_DOCUMENT: "UnreadableDocumentError",
    edge_cases.PARSING_FAILED: "ParsingFailedError",
}
SATURATED_KINDS = 5


def new_parser(reference_date: datetime.date = GOLDEN.reference_date) -> Any:
    return resume_parser.RuleBasedResumeParser(reference_date=reference_date)


@pytest.fixture(scope="module")
def parser() -> Any:
    return new_parser()


@pytest.fixture(scope="module")
def result(parser: Any) -> ev.SplitResult:
    """One run over the whole set, dev and test split together."""
    return ev.evaluate_split(parser, GOLDEN, split=None, canonical_skill=resume_parser.canonical_skill)


@pytest.fixture(scope="module")
def parsed(parser: Any) -> dict[str, Any]:
    """What the parser returns for each resume it accepts, by resume id."""
    accepted = {}
    for resume in GOLDEN.resumes:
        try:
            accepted[resume.id] = parser.parse(GOLDEN.read(resume), mime_type=resume.mime_type)
        except resume_parser.ResumeParsingError:
            continue
    return accepted


def report(result: ev.SplitResult) -> str:
    by_split = [
        ev.SplitResult(split=split, resumes=tuple(r for r in result.resumes if r.label.split == split))
        for split in ("dev", "test")
    ]
    lines = [ev.format_report(result, details=True), ""]
    for part in by_split:
        lines.append(
            f"{part.split}: F1 {part.skills.f1:.3f}, durations {part.roles_within_tolerance}/{part.roles_total} "
            f"({part.duration_share:.1%}), leaks in stored profiles {part.stored_leak_count}, "
            f"anywhere {part.leak_count}"
        )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Contract
# --------------------------------------------------------------------------


def test_contract_names_and_error_codes() -> None:
    assert resume_parser.MIME_PDF == "application/pdf"
    assert resume_parser.MIME_DOCX == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert issubclass(resume_parser.UnreadableDocumentError, resume_parser.ResumeParsingError)
    assert issubclass(resume_parser.ParsingFailedError, resume_parser.ResumeParsingError)
    assert resume_parser.UnreadableDocumentError.code == edge_cases.UNREADABLE_DOCUMENT
    assert resume_parser.ParsingFailedError.code == edge_cases.PARSING_FAILED
    assert isinstance(new_parser().parser_version, str) and new_parser().parser_version


def test_canonical_skill_is_idempotent_and_rejects_nonsense() -> None:
    assert resume_parser.canonical_skill("zzz not a skill qqq") is None
    known = resume_parser.canonical_skill("Python")
    assert known is not None
    assert resume_parser.canonical_skill(known) == known


# --------------------------------------------------------------------------
# KPIs over the whole set
# --------------------------------------------------------------------------


def test_every_golden_resume_is_parsed(result: ev.SplitResult) -> None:
    assert len(result.resumes) == len(GOLDEN.resumes)
    assert result.errors == (), report(result)


def test_hard_skill_f1_meets_the_kpi(result: ev.SplitResult) -> None:
    assert result.skills.f1 >= ev.HARD_SKILL_F1_TARGET, report(result)


def test_role_durations_meet_the_kpi(result: ev.SplitResult) -> None:
    assert result.duration_share >= ev.DURATION_SHARE_TARGET, report(result)


def test_no_personal_data_or_protected_characteristic_survives(result: ev.SplitResult) -> None:
    """The privacy KPI is about what is stored: the profile (parsed_skills, the source of profile_text).

    The masked text is a by-product that nothing stores. On the held-out
    resumes the rules still leave names in it (docs/EPIC2_RESULTS.md), so it
    is reported by the evaluation and not asserted here.
    """
    leaks = [
        f"{resume.label.id}: {leak.item.kind} {leak.item.text!r} in {leak.where}"
        for resume in result.resumes
        for leak in resume.leaks
        if leak.where == ev.STORED_OUTPUT
    ]

    assert leaks == [], report(result)


def test_resumes_saturated_with_personal_data_are_clean(result: ev.SplitResult) -> None:
    """The masking edge case of the ticket: resumes that state five or more protected characteristics."""
    saturated = [
        resume
        for resume in result.resumes
        if len({item.kind for item in resume.label.planted if item.category == "protected"}) >= SATURATED_KINDS
    ]

    assert len(saturated) >= 2
    for resume in saturated:
        assert resume.error is None, resume.label.id
        stored = [leak for leak in resume.leaks if leak.where == ev.STORED_OUTPUT]
        assert [f"{leak.item.kind} {leak.item.text!r}" for leak in stored] == [], resume.label.id


# --------------------------------------------------------------------------
# Shape of what the parser returns
# --------------------------------------------------------------------------


def test_profiles_follow_the_schema(parser: Any, parsed: dict[str, Any]) -> None:
    assert parsed
    for resume_id, document in parsed.items():
        profile = document.profile
        assert isinstance(profile, ParsedProfileV1), resume_id
        assert profile.schema_version == PARSED_PROFILE_SCHEMA_VERSION
        assert profile.parser_version == parser.parser_version
        assert isinstance(document.sanitized_text, str) and document.sanitized_text.strip(), resume_id


def test_hard_skills_are_canonical_unique_and_sorted(parsed: dict[str, Any]) -> None:
    for resume_id, document in parsed.items():
        skills = document.profile.hard_skills
        assert len(set(skills)) == len(skills), resume_id
        assert [resume_parser.canonical_skill(name) for name in skills] == skills, resume_id
        # "Alphabetical" does not say how capitals sort; either reading is accepted.
        assert skills in (sorted(skills), sorted(skills, key=str.casefold)), resume_id


def test_parsing_is_deterministic(parser: Any, parsed: dict[str, Any]) -> None:
    for resume in GOLDEN.resumes:
        if resume.id not in parsed:
            continue
        again = new_parser().parse(GOLDEN.read(resume), mime_type=resume.mime_type)
        assert again.profile == parsed[resume.id].profile, resume.id
        assert again.sanitized_text == parsed[resume.id].sanitized_text, resume.id


def test_an_ongoing_role_is_measured_to_the_reference_date() -> None:
    """A year later every ongoing role is twelve months longer and every finished role is unchanged."""
    label = next(resume for resume in GOLDEN.in_split("dev") if resume.id == "r01")
    content = GOLDEN.read(label)
    later_date = GOLDEN.reference_date.replace(year=GOLDEN.reference_date.year + 1)

    now, _ = ev.score_roles(
        label.roles, ev.profile_as_dict(new_parser().parse(content, mime_type=label.mime_type).profile)["roles"]
    )
    later, _ = ev.score_roles(
        label.roles,
        ev.profile_as_dict(new_parser(later_date).parse(content, mime_type=label.mime_type).profile)["roles"],
    )

    compared = [
        (before, after)
        for before, after in zip(now, later, strict=True)
        if before.predicted_months is not None and after.predicted_months is not None
    ]
    assert any(before.expected_ongoing for before, _ in compared), "the ongoing role was not found"
    assert any(not before.expected_ongoing for before, _ in compared), "no finished role was found"
    for before, after in compared:
        assert after.predicted_months - before.predicted_months == (12 if before.expected_ongoing else 0), before.title


# --------------------------------------------------------------------------
# Documents the parser must refuse
# --------------------------------------------------------------------------


@pytest.mark.parametrize("case", GOLDEN.edge_cases, ids=lambda case: f"{case.id}-{case.file.rsplit('/', 1)[-1]}")
def test_edge_case_is_refused_with_the_expected_code(parser: Any, case: ev.EdgeCase) -> None:
    with pytest.raises(resume_parser.ResumeParsingError) as caught:
        parser.parse(GOLDEN.read(case), mime_type=case.mime_type)

    assert caught.value.code == case.expected_error, case.description
    assert isinstance(caught.value, getattr(resume_parser, ERROR_CLASSES[case.expected_error]))


def test_edge_cases_cover_both_error_codes() -> None:
    assert {case.expected_error for case in GOLDEN.edge_cases} == set(ERROR_CLASSES)
    assert len(GOLDEN.edge_cases) >= 6


def test_scan_over_the_upload_limit_is_unreadable(parser: Any) -> None:
    """A file over the 5 MB limit, built here and never committed: still a scan without text."""
    content = edge_cases.oversized_scan_pdf()
    assert len(content) > edge_cases.UPLOAD_LIMIT_BYTES

    with pytest.raises(resume_parser.UnreadableDocumentError):
        parser.parse(content, mime_type=resume_parser.MIME_PDF)


def test_resume_over_the_upload_limit_is_parsed_as_usual_or_refused(parser: Any, parsed: dict[str, Any]) -> None:
    """Size alone must not change what is read.

    The upload endpoint enforces the limit; the parser contract does not say
    whether the parser does too. Either answer is accepted - the same profile
    as for the original file, or a refusal with a contract error - but not a
    different profile and not any other exception.
    """
    label = next(resume for resume in GOLDEN.in_split("dev") if resume.file.endswith(".docx"))
    content = edge_cases.oversized_docx(GOLDEN.read(label))
    assert len(content) > edge_cases.UPLOAD_LIMIT_BYTES

    try:
        document = parser.parse(content, mime_type=label.mime_type)
    except resume_parser.ResumeParsingError as refused:
        assert refused.code in ERROR_CLASSES
    else:
        assert document.profile == parsed[label.id].profile
        assert document.sanitized_text == parsed[label.id].sanitized_text
