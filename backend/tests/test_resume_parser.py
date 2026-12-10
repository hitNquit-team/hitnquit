"""The public interface of the resume parser, end to end on PDF and DOCX files built in memory."""
from __future__ import annotations

import datetime
import json
import time

import pytest

import app.services.resume_parser as resume_parser
from app.schemas.profile import ParsedProfileV1
from app.services.resume_parser import (
    MIME_DOCX,
    MIME_PDF,
    ParsedResume,
    ParsingFailedError,
    ResumeParser,
    ResumeParsingError,
    RuleBasedResumeParser,
    UnreadableDocumentError,
    canonical_skill,
    rule_based,
)
from tests import resume_fixtures as fixtures

REFERENCE = datetime.date.fromisoformat(fixtures.REFERENCE_DATE_ISO)
HEADER = "Marisol Vandersteen – Curriculum Vitae"
FOOTER = "tel. +380 44 555 01 42 · marisol.vandersteen@example.com"

EXPECTED_SKILLS = [
    "A/B Testing", "Apache Airflow", "Git", "Microsoft Excel", "Pandas", "Pivot Tables", "Power BI", "Python", "R",
    "SQL", "Tableau", "VLOOKUP",
]
EXPECTED_ROLES = [("Senior Data Analyst", 54, True), ("Data Analyst", 34, False), ("Junior Analyst", 24, False)]

# Nothing of this may survive, neither in the profile nor in the sanitized text.
PERSONAL_FRAGMENTS = (
    "marisol", "vandersteen", "example.com", "example.org", "5550142", "555 01 42", "larkspur", "bt7", "1nn",
    "linkedin", "@marisolv", "1988", "12 march", "female", "married", "dutch", "ellingham", "tobias", "79460321",
    "7946 0321",
)


@pytest.fixture(scope="module")
def parser() -> RuleBasedResumeParser:
    return RuleBasedResumeParser(reference_date=REFERENCE)


@pytest.fixture(scope="module")
def pdf_resume() -> bytes:
    lines = fixtures.RESUME_LINES
    return fixtures.build_pdf([lines[:27], lines[27:]])


@pytest.fixture(scope="module")
def docx_resume() -> bytes:
    return fixtures.docx_from_lines(fixtures.RESUME_LINES)


@pytest.fixture(scope="module")
def table_resume() -> bytes:
    return fixtures.build_docx(fixtures.TABLE_RESUME_BLOCKS, header=HEADER, footer=FOOTER)


def _all_text(result: ParsedResume) -> str:
    return (result.profile.model_dump_json() + "\n" + result.sanitized_text).lower()


def _digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())


def test_package_exports_exactly_the_agreed_names() -> None:
    assert sorted(resume_parser.__all__) == sorted([
        "MIME_DOCX", "MIME_PDF", "ParsedResume", "ParsingFailedError", "ResumeParser", "ResumeParsingError",
        "RuleBasedResumeParser", "UnreadableDocumentError", "canonical_skill",
    ])
    assert MIME_PDF == "application/pdf"
    assert MIME_DOCX == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert UnreadableDocumentError.code == "UNREADABLE_DOCUMENT"
    assert ParsingFailedError.code == "PARSING_FAILED"
    assert issubclass(UnreadableDocumentError, ResumeParsingError)
    assert issubclass(ParsingFailedError, ResumeParsingError)
    assert isinstance(ResumeParsingError.code, str)


def test_rule_based_parser_fits_the_interface(parser: RuleBasedResumeParser) -> None:
    typed: ResumeParser = parser

    assert typed.parser_version == "local-rules-v1"
    assert RuleBasedResumeParser.parser_version == "local-rules-v1"
    assert RuleBasedResumeParser().parser_version == "local-rules-v1"


@pytest.mark.parametrize("kind", ["pdf", "docx"])
def test_resume_becomes_a_profile(kind: str, parser: RuleBasedResumeParser, request: pytest.FixtureRequest) -> None:
    content = request.getfixturevalue(f"{kind}_resume")

    result = parser.parse(content, mime_type=MIME_PDF if kind == "pdf" else MIME_DOCX)
    profile = result.profile

    assert isinstance(result, ParsedResume) and isinstance(profile, ParsedProfileV1)
    assert profile.schema_version == "parsed-profile-v1"
    assert profile.parser_version == "local-rules-v1"
    assert profile.headline == "Senior Data Analyst"
    assert profile.hard_skills == EXPECTED_SKILLS
    assert [(role.title, role.duration_months, role.is_current) for role in profile.roles] == EXPECTED_ROLES
    # Jul 2016 - Jun 2018 and Mar 2018 - Dec 2020 share four months; then Jan 2021 - Jun 2025.
    assert profile.total_experience_months == 108
    assert [(entry.level, entry.field) for entry in profile.education] == [
        ("master", "Statistics"), ("bachelor", "Mathematics"),
    ]
    assert {skill.skill for skill in profile.soft_skills} == {"Mentoring", "Presentation Skills"}


@pytest.mark.parametrize("kind", ["pdf", "docx", "table"])
def test_nothing_personal_or_protected_survives(
    kind: str, parser: RuleBasedResumeParser, request: pytest.FixtureRequest
) -> None:
    content = request.getfixturevalue(f"{kind}_resume")

    result = parser.parse(content, mime_type=MIME_PDF if kind == "pdf" else MIME_DOCX)

    text = _all_text(result)
    for fragment in PERSONAL_FRAGMENTS:
        assert fragment not in text, fragment
    assert fixtures.PERSON["phone_digits"] not in _digits(result.sanitized_text)
    assert "[NAME]" in result.sanitized_text and "[EMAIL]" in result.sanitized_text
    assert "[PHONE]" in result.sanitized_text and "[ADDRESS]" in result.sanitized_text
    assert "[" not in result.profile.model_dump_json().replace('"roles":[', "").replace('":[', "")


def test_soft_skill_evidence_is_quoted_from_the_sanitized_text(
    parser: RuleBasedResumeParser, docx_resume: bytes
) -> None:
    result = parser.parse(docx_resume, mime_type=MIME_DOCX)

    assert result.profile.soft_skills
    for skill in result.profile.soft_skills:
        assert skill.evidence in result.sanitized_text
        assert len(skill.evidence) <= 500
        assert canonical_skill(skill.skill) == skill.skill


def test_table_based_docx_with_header_and_footer(parser: RuleBasedResumeParser, table_resume: bytes) -> None:
    result = parser.parse(table_resume, mime_type=MIME_DOCX)
    profile = result.profile

    assert profile.headline == "Finance Manager"
    assert [(role.title, role.duration_months, role.is_current) for role in profile.roles] == [
        ("Finance Manager", 54, True),
        ("Senior Accountant", 40, False),
        ("Junior Accountant", 24, False),
    ]
    assert profile.total_experience_months == 118
    assert profile.hard_skills == [
        "Account Reconciliation", "Budgeting", "Financial Reporting", "IFRS", "Microsoft Excel", "Month-End Close",
        "Pivot Tables", "Power BI", "SAP", "VLOOKUP",
    ]
    assert [(entry.level, entry.field) for entry in profile.education] == [("master", "Accounting and Finance")]
    assert result.sanitized_text.split("\n")[0] == "[NAME] – Curriculum Vitae"


def test_hard_skills_are_canonical_unique_and_sorted(parser: RuleBasedResumeParser, pdf_resume: bytes) -> None:
    skills = parser.parse(pdf_resume, mime_type=MIME_PDF).profile.hard_skills

    assert skills == sorted(set(skills), key=lambda name: (name.casefold(), name))
    assert all(canonical_skill(name) == name for name in skills)


@pytest.mark.parametrize("kind", ["pdf", "docx", "table"])
def test_parsing_is_deterministic(kind: str, request: pytest.FixtureRequest) -> None:
    content = request.getfixturevalue(f"{kind}_resume")
    mime_type = MIME_PDF if kind == "pdf" else MIME_DOCX

    first = RuleBasedResumeParser(reference_date=REFERENCE).parse(content, mime_type=mime_type)
    second = RuleBasedResumeParser(reference_date=REFERENCE).parse(content, mime_type=mime_type)

    assert first.profile.model_dump_json() == second.profile.model_dump_json()
    assert json.dumps(first.profile.model_dump(mode="json"), sort_keys=True) == json.dumps(
        second.profile.model_dump(mode="json"), sort_keys=True
    )
    assert first.sanitized_text == second.sanitized_text


def test_ongoing_role_is_measured_up_to_the_reference_date(docx_resume: bytes) -> None:
    earlier = RuleBasedResumeParser(reference_date=datetime.date(2024, 6, 30)).parse(docx_resume, mime_type=MIME_DOCX)
    later = RuleBasedResumeParser(reference_date=datetime.date(2025, 6, 1)).parse(docx_resume, mime_type=MIME_DOCX)

    assert earlier.profile.roles[0].duration_months == 42
    assert later.profile.roles[0].duration_months == 54
    assert later.profile.total_experience_months - earlier.profile.total_experience_months == 12  # type: ignore[operator]
    assert [role.duration_months for role in earlier.profile.roles[1:]] == [34, 24]


def test_reference_date_defaults_to_today(docx_resume: bytes) -> None:
    today = datetime.datetime.now(datetime.timezone.utc).date()

    default = RuleBasedResumeParser().parse(docx_resume, mime_type=MIME_DOCX)
    explicit = RuleBasedResumeParser(reference_date=today).parse(docx_resume, mime_type=MIME_DOCX)

    assert default.profile.roles[0].is_current
    # A run across midnight UTC may differ by one month; never by more.
    assert abs(default.profile.roles[0].duration_months - explicit.profile.roles[0].duration_months) <= 1  # type: ignore[operator]


def test_overlapping_roles_are_counted_once_in_the_total(parser: RuleBasedResumeParser) -> None:
    content = fixtures.docx_from_lines([
        "Experience",
        "Consultant | Jan 2020 - Dec 2021",
        "- Advised retail clients on pricing.",
        "Lecturer | Jul 2021 - Jun 2022",
        "- Taught statistics to first-year students.",
        "Analyst | Jan 2015 - Dec 2015",
        "Skills",
        "SQL, Python",
    ])

    profile = parser.parse(content, mime_type=MIME_DOCX).profile

    assert [(role.title, role.duration_months) for role in profile.roles] == [
        ("Lecturer", 12), ("Consultant", 24), ("Analyst", 12),
    ]
    assert profile.total_experience_months == 42
    assert profile.headline == "Lecturer"


def test_headline_falls_back_to_a_stated_target_position(parser: RuleBasedResumeParser) -> None:
    content = fixtures.docx_from_lines([
        "Jane Roe",
        "Target position: Junior Data Analyst",
        "Education",
        "BSc Mathematics, Harbour City University",
        "Skills",
        "SQL, Python, Excel",
    ])

    profile = parser.parse(content, mime_type=MIME_DOCX).profile

    assert profile.headline == "Junior Data Analyst"
    assert profile.roles == [] and profile.total_experience_months is None
    assert profile.hard_skills == ["Microsoft Excel", "Python", "SQL"]


@pytest.mark.parametrize("kind", ["pdf", "docx"])
def test_document_that_is_not_a_resume_fails_parsing(kind: str, parser: RuleBasedResumeParser) -> None:
    lines = fixtures.NOT_A_RESUME_LINES
    content = fixtures.build_pdf([lines]) if kind == "pdf" else fixtures.docx_from_lines(lines)

    with pytest.raises(ParsingFailedError) as caught:
        parser.parse(content, mime_type=MIME_PDF if kind == "pdf" else MIME_DOCX)

    assert caught.value.code == "PARSING_FAILED"
    assert "allotment" not in str(caught.value)


@pytest.mark.parametrize(
    ("content", "mime_type"),
    [
        (b"", MIME_PDF),
        (b"", MIME_DOCX),
        (fixtures.build_image_only_pdf(), MIME_PDF),
        (fixtures.build_encrypted_pdf([fixtures.RESUME_LINES]), MIME_PDF),
        (b"%PDF-1.7\n" + b"\x00\x01\x02 corrupt" * 100, MIME_PDF),
        (fixtures.docx_from_lines(fixtures.RESUME_LINES)[:5000], MIME_DOCX),
    ],
    ids=["empty-pdf", "empty-docx", "image-only", "encrypted", "corrupt-pdf", "corrupt-docx"],
)
def test_unreadable_documents(content: bytes, mime_type: str, parser: RuleBasedResumeParser) -> None:
    with pytest.raises(UnreadableDocumentError) as caught:
        parser.parse(content, mime_type=mime_type)

    assert caught.value.code == "UNREADABLE_DOCUMENT"


def test_unsupported_mime_type_fails_parsing(parser: RuleBasedResumeParser, docx_resume: bytes) -> None:
    with pytest.raises(ParsingFailedError):
        parser.parse(docx_resume, mime_type="application/rtf")


def test_internal_fault_surfaces_without_resume_text(
    parser: RuleBasedResumeParser, docx_resume: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(text: str) -> None:
        raise ValueError(f"cannot handle: {text[:200]}")

    monkeypatch.setattr(rule_based, "sanitize", explode)

    with pytest.raises(ParsingFailedError) as caught:
        parser.parse(docx_resume, mime_type=MIME_DOCX)

    assert str(caught.value) == "the resume could not be analysed (ValueError)"
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_long_resume_is_parsed_in_linear_time(parser: RuleBasedResumeParser) -> None:
    lines = list(fixtures.RESUME_LINES[:15])
    for index in range(40):
        year = 1975 + index
        lines += [
            f"Data Analyst, Employer Number {index}",
            f"Jan {year} - Dec {year}",
            *[f"- Built report {index}-{item} in SQL and Tableau for the sales team." for item in range(15)],
        ]
    content = fixtures.docx_from_lines(lines)
    started = time.perf_counter()

    profile = parser.parse(content, mime_type=MIME_DOCX).profile

    assert len(profile.roles) == 40
    assert profile.total_experience_months == 40 * 12
    assert time.perf_counter() - started < 10
