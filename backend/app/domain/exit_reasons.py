"""Directory of standardized exit reasons (``exit-reasons-v1``).

Exit feedback is free text today, so the same reason is spelled in many ways
and Model 2 cannot tell that two neighbors left for the same reason. This
directory is the fixed vocabulary the future feedback API will accept. It is
not wired into the database yet: ``exit_feedbacks.exit_reason`` stays free
text until that API exists.

Why these fifteen codes:

* They follow the categories HR practice already uses for exit interviews
  (pay, growth, manager, environment, workload, the job itself, relocation,
  personal circumstances, retirement, and the employer-initiated exits), so an
  HR specialist can pick one without a manual. The reasons Model 2 has been
  demonstrated with (``compensation``, ``career_growth``, ``management``,
  ``relocation``) keep their spelling.
* Each code names one cause. "Resignation" is not a code: it says how the
  employment ended, not why.
* The list is short enough to choose from reliably and to leave several
  people behind each code. A reason that fits nothing is ``other``, not a
  new code invented on the spot.
* There is no code for "unknown": an unknown reason is the absence of a
  reason (``NULL``). Model 2 then still uses the person for tenure and risk
  and only leaves them out of ``likely_reason``.
* ``personal`` is deliberately coarse. Health, family, pregnancy or care
  duties are protected or sensitive, so the directory offers no way to record
  them.
* Every code belongs to a group. Voluntary and employer-initiated exits answer
  different questions (will this person choose to leave, or was the position
  cut), and analytics must be able to tell them apart. ``retirement`` is in
  the neutral group and correlates with age, so it must not be shown as the
  expected reason for a candidate; that rule belongs to the code that will
  use the directory.

Codes are stable identifiers: once released, a code is never renamed, reused
for another meaning or removed (a retired code stays readable). Adding a code
is a compatible change; any other change needs a new directory version.
"""
from __future__ import annotations

from enum import StrEnum

EXIT_REASON_DIRECTORY_VERSION = "exit-reasons-v1"


class ExitReasonGroup(StrEnum):
    """Who initiated the exit."""

    VOLUNTARY = "voluntary"
    INVOLUNTARY = "involuntary"
    NEUTRAL = "neutral"


class ExitReason(StrEnum):
    """Why an employee left; the value is the stable code."""

    COMPENSATION = "compensation"
    CAREER_GROWTH = "career_growth"
    MANAGEMENT = "management"
    WORK_ENVIRONMENT = "work_environment"
    WORK_LIFE_BALANCE = "work_life_balance"
    JOB_FIT = "job_fit"
    RELOCATION = "relocation"
    CAREER_CHANGE = "career_change"
    PERSONAL = "personal"
    RETIREMENT = "retirement"
    END_OF_CONTRACT = "end_of_contract"
    REDUNDANCY = "redundancy"
    DISMISSAL_PERFORMANCE = "dismissal_performance"
    DISMISSAL_CONDUCT = "dismissal_conduct"
    OTHER = "other"

    @property
    def description(self) -> str:
        """English description shown next to the code."""
        return _DETAILS[self][1]

    @property
    def group(self) -> ExitReasonGroup:
        return _DETAILS[self][0]


_DETAILS: dict[ExitReason, tuple[ExitReasonGroup, str]] = {
    ExitReason.COMPENSATION: (
        ExitReasonGroup.VOLUNTARY,
        "Pay or benefits were below the employee's expectations or below another offer.",
    ),
    ExitReason.CAREER_GROWTH: (
        ExitReasonGroup.VOLUNTARY,
        "No prospect of promotion, development or learning; left for a role with more growth.",
    ),
    ExitReason.MANAGEMENT: (
        ExitReasonGroup.VOLUNTARY,
        "Dissatisfaction with the direct manager or with leadership: support, fairness, communication.",
    ),
    ExitReason.WORK_ENVIRONMENT: (
        ExitReasonGroup.VOLUNTARY,
        "Team relationships, conflict, company culture or physical working conditions.",
    ),
    ExitReason.WORK_LIFE_BALANCE: (
        ExitReasonGroup.VOLUNTARY,
        "Workload, overtime, schedule or lack of flexibility.",
    ),
    ExitReason.JOB_FIT: (
        ExitReasonGroup.VOLUNTARY,
        "The work itself did not match the employee's skills, interests or what was promised at hiring.",
    ),
    ExitReason.RELOCATION: (
        ExitReasonGroup.VOLUNTARY,
        "Moved to another city or country, or the commute became impractical.",
    ),
    ExitReason.CAREER_CHANGE: (
        ExitReasonGroup.VOLUNTARY,
        "Left the profession: a different field, own business or full-time study.",
    ),
    ExitReason.PERSONAL: (
        ExitReasonGroup.VOLUNTARY,
        "Personal circumstances unrelated to the job; intentionally not specified further.",
    ),
    ExitReason.RETIREMENT: (
        ExitReasonGroup.NEUTRAL,
        "Retired from work.",
    ),
    ExitReason.END_OF_CONTRACT: (
        ExitReasonGroup.NEUTRAL,
        "A fixed-term contract, internship or project ended as planned.",
    ),
    ExitReason.REDUNDANCY: (
        ExitReasonGroup.INVOLUNTARY,
        "The position was cut: layoff, restructuring or closure.",
    ),
    ExitReason.DISMISSAL_PERFORMANCE: (
        ExitReasonGroup.INVOLUNTARY,
        "Dismissed for insufficient performance, including a failed probation period.",
    ),
    ExitReason.DISMISSAL_CONDUCT: (
        ExitReasonGroup.INVOLUNTARY,
        "Dismissed for misconduct or a breach of company policy.",
    ),
    ExitReason.OTHER: (
        ExitReasonGroup.NEUTRAL,
        "A known reason that none of the other codes covers.",
    ),
}


def parse_exit_reason(code: str) -> ExitReason:
    """Return the reason for a code, ignoring case and surrounding whitespace.

    Unknown text is rejected rather than mapped to ``other``: free text must
    be classified by a person, not guessed.
    """
    try:
        return ExitReason(code.strip().lower())
    except ValueError:
        raise ValueError("unknown exit reason code") from None


def exit_reason_directory() -> list[dict[str, str]]:
    """The whole directory in its fixed order, ready to be returned by an API."""
    return [
        {"code": reason.value, "group": reason.group.value, "description": reason.description}
        for reason in ExitReason
    ]
