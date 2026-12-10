from __future__ import annotations

import re

import pytest

from app.domain.exit_reasons import (
    EXIT_REASON_DIRECTORY_VERSION,
    ExitReason,
    ExitReasonGroup,
    exit_reason_directory,
    parse_exit_reason,
)

# The released codes. A code may be added to this list; a line may never be
# changed or removed, because stored feedback refers to the codes.
RELEASED_CODES = [
    "compensation",
    "career_growth",
    "management",
    "work_environment",
    "work_life_balance",
    "job_fit",
    "relocation",
    "career_change",
    "personal",
    "retirement",
    "end_of_contract",
    "redundancy",
    "dismissal_performance",
    "dismissal_conduct",
    "other",
]


def test_directory_version_and_codes_are_stable() -> None:
    assert EXIT_REASON_DIRECTORY_VERSION == "exit-reasons-v1"
    assert [reason.value for reason in ExitReason] == RELEASED_CODES


def test_codes_are_lowercase_identifiers_that_fit_a_short_column() -> None:
    for reason in ExitReason:
        assert re.fullmatch(r"[a-z]+(_[a-z]+)*", reason.value), reason
        assert len(reason.value) <= 32
        assert reason == reason.value


def test_every_reason_has_an_english_description_and_a_group() -> None:
    descriptions = [reason.description for reason in ExitReason]

    assert len(set(descriptions)) == len(ExitReason)
    for reason, description in zip(ExitReason, descriptions, strict=True):
        assert description.isascii(), reason
        assert description[0].isupper() and description.endswith("."), reason
        assert isinstance(reason.group, ExitReasonGroup)


def test_groups_separate_voluntary_and_employer_initiated_exits() -> None:
    by_group: dict[ExitReasonGroup, set[ExitReason]] = {group: set() for group in ExitReasonGroup}
    for reason in ExitReason:
        by_group[reason.group].add(reason)

    assert by_group[ExitReasonGroup.INVOLUNTARY] == {
        ExitReason.REDUNDANCY,
        ExitReason.DISMISSAL_PERFORMANCE,
        ExitReason.DISMISSAL_CONDUCT,
    }
    assert by_group[ExitReasonGroup.NEUTRAL] == {
        ExitReason.RETIREMENT,
        ExitReason.END_OF_CONTRACT,
        ExitReason.OTHER,
    }
    assert len(by_group[ExitReasonGroup.VOLUNTARY]) == 9


def test_there_is_no_code_for_an_unknown_reason() -> None:
    assert not {"unknown", "none", "n/a", "not_specified", "resignation"} & set(RELEASED_CODES)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("relocation", ExitReason.RELOCATION),
        ("  Career_Growth ", ExitReason.CAREER_GROWTH),
        ("OTHER", ExitReason.OTHER),
    ],
)
def test_parse_accepts_a_code_in_any_case(text: str, expected: ExitReason) -> None:
    assert parse_exit_reason(text) is expected


@pytest.mark.parametrize("text", ["", "  ", "team_conflict", "career growth", "moved abroad", "unknown"])
def test_parse_rejects_text_that_is_not_a_code(text: str) -> None:
    with pytest.raises(ValueError, match="unknown exit reason code"):
        parse_exit_reason(text)


def test_parse_error_does_not_echo_the_rejected_text() -> None:
    # The rejected text may be free-form feedback about a person.
    with pytest.raises(ValueError) as raised:
        parse_exit_reason("conflict with a named colleague")

    assert str(raised.value) == "unknown exit reason code"
    assert raised.value.__cause__ is None


def test_directory_lists_every_reason_in_order() -> None:
    directory = exit_reason_directory()

    assert [entry["code"] for entry in directory] == RELEASED_CODES
    assert all(set(entry) == {"code", "group", "description"} for entry in directory)
    assert directory[0] == {
        "code": "compensation",
        "group": "voluntary",
        "description": ExitReason.COMPENSATION.description,
    }
    assert exit_reason_directory() == directory
