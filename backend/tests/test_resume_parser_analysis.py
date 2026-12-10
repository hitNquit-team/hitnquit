"""Reading of sanitized text: periods, sections, roles, hard and soft skills, education."""
from __future__ import annotations

import datetime

import pytest

from app.services.resume_parser import canonical_skill
from app.services.resume_parser.dates import find_periods, measure, stated_duration_months, union_months
from app.services.resume_parser.education import extract_education
from app.services.resume_parser.roles import extract_roles, most_recent_first, role_header_lines
from app.services.resume_parser.sections import split_sections
from app.services.resume_parser.skills import extract_hard_skills, get_skill_dictionary
from app.services.resume_parser.soft_skills import MAX_EVIDENCE_CHARS, extract_soft_skills

REFERENCE = datetime.date(2025, 6, 15)


def _months(text: str) -> list[tuple[int, bool] | None]:
    measured = [measure(period, REFERENCE) for period in find_periods(text)]
    return [(item.months, item.is_current) if item is not None else None for item in measured]


def _roles(text: str) -> list[tuple[str, int | None, bool]]:
    found = most_recent_first(extract_roles(split_sections(text), REFERENCE))
    return [(role.title, role.duration_months, role.is_current) for role in found]


def _hard_skills(text: str) -> list[str]:
    sections = split_sections(text)
    title_lines, nearby_lines = role_header_lines(sections, extract_roles(sections, REFERENCE))
    return extract_hard_skills(sections, title_lines=title_lines, nearby_lines=nearby_lines)


def _education(line: str) -> list[tuple[str, str | None]]:
    return [(entry.level, entry.field) for entry in extract_education(split_sections("Education\n" + line))]


# --- periods ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Jan 2020 – Mar 2022", (27, False)),
        ("January 2020 - Present", (66, True)),
        ("01/2020 – 03/2022", (27, False)),
        ("2020-01 — 2022-03", (27, False)),
        ("Mar 2020 to date", (64, True)),
        ("Since March 2021", (52, True)),
        ("June 2020 to August 2021", (15, False)),
        ("Sept. 2019 – Feb. 2020", (6, False)),
        ("03.2020 - 05.2021", (15, False)),
        ("Jan '20 - Mar '22", (27, False)),
        ("1/2020-3/2022", (27, False)),
        ("Jan 2020 - now", (66, True)),
        ("May 2019 until today", (74, True)),
        ("Jun - Aug 2013", (3, False)),
        ("Nov – Feb 2014", (4, False)),
    ],
)
def test_month_precise_periods_are_counted_inclusively(text: str, expected: tuple[int, bool]) -> None:
    assert _months(text) == [expected]


@pytest.mark.parametrize(
    ("text", "months"),
    [("Jan 2020 - Jan 2020", 1), ("Jan 2020 - Mar 2020", 3), ("Jan 2020 - Dec 2020", 12), ("Dec 2019 - Jan 2020", 2)],
)
def test_both_end_months_count(text: str, months: int) -> None:
    assert _months(text) == [(months, False)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2019 – 2021", (24, False)),
        ("from 2018 to 2020", (24, False)),
        ("2020 - 2020", (12, False)),
        ("2020", (12, False)),
        ("2018-19", (12, False)),
        ("since 2021", (48, True)),
        ("2020 – Present", (60, True)),
        ("2019 - Mar 2021", (21, False)),
        ("Mar 2019 - 2021", (28, False)),
    ],
)
def test_year_only_periods_follow_the_documented_convention(text: str, expected: tuple[int, bool]) -> None:
    assert _months(text) == [expected]


@pytest.mark.parametrize("text", ["Mar 2022 - Jan 2020", "Jan 2030 - Present", "March 2020"])
def test_impossible_or_unbounded_periods_have_no_duration(text: str) -> None:
    assert _months(text) == [None]


def test_role_that_ends_after_the_reference_date_is_cut_and_ongoing() -> None:
    assert _months("Jan 2024 - Dec 2026") == [(18, True)]


def test_ongoing_role_depends_on_the_reference_date_only() -> None:
    period = find_periods("Jan 2020 - Present")[0]

    assert measure(period, datetime.date(2020, 1, 31)).months == 1  # type: ignore[union-attr]
    assert measure(period, datetime.date(2021, 1, 1)).months == 13  # type: ignore[union-attr]


def test_numbers_that_are_not_years_are_left_alone() -> None:
    assert find_periods("Raised $2020 for 2,021 clients, up 2019% (ticket #2022)") == []


def test_union_counts_overlapping_months_once() -> None:
    assert union_months([(1, 12), (6, 18), (30, 31)]) == 20
    assert union_months([]) == 0


@pytest.mark.parametrize(
    ("text", "months"),
    [("2 years", 24), ("3 yrs 4 mos", 40), ("18 months", 18), ("1.5 years", 18), ("(2 yrs)", 24), ("ten years", None)],
)
def test_stated_durations(text: str, months: int | None) -> None:
    assert stated_duration_months(text) == months


# --- sections --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heading", "kind"),
    [
        ("Experience", "experience"),
        ("WORK HISTORY", "experience"),
        ("Professional Experience:", "experience"),
        ("Employment History", "experience"),
        ("Career History", "experience"),
        ("Education & Training", "education"),
        ("Technical Skills", "skills"),
        ("Core Competencies", "skills"),
        ("Hobbies", "interests"),
        ("Referees", "references"),
        ("Professional Memberships", "memberships"),
    ],
)
def test_section_headings_are_recognised_under_their_usual_names(heading: str, kind: str) -> None:
    sections = split_sections(f"Jane Roe\n{heading}\nSomething written here")

    assert [section.kind for section in sections] == ["header", kind]


def test_a_sentence_is_not_a_heading() -> None:
    sections = split_sections("Summary\nExperience in sales taught me a lot about people.")

    assert [section.kind for section in sections] == ["summary"]


# --- roles -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Experience\nData Analyst, Acme Corp | Jan 2020 – Mar 2022\n• Did things.\n"
            "Junior Analyst, Beta LLC | 2018 – 2019",
            [("Data Analyst", 27, False), ("Junior Analyst", 12, False)],
        ),
        (
            "Work History\nSenior Nurse\nSt. Mary Hospital, Leeds\nMarch 2019 - Present\nCared for patients.\n"
            "Staff Nurse\nSt. Mary Hospital, Leeds\n06/2016 - 02/2019",
            [("Senior Nurse", 76, True), ("Staff Nurse", 33, False)],
        ),
        (
            "Employment\nAcme Corp, London\nProduct Manager | Feb 2021 to date\n• Led the roadmap.\n"
            "Beta Ltd, Leeds\nBusiness Analyst | Sep 2017 – Jan 2021",
            [("Product Manager", 53, True), ("Business Analyst", 41, False)],
        ),
        (
            "Professional Experience\nPeriod | Position | Employer\n"
            "2019-01 — 2020-06 | Accountant | Acme | • Maintained the ledgers of three entities all year round.\n"
            "2020-07 — present | Senior Accountant | Acme",
            [("Senior Accountant", 60, True), ("Accountant", 18, False)],
        ),
        (
            "Experience\nSales Manager, Acme (Jan 2020 – Mar 2022)\nSales Representative at Beta Inc (2017 – 2019)",
            [("Sales Manager", 27, False), ("Sales Representative", 24, False)],
        ),
        (
            "Career History\nAcme Corp — Jan 2020 – Mar 2022\nOperations Manager\n• Ran the plant.",
            [("Operations Manager", 27, False)],
        ),
        (
            "Experience\nGrowth Hacker, Acme | Jan 2020 – Mar 2022",
            [("Growth Hacker", 27, False)],
        ),
        (
            "Experience\nFreelance Translator\nSelf-employed | Mar 2019 - Jun 2023\n"
            "Office Coordinator\nHarbour Credit Union | 2017 - 2019",
            [("Freelance Translator", 52, False), ("Office Coordinator", 24, False)],
        ),
    ],
    ids=[
        "one-line", "title-above", "employer-first", "table", "parentheses", "title-below", "unknown-title",
        "self-employed",
    ],
)
def test_roles_are_found_in_the_layouts_people_use(text: str, expected: list[tuple[str, int, bool]]) -> None:
    assert _roles(text) == expected


def test_roles_are_ordered_most_recent_first_whatever_the_document_order() -> None:
    text = "Experience\nIntern | Jun 2015 - Aug 2015\nAnalyst | Jan 2016 - Dec 2019\nManager | Jan 2020 - Present"

    assert [title for title, _, _ in _roles(text)] == ["Manager", "Analyst", "Intern"]


def test_employer_line_with_the_total_period_is_not_a_role() -> None:
    text = "Experience\nAcme Corp | 2015 – 2022\nSenior Engineer | 2019 – 2022\nEngineer | 2015 – 2019"

    assert _roles(text) == [("Senior Engineer", 36, False), ("Engineer", 48, False)]


def test_roles_without_dates_keep_a_stated_duration() -> None:
    text = "Experience\nWarehouse Supervisor (2 years)\nForklift Operator - 18 months\nTeam Leader"

    assert _roles(text) == [
        ("Warehouse Supervisor", 24, False), ("Forklift Operator", 18, False), ("Team Leader", None, False),
    ]


def test_dated_education_courses_and_projects_are_not_roles() -> None:
    text = (
        "Experience\nData Analyst, Acme | Jan 2020 - Mar 2022\n"
        "Education\nBSc Mathematics, Harbour City University, 2011 - 2014\n"
        "Courses\nProject Manager certification course, 2019 - 2020\n"
        "Projects\nLead Developer of a hobby app | 2018 - 2019"
    )

    assert _roles(text) == [("Data Analyst", 27, False)]


def test_without_an_experience_section_only_a_clear_title_with_dates_counts() -> None:
    assert _roles("Jane Roe\nData Analyst, Jan 2020 – Present\nSkills\nSQL, Python") == [("Data Analyst", 66, True)]
    assert _roles("Jane Roe\nMoved to Leeds in 2019 - 2020\nSkills\nSQL") == []


# --- hard skills -----------------------------------------------------------------------------------------


def test_dictionary_resolves_aliases_to_canonical_names() -> None:
    expected = {
        "JS": "JavaScript",
        "Postgres": "PostgreSQL",
        "k8s": "Kubernetes",
        "MS Excel": "Microsoft Excel",
        "ms-excel": "Microsoft Excel",
        "  Node.JS ": "Node.js",
        "c#": "C#",
        "golang": "Go",
        "Teamwork": "Teamwork",
    }

    assert {name: canonical_skill(name) for name in expected} == expected
    assert canonical_skill("not a skill at all") is None
    assert canonical_skill("") is None


def test_dictionary_is_broad_and_consistent() -> None:
    dictionary = get_skill_dictionary()
    hard = {name for name, kind in dictionary.kinds.items() if kind == "hard"}

    assert len(hard) >= 500
    assert {dictionary.domains[name] for name in hard} >= {
        "software", "data", "cloud", "sales", "marketing", "finance", "hr", "healthcare", "manufacturing",
        "research", "support", "business",
    }
    assert all(canonical_skill(name) == name for name in dictionary.kinds)


def test_awkward_spellings_are_matched_as_whole_tokens() -> None:
    text = "Skills\nC++, C#, .NET, Node.js, CI/CD, ASP.NET, Objective-C, T-SQL, PL/SQL"

    assert _hard_skills(text) == [".NET", "ASP.NET", "C#", "C++", "CI/CD", "Node.js", "Objective-C", "PL/SQL", "T-SQL"]


def test_a_name_inside_another_name_does_not_match() -> None:
    assert _hard_skills("Skills\nJavaScript, C++, PostgreSQL") == ["C++", "JavaScript", "PostgreSQL"]


def test_skills_are_canonical_deduplicated_and_alphabetical() -> None:
    assert _hard_skills("Skills\nPython, python, PYTHON, Postgres, PostgreSQL, k8s, JS") == [
        "JavaScript", "Kubernetes", "PostgreSQL", "Python",
    ]


def test_ordinary_words_are_not_skills_without_context() -> None:
    text = (
        "Summary\nI go to work early and excel at spring cleaning. A swift word with the client helped. "
        "See section C for details.\nExperience\nChemist | Jan 2020 – Mar 2022\n"
        "• Worked with the R&D team. Ranked top performer, category C."
    )

    assert _hard_skills(text) == []


def test_ambiguous_names_count_in_a_skills_list() -> None:
    assert _hard_skills("Skills\nGo, R, C, Swift, Spring, Word, Excel") == [
        "C", "Go", "Microsoft Excel", "Microsoft Word", "R", "Spring Framework", "Swift",
    ]


def test_ambiguous_names_count_after_a_cue_and_along_an_enumeration() -> None:
    text = (
        "Experience\nBackend Engineer | Jan 2020 – Mar 2022\n"
        "• Wrote services in Go and Rust; reports in Excel and Word."
    )

    assert _hard_skills(text) == ["Go", "Microsoft Excel", "Microsoft Word", "Rust"]


def test_job_titles_and_employer_lines_are_not_skills() -> None:
    text = (
        "Experience\nSalesforce Administrator, Tableau Software | Jan 2020 – Mar 2022\n"
        "• Managed a team of Python developers and worked with the Customer Support Team Lead."
    )

    assert _hard_skills(text) == []


def test_field_names_count_only_where_skills_are_listed() -> None:
    assert _hard_skills("Summary\nTen years of experience in sales and marketing.") == []
    listed = "Summary\nTen years of experience in sales.\nSkills\nSales, Negotiation"
    assert _hard_skills(listed) == ["Negotiation", "Sales"]


def test_technique_words_need_other_skills_of_their_domain() -> None:
    alone = "Experience\nSupport Engineer | Jan 2020 – Mar 2022\n• Did bug triage and calibration of expectations."
    supported = (
        "Experience\nStaff Nurse | Jan 2020 – Mar 2022\n"
        "• Responsible for triage, wound care, phlebotomy and IV therapy."
    )

    assert _hard_skills(alone) == []
    assert _hard_skills(supported) == ["IV Therapy", "Phlebotomy", "Triage", "Wound Care"]


def test_hyphenated_compound_that_describes_a_noun_is_not_a_skill() -> None:
    described = "Experience\nLab Technician | Jan 2020 – Mar 2022\n• Cleaned the order-picking zone every evening."
    named = "Experience\nLab Technician | Jan 2020 – Mar 2022\n• Performed order picking and cash-flow management."

    assert _hard_skills(described) == []
    assert _hard_skills(named) == ["Cash Management", "Order Picking"]


def test_hobbies_languages_referees_and_memberships_are_not_read_for_skills() -> None:
    text = (
        "Skills\nSQL\nInterests\nPhotography, chess, Python snakes\nLanguages\nEnglish, German\n"
        "Professional Membership\nACCA member since 2015\nReferences\nAsk the Tableau team"
    )

    assert _hard_skills(text) == ["SQL"]


def test_breadth_across_domains() -> None:
    text = (
        "Skills\nCold calling, lead generation, Salesforce, HPLC, GMP, wound care, phlebotomy, accounts payable, "
        "IFRS, payroll, onboarding, SEO, Google Ads, Zendesk, forklift operation, Six Sigma, AutoCAD"
    )

    found = _hard_skills(text)

    assert len(found) == 17
    expected = {"Cold Calling", "Lead Generation", "Wound Care", "Accounts Payable", "IFRS", "SEO", "Six Sigma"}
    assert expected <= set(found)


# --- soft skills -----------------------------------------------------------------------------------------


def test_soft_skills_come_with_the_sentence_that_shows_them() -> None:
    text = (
        "Summary\nStrong communication skills and a team player.\n"
        "Experience\nManager | Jan 2020 – Mar 2022\n"
        "• Led a team of eight engineers and mentored two interns. Resolved conflicts between departments.\n"
        "Skills\nLeadership, Python"
    )

    found = {skill.skill: skill.evidence for skill in extract_soft_skills(split_sections(text))}

    assert found == {
        "Communication": "Strong communication skills and a team player.",
        "Conflict Resolution": "Resolved conflicts between departments.",
        "Leadership": "Led a team of eight engineers and mentored two interns.",
        "Mentoring": "Led a team of eight engineers and mentored two interns.",
        "Teamwork": "Strong communication skills and a team player.",
    }


def test_soft_skill_evidence_is_a_quote_of_the_text_and_is_capped() -> None:
    long_sentence = "Led the team through " + "a very long and winding reorganisation " * 20 + "to a good end."
    text = "Experience\nManager | Jan 2020 – Mar 2022\n• " + long_sentence

    found = extract_soft_skills(split_sections(text))

    assert [skill.skill for skill in found] == ["Leadership"]
    assert len(found[0].evidence) <= MAX_EVIDENCE_CHARS
    assert found[0].evidence.rstrip("…. ") in text


def test_no_soft_skill_without_a_quote_and_none_from_referees_or_hobbies() -> None:
    text = (
        "Experience\nAnalyst | Jan 2020 – Mar 2022\n• Prepared the monthly report.\n"
        "Interests\nTeam sports, leadership books\nReferences\nExcellent communication, says my manager"
    )

    assert extract_soft_skills(split_sections(text)) == []


# --- education -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("MSc Accounting and Finance", [("master", "Accounting and Finance")]),
        ("Bachelor of Science, Computer Science", [("bachelor", "Computer Science")]),
        ("Bachelor of Science in Mechanical Engineering, MIT, 2010 - 2014", [("bachelor", "Mechanical Engineering")]),
        ("BSc (Hons) General Nursing, Harbour City College of Nursing, 2005 - 2009", [("bachelor", "Nursing")]),
        ("MBA, Harbour Business School", [("master", "Business Administration")]),
        ("PhD in molecular biology", [("doctorate", "Molecular Biology")]),
        ("B.A. English Literature — University of Leeds", [("bachelor", "English Literature")]),
        ("High School Diploma", [("secondary", None)]),
        ("Master's degree in Data Science", [("master", "Data Science")]),
        ("University of Leeds, 2010 - 2014", []),
    ],
)
def test_education_level_and_field(line: str, expected: list[tuple[str, str | None]]) -> None:
    assert _education(line) == expected


def test_education_is_ordered_highest_first_without_years_or_schools() -> None:
    text = (
        "Education\nBSc Mathematics, Harbour City University, 2011 - 2014\n"
        "MSc Statistics, Harbour City University, 2014 - 2015\nBSc Mathematics, Harbour City University"
    )

    entries = extract_education(split_sections(text))

    assert [(entry.level, entry.field) for entry in entries] == [("master", "Statistics"), ("bachelor", "Mathematics")]
    assert "20" not in "".join(entry.model_dump_json() for entry in entries)
