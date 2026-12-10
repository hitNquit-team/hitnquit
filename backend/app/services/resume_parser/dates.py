"""Periods written in a resume and the arithmetic that turns them into months.

Conventions (they are part of the parser's contract, see ``measure``):

* Both ends known to the month: counted inclusively, so ``Jan 2020 - Mar 2020``
  is 3 months and ``Jan 2020 - Dec 2020`` is 12.
* Only years known on both ends: ``(end year - start year) * 12``, and 12 for a
  single year (``2020`` or ``2020 - 2020``).
* A year without a month next to a month-precise or ongoing end is taken as
  mid-year: it starts on 1 July, or ends on 30 June. That halves the worst
  error of assuming January or December. When mid-year would fall outside the
  other end, the nearest edge of the year is used instead.
* An ongoing period runs to the month of the reference date, inclusively.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from functools import lru_cache

from app.services.resume_parser.lexicon import alternation, get_lexicon

_YEAR = r"(?:19[5-9]\d|20[0-4]\d)"
_DASHES = "-–—~"
_MID_YEAR_START = 7
_MID_YEAR_END = 6


@dataclass(frozen=True, slots=True)
class DatePoint:
    """A date as precise as the resume states it; ``month`` is None for a bare year."""

    year: int
    month: int | None = None


@dataclass(frozen=True, slots=True)
class Period:
    """A period found in a line of text.

    ``end`` is None for an ongoing period (``is_current``) and for a lone date
    (``is_single``). ``span`` is the character range the period occupies.
    """

    start: DatePoint
    end: DatePoint | None
    is_current: bool
    is_single: bool
    span: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Measured:
    """A period placed on the calendar: inclusive month indices (``year * 12 + month - 1``)."""

    first_month: int
    last_month: int
    is_current: bool

    @property
    def months(self) -> int:
        return self.last_month - self.first_month + 1


@dataclass(frozen=True, slots=True)
class _Token:
    start: int
    end: int
    point: DatePoint | None  # None marks a "present" word


@dataclass(frozen=True, slots=True)
class _Patterns:
    token: re.Pattern[str]
    separator: re.Pattern[str]
    open_start: re.Pattern[str]
    short_year: re.Pattern[str]
    leading_month: re.Pattern[str]
    stated_years: re.Pattern[str]
    stated_months: re.Pattern[str]
    months: dict[str, int]


@lru_cache(maxsize=1)
def _patterns() -> _Patterns:
    lexicon = get_lexicon()
    month = alternation(tuple(lexicon.months))
    ordinal = r"(?:st|nd|rd|th)?"
    token = re.compile(
        "|".join(
            (
                # Jan '20
                rf"(?<![A-Za-z0-9])(?P<q_mon>{month})(?![A-Za-z])\.?\s*'(?P<q_yy>\d{{2}})(?!\d)",
                # 1 March 2020, March 2020, Mar. 2020, March 1, 2020
                rf"(?<![A-Za-z0-9])(?:\d{{1,2}}{ordinal}\s+(?:of\s+)?)?(?P<a_mon>{month})(?![A-Za-z])\.?,?\s*"
                rf"(?:\d{{1,2}}{ordinal},?\s+)?(?P<a_year>{_YEAR})(?!\d)",
                # 2020-01, 2020/01, 2020-01-15
                rf"(?<![\d/.])(?P<c_year>{_YEAR})(?P<c_sep>[-/.])(?P<c_mon>0[1-9]|1[0-2])"
                rf"(?:(?P=c_sep)(?:0[1-9]|[12]\d|3[01]))?(?!\d)",
                # 15.01.2020, 01/15/2020
                rf"(?<![\d/.])(?P<d_a>\d{{1,2}})(?P<d_sep>[./-])(?P<d_b>\d{{1,2}})(?P=d_sep)(?P<d_year>{_YEAR})(?!\d)",
                # 01/2020, 1.2020, 03-2022
                rf"(?<![\d/.])(?P<e_mon>0?[1-9]|1[0-2])[/.-](?P<e_year>{_YEAR})(?!\d)",
                # 2020
                rf"(?<![\d$€£#])(?<!\d[.,])(?P<f_year>{_YEAR})(?!\d)(?![.,]\d)(?!\s?%)",
                rf"(?<![A-Za-z])(?P<present>{alternation(lexicon.present_phrases)})(?![A-Za-z])",
            )
        ),
        re.IGNORECASE,
    )
    range_words = alternation(lexicon.range_words)
    unit_years = alternation(tuple(word for word, unit in lexicon.duration_units.items() if unit == "year"))
    unit_months = alternation(tuple(word for word, unit in lexicon.duration_units.items() if unit == "month"))
    return _Patterns(
        token=token,
        separator=re.compile(rf"^\s*(?:[{_DASHES}]{{1,2}}>?|→|(?:{range_words}))\s*$", re.IGNORECASE),
        open_start=re.compile(rf"(?:^|[^A-Za-z])(?:{alternation(lexicon.open_start_words)})\s*:?\s*$", re.IGNORECASE),
        short_year=re.compile(rf"^\s?[{_DASHES}/]\s?(\d{{2}})(?![\d/.])"),
        leading_month=re.compile(
            rf"(?<![A-Za-z0-9])(?P<month>{month})\.?\s*(?:[{_DASHES}]{{1,2}}|\s(?:{range_words})\s)\s*$", re.IGNORECASE
        ),
        stated_years=re.compile(
            rf"(?<![\d.,])(\d{{1,2}})(?:[.,](\d))?\s*\+?\s*(?:{unit_years})(?![A-Za-z])", re.IGNORECASE
        ),
        stated_months=re.compile(rf"(?<![\d.,])(\d{{1,3}})\s*\+?\s*(?:{unit_months})(?![A-Za-z])", re.IGNORECASE),
        months=dict(lexicon.months),
    )


def _tokens(line: str, patterns: _Patterns) -> list[_Token]:
    tokens: list[_Token] = []
    for match in patterns.token.finditer(line):
        groups = match.groupdict()
        point: DatePoint | None
        if groups["present"] is not None:
            point = None
        elif groups["q_mon"] is not None:
            short = int(groups["q_yy"])
            point = DatePoint(2000 + short if short < 50 else 1900 + short, patterns.months[groups["q_mon"].lower()])
        elif groups["a_mon"] is not None:
            point = DatePoint(int(groups["a_year"]), patterns.months[groups["a_mon"].lower()])
        elif groups["c_year"] is not None:
            point = DatePoint(int(groups["c_year"]), int(groups["c_mon"]))
        elif groups["d_year"] is not None:
            month = _month_of_numeric_date(int(groups["d_a"]), int(groups["d_b"]), groups["d_sep"])
            if month is None:
                continue
            point = DatePoint(int(groups["d_year"]), month)
        elif groups["e_year"] is not None:
            point = DatePoint(int(groups["e_year"]), int(groups["e_mon"]))
        else:
            point = DatePoint(int(groups["f_year"]))
        tokens.append(_Token(match.start(), match.end(), point))
    return tokens


def _month_of_numeric_date(first: int, second: int, separator: str) -> int | None:
    """Month of ``first<sep>second<sep>year``.

    A value above 12 can only be the day. When both could be the month, dots
    and dashes are read day-first (15.01.2020) and slashes month-first
    (01/15/2020), the usual meaning of each spelling.
    """
    if first > 12 and second > 12:
        return None
    if first > 12:
        return second if 1 <= second <= 12 else None
    if second > 12:
        return first if 1 <= first <= 12 else None
    month = first if separator == "/" else second
    return month if 1 <= month <= 12 else None


def find_periods(line: str) -> list[Period]:
    """Return the periods written in ``line``, left to right.

    Recognised: ``Jan 2020 - Mar 2022``, ``January 2020 - Present``,
    ``01/2020 - 03/2022``, ``2020-01 - 2022-03``, ``2019 - 2021``, ``2019-20``,
    ``Jun - Aug 2013``, ``since 2021``, ``Mar 2020 to date``, and a lone date.
    """
    patterns = _patterns()
    tokens = _tokens(line, patterns)
    periods: list[Period] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token.point is None:
            continue
        following = tokens[index] if index < len(tokens) else None
        if following is not None:
            gap = line[token.end:following.start]
            joined = bool(patterns.separator.match(gap)) or (following.point is None and not gap.strip())
            if joined:
                index += 1
                periods.append(
                    Period(
                        start=token.point,
                        end=following.point,
                        is_current=following.point is None,
                        is_single=False,
                        span=(token.start, following.end),
                    )
                )
                continue
        short = patterns.short_year.match(line[token.end:]) if token.point.month is None else None
        if short:
            end_year = token.point.year - token.point.year % 100 + int(short.group(1))
            if token.point.year < end_year <= token.point.year + 60:
                periods.append(
                    Period(
                        start=token.point,
                        end=DatePoint(end_year),
                        is_current=False,
                        is_single=False,
                        span=(token.start, token.end + short.end()),
                    )
                )
                continue
        leading = patterns.leading_month.search(line[:token.start]) if token.point.month is not None else None
        if leading:
            # "Jun - Aug 2013": the first month borrows the year, or the year before for "Nov - Feb 2014".
            first = patterns.months[" ".join(leading.group("month").lower().split())]
            year = token.point.year if first <= token.point.month else token.point.year - 1
            periods.append(
                Period(
                    start=DatePoint(year, first),
                    end=token.point,
                    is_current=False,
                    is_single=False,
                    span=(leading.start(), token.end),
                )
            )
            continue
        opened = bool(patterns.open_start.search(line[:token.start]))
        periods.append(
            Period(
                start=token.point,
                end=None,
                is_current=opened,
                is_single=not opened,
                span=(token.start, token.end),
            )
        )
    return periods


def _index(year: int, month: int) -> int:
    return year * 12 + month - 1


def measure(period: Period, reference_date: datetime.date) -> Measured | None:
    """Place ``period`` on the calendar, or return None when it cannot be measured.

    None is returned for a lone month (its end is unknown), for a period that
    ends before it starts and for one that starts after ``reference_date``.
    A period whose stated end lies after ``reference_date`` is cut at the
    reference date and reported as current.
    """
    today = _index(reference_date.year, reference_date.month)
    start, end = period.start, period.end
    ends_in_future = False

    if period.is_single:
        if start.month is not None:
            return None
        first, last = _index(start.year, 1), _index(start.year, 12)
    elif end is None:
        last = today
        first = _open_start(start, last)
    elif start.month is not None and end.month is not None:
        first, last = _index(start.year, start.month), _index(end.year, end.month)
        ends_in_future = last > today
    elif start.month is None and end.month is None:
        if start.year == end.year:
            first, last = _index(start.year, 1), _index(start.year, 12)
        else:
            first, last = _index(start.year, _MID_YEAR_START), _index(end.year, _MID_YEAR_END)
        ends_in_future = end.year > reference_date.year
    elif start.month is None:
        last = _index(end.year, end.month or 12)
        first = _open_start(start, last)
        ends_in_future = last > today
    else:
        first = _index(start.year, start.month)
        last = _index(end.year, _MID_YEAR_END)
        if last < first:
            last = _index(end.year, 12)
        ends_in_future = end.year > reference_date.year

    if first > last or first > today:
        return None
    return Measured(
        first_month=first,
        last_month=min(last, today),
        is_current=period.is_current or ends_in_future,
    )


def _open_start(start: DatePoint, last: int) -> int:
    if start.month is not None:
        return _index(start.year, start.month)
    mid_year = _index(start.year, _MID_YEAR_START)
    return mid_year if mid_year <= last else _index(start.year, 1)


def union_months(intervals: list[tuple[int, int]]) -> int:
    """Number of distinct months covered by inclusive ``(first, last)`` intervals."""
    total = 0
    covered_until: int | None = None
    for first, last in sorted(intervals):
        if covered_until is None or first > covered_until:
            total += last - first + 1
            covered_until = last
        elif last > covered_until:
            total += last - covered_until
            covered_until = last
    return total


def stated_duration_months(text: str) -> int | None:
    """Months of a duration written in words: ``2 years 3 months``, ``1.5 yrs``, ``8 months``."""
    patterns = _patterns()
    years = patterns.stated_years.search(text)
    months = patterns.stated_months.search(text)
    if years is None and months is None:
        return None
    total = 0
    if years is not None:
        total += int(years.group(1)) * 12 + round(int(years.group(2) or 0) * 1.2)
    if months is not None:
        total += int(months.group(1))
    return total
