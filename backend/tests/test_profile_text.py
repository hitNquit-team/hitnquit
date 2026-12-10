from __future__ import annotations

from dataclasses import fields
from typing import get_args

import pytest

from app.schemas.profile import (
    EducationLevel,
    ParsedEducationV1,
    ParsedProfileV1,
    ParsedRoleV1,
    ParsedSoftSkillV1,
)
from app.services.profile_text import (
    EDUCATION_RANK,
    MAX_HARD_SKILLS,
    MAX_PREVIOUS_ROLES,
    MAX_SOFT_SKILLS,
    MAX_VALUE_LENGTH,
    PROFILE_TEXT_VERSION,
    HistoricalHiringRecord,
    ProfileFeatures,
    VacancyContext,
    build_candidate_profile_text,
    build_historical_profile_text,
    render_profile_text,
)

LABELS = [
    "Position",
    "Department",
    "Experience",
    "Education",
    "Previous roles",
    "Skills",
    "Soft skills",
]


def _labels(text: str) -> list[str]:
    return [line.split(":", 1)[0] for line in text.splitlines()]


def _candidate() -> ParsedProfileV1:
    return ParsedProfileV1(
        parser_version="rules-v1",
        headline="Aspiring Head of Analytics",
        hard_skills=["Python", "SQL", "Tableau"],
        soft_skills=[
            ParsedSoftSkillV1(skill="Teamwork", evidence="Worked closely with the Zurich office"),
            ParsedSoftSkillV1(skill="Communication", evidence="Presented quarterly findings"),
        ],
        roles=[
            ParsedRoleV1(title="Data Analyst", duration_months=37, is_current=True),
            ParsedRoleV1(title="Junior Analyst", duration_months=19),
        ],
        total_experience_months=56,
        education=[
            ParsedEducationV1(level="bachelor", field="Mathematics"),
            ParsedEducationV1(level="master", field="Statistics"),
        ],
    )


def _vacancy() -> VacancyContext:
    return VacancyContext(
        title="Senior Data Analyst",
        department="Finance",
        description="Monthly income 9100, overtime expected, hybrid schedule.",
    )


def test_template_version_is_profile_text_v2() -> None:
    assert PROFILE_TEXT_VERSION == "profile-text-v2"


def test_candidate_text_has_the_fixed_layout() -> None:
    text = build_candidate_profile_text(_candidate(), _vacancy())

    assert text == (
        "Position: Senior Data Analyst\n"
        "Department: Finance\n"
        "Experience: 4 years\n"
        "Education: master, Statistics\n"
        "Previous roles: Data Analyst; Junior Analyst\n"
        "Skills: Python, SQL, Tableau\n"
        "Soft skills: Communication, Teamwork"
    )
    assert _labels(text) == LABELS


def test_historical_text_has_the_fixed_layout() -> None:
    text = build_historical_profile_text(
        HistoricalHiringRecord(
            position="Sales Executive",
            department="Sales",
            prior_experience_months=24,
            education_level="vocational",
            education_field="Life Sciences",
        )
    )

    assert text == (
        "Position: Sales Executive\n"
        "Department: Sales\n"
        "Experience: 2 years\n"
        "Education: vocational, Life Sciences"
    )


def test_same_facts_give_the_same_text_for_a_candidate_and_a_historical_employee() -> None:
    historical = build_historical_profile_text(
        HistoricalHiringRecord(
            position="Research Scientist",
            department="Research & Development",
            prior_experience_months=96,
            education_level="master",
            education_field="Medical",
        )
    )
    candidate = build_candidate_profile_text(
        ParsedProfileV1(
            parser_version="rules-v1",
            total_experience_months=101,
            education=[ParsedEducationV1(level="master", field="Medical")],
        ),
        VacancyContext(title="Research Scientist", department="Research & Development"),
    )

    assert candidate == historical


def test_candidate_layout_is_the_historical_layout_plus_resume_only_lines() -> None:
    candidate = build_candidate_profile_text(_candidate(), _vacancy())
    historical = build_historical_profile_text(
        HistoricalHiringRecord(
            position="Senior Data Analyst",
            department="Finance",
            prior_experience_months=48,
            education_level="master",
            education_field="Statistics",
        )
    )

    assert candidate.splitlines()[:4] == historical.splitlines()
    assert _labels(candidate)[4:] == ["Previous roles", "Skills", "Soft skills"]


def test_missing_features_are_omitted_not_rendered_as_unknown() -> None:
    candidate = build_candidate_profile_text(
        ParsedProfileV1(parser_version="rules-v1", hard_skills=["Excel"]),
        VacancyContext(title="Office Manager", department="  "),
    )
    historical = build_historical_profile_text(
        HistoricalHiringRecord(position="Case Worker", department="Frontline Program")
    )

    assert candidate == "Position: Office Manager\nSkills: Excel"
    assert historical == "Position: Case Worker\nDepartment: Frontline Program"
    for text in (candidate, historical):
        assert "unknown" not in text.lower()
        assert "none" not in text.lower()


def test_candidate_text_leaves_out_everything_that_is_not_a_hiring_time_feature() -> None:
    text = build_candidate_profile_text(_candidate(), _vacancy())

    for absent in (
        "Aspiring Head of Analytics",  # headline
        "37",  # duration of a role
        "19",
        "56",  # experience is rendered in whole years, not months
        "Zurich",  # soft-skill quote: free resume text
        "Presented quarterly findings",
        "9100",  # vacancy description
        "income",
        "overtime",
        "hybrid",
    ):
        assert absent not in text


def test_historical_record_has_no_place_for_outcome_pay_or_personal_data() -> None:
    # Adding a field here is a decision about what may reach the profile text.
    assert {field.name for field in fields(HistoricalHiringRecord)} == {
        "position",
        "department",
        "prior_experience_months",
        "education_level",
        "education_field",
    }


def test_text_does_not_depend_on_skill_order_duplicates_or_case() -> None:
    def text_for(hard: list[str], soft: list[str]) -> str:
        return build_candidate_profile_text(
            ParsedProfileV1(
                parser_version="rules-v1",
                hard_skills=hard,
                soft_skills=[ParsedSoftSkillV1(skill=skill, evidence="quote") for skill in soft],
            ),
            VacancyContext(title="Engineer"),
        )

    first = text_for(["SQL", "python", "Docker", "Python"], ["Teamwork", "Leadership"])
    second = text_for(["Python", "Docker", "python", "SQL", "SQL"], ["Leadership", "Teamwork", "teamwork"])

    assert first == second == "Position: Engineer\nSkills: Docker, Python, SQL\nSoft skills: Leadership, Teamwork"


def test_previous_roles_keep_their_order_and_drop_repeats() -> None:
    text = build_candidate_profile_text(
        ParsedProfileV1(
            parser_version="rules-v1",
            roles=[
                ParsedRoleV1(title="Team Lead"),
                ParsedRoleV1(title="Developer"),
                ParsedRoleV1(title="team lead"),
                ParsedRoleV1(title="Intern"),
            ],
        ),
        VacancyContext(title="Engineering Manager"),
    )

    assert text == "Position: Engineering Manager\nPrevious roles: Team Lead; Developer; Intern"


def test_lists_are_capped() -> None:
    text = build_candidate_profile_text(
        ParsedProfileV1(
            parser_version="rules-v1",
            hard_skills=[f"skill {index:03d}" for index in range(MAX_HARD_SKILLS + 7)],
            soft_skills=[
                ParsedSoftSkillV1(skill=f"soft {index:03d}", evidence="quote")
                for index in range(MAX_SOFT_SKILLS + 4)
            ],
            roles=[ParsedRoleV1(title=f"role {index:03d}") for index in range(MAX_PREVIOUS_ROLES + 3)],
        ),
        VacancyContext(title="Engineer"),
    )
    lines = dict(line.split(": ", 1) for line in text.splitlines())

    assert lines["Skills"].split(", ") == [f"skill {index:03d}" for index in range(MAX_HARD_SKILLS)]
    assert lines["Soft skills"].split(", ") == [f"soft {index:03d}" for index in range(MAX_SOFT_SKILLS)]
    assert lines["Previous roles"].split("; ") == [f"role {index:03d}" for index in range(MAX_PREVIOUS_ROLES)]


def test_a_value_cannot_start_a_new_line_or_grow_without_bound() -> None:
    text = build_historical_profile_text(
        HistoricalHiringRecord(
            position="  Sales \t Executive\nTenure: 72 months  ",
            department="D" * (MAX_VALUE_LENGTH + 50),
        )
    )

    assert text.splitlines() == [
        "Position: Sales Executive Tenure: 72 months",
        "Department: " + "D" * MAX_VALUE_LENGTH,
    ]


@pytest.mark.parametrize(
    ("months", "rendered"),
    [
        (0, "less than 1 year"),
        (11, "less than 1 year"),
        (12, "1 year"),
        (23, "1 year"),
        (24, "2 years"),
        (131, "10 years"),
    ],
)
def test_experience_is_rendered_in_whole_years(months: int, rendered: str) -> None:
    text = build_historical_profile_text(HistoricalHiringRecord(position="Analyst", prior_experience_months=months))

    assert text == f"Position: Analyst\nExperience: {rendered}"


@pytest.mark.parametrize("months", [-1, 1.5, True])
def test_invalid_experience_is_rejected(months) -> None:
    with pytest.raises(ValueError, match="experience_months"):
        render_profile_text(ProfileFeatures(position="Analyst", experience_months=months))


def test_the_highest_education_entry_is_used_whatever_the_order() -> None:
    def text_for(education: list[ParsedEducationV1]) -> str:
        return build_candidate_profile_text(
            ParsedProfileV1(parser_version="rules-v1", education=education),
            VacancyContext(title="Analyst"),
        )

    bachelor = ParsedEducationV1(level="bachelor", field="Economics")
    doctorate = ParsedEducationV1(level="doctorate", field="Econometrics")
    course = ParsedEducationV1(level="other", field="UX Design")

    assert text_for([bachelor, doctorate, course]) == "Position: Analyst\nEducation: doctorate, Econometrics"
    assert text_for([course, doctorate, bachelor]) == "Position: Analyst\nEducation: doctorate, Econometrics"
    assert text_for([ParsedEducationV1(level="secondary")]) == "Position: Analyst\nEducation: secondary"
    # "other" names no level: only its field carries information.
    assert text_for([course]) == "Position: Analyst\nEducation: UX Design"
    assert text_for([ParsedEducationV1(level="other")]) == "Position: Analyst"


def test_every_parsed_profile_education_level_has_a_rank() -> None:
    assert set(EDUCATION_RANK) == set(get_args(EducationLevel))


def test_unknown_education_level_is_rejected() -> None:
    with pytest.raises(ValueError, match="education_level"):
        render_profile_text(ProfileFeatures(position="Analyst", education_level="college"))


def test_a_profile_without_features_is_rejected() -> None:
    with pytest.raises(ValueError, match="no features"):
        build_historical_profile_text(HistoricalHiringRecord())
    with pytest.raises(ValueError, match="no features"):
        build_historical_profile_text(HistoricalHiringRecord(position="   ", department=""))
    with pytest.raises(ValueError, match="vacancy title"):
        build_candidate_profile_text(_candidate(), VacancyContext(title="  "))


def test_output_is_stable_across_calls() -> None:
    texts = {build_candidate_profile_text(_candidate(), _vacancy()) for _ in range(5)}

    assert len(texts) == 1
