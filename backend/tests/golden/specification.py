"""Structured specifications of the synthetic resumes.

A ``ResumeSpec`` describes an invented person, an invented career and the way
the resume is laid out. Nothing here is taken from a real person: names,
employers, schools and addresses are made up, email addresses use the
reserved ``example.com`` / ``example.org`` domains and phone numbers use
ranges reserved for fiction.

Role dates are the truth the labels are computed from. A role given with
year precision (``start="2019"``) is printed with years only; its hidden
months are drawn from the fixed ``SEED`` so that nobody picks them by hand.
"""
from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass

from . import markup

REFERENCE_DATE = datetime.date(2026, 11, 15)
SEED = 2026

MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHS_LONG = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHS_MIXED = ("Jan", "Feb", "Mar", "Apr", "May", "June", "July", "Aug", "Sept", "Oct", "Nov", "Dec")
MONTHS_DOTTED = ("Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.", "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec.")

_MONTH_NAMES = {
    "Mon YYYY": MONTHS_SHORT,
    "MON YYYY": tuple(name.upper() for name in MONTHS_SHORT),
    "Month YYYY": MONTHS_LONG,
    "Mon/Sept YYYY": MONTHS_MIXED,
    "Mon. YYYY": MONTHS_DOTTED,
}


@dataclass(frozen=True, slots=True, order=True)
class YearMonth:
    year: int
    month: int

    @property
    def index(self) -> int:
        """Months since year 0, for arithmetic."""
        return self.year * 12 + self.month - 1

    @property
    def iso(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def months_inclusive(start: YearMonth, end: YearMonth) -> int:
    """Length of a period counting both end months: Jan 2020 - Mar 2020 is 3."""
    return end.index - start.index + 1


def hidden_month(spec_id: str, role_index: int, which: str, low: int, high: int) -> int:
    """Month of a year-only date, drawn uniformly from ``low..high`` by the seed."""
    digest = hashlib.sha256(f"{SEED}:{spec_id}:{role_index}:{which}".encode()).digest()
    return low + int.from_bytes(digest[:8], "big") % (high - low + 1)


@dataclass(frozen=True, slots=True)
class RoleTruth:
    """True dates of a role; ``end`` is ``None`` while the role is ongoing."""

    start: YearMonth
    end: YearMonth | None
    year_only: bool
    duration_months: int


@dataclass(frozen=True, slots=True)
class DateStyle:
    """How a role's period is written.

    ``month`` is one of ``Mon YYYY``, ``MON YYYY``, ``Month YYYY``,
    ``Mon/Sept YYYY``, ``Mon. YYYY``, ``MM/YYYY``, ``MM.YYYY`` and
    ``YYYY-MM``. ``ongoing`` is the template of a role without an end, for
    example ``since {start}`` or ``{start} to date``.
    """

    month: str = "Mon YYYY"
    separator: str = " \N{EN DASH} "
    present: str = "Present"
    ongoing: str = "{start}{separator}{present}"
    with_duration: bool = False

    def point(self, value: YearMonth, *, year_only: bool) -> str:
        if year_only:
            return f"{value.year:04d}"
        if self.month == "MM/YYYY":
            return f"{value.month:02d}/{value.year:04d}"
        if self.month == "MM.YYYY":
            return f"{value.month:02d}.{value.year:04d}"
        if self.month == "YYYY-MM":
            return value.iso
        return f"{_MONTH_NAMES[self.month][value.month - 1]} {value.year:04d}"

    def period(self, truth: RoleTruth) -> str:
        start = self.point(truth.start, year_only=truth.year_only)
        if truth.end is None:
            text = self.ongoing.format(start=start, separator=self.separator, present=self.present)
        else:
            end = self.point(truth.end, year_only=truth.year_only)
            text = start if end == start else f"{start}{self.separator}{end}"
        if self.with_duration:
            text += f" ({duration_words(truth.duration_months)})"
        return text


def duration_words(months: int) -> str:
    """A length in words, the way profile exports print it: ``2 years 3 months``."""
    years, rest = divmod(months, 12)
    parts = []
    if years:
        parts.append(f"{years} year{'s' if years != 1 else ''}")
    if rest:
        parts.append(f"{rest} month{'s' if rest != 1 else ''}")
    return " ".join(parts)


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """One job.

    ``start`` and ``end`` are ``YYYY-MM``, or ``YYYY`` when the resume shows
    years only; ``end`` is ``None`` for an ongoing role. Text fields carry
    inline markup (see ``markup``).
    """

    title: str
    employer: str
    start: str
    end: str | None = None
    location: str = ""
    bullets: tuple[str, ...] = ()
    prose: str = ""
    dates: DateStyle | None = None


@dataclass(frozen=True, slots=True)
class Link:
    """A profile or portfolio link.

    With ``text`` the resume prints that word and keeps the address only as
    the hyperlink target. ``handle`` is the account name inside the address;
    it is checked on its own.
    """

    url: str
    text: str | None = None
    handle: str | None = None
    label: str = ""

    def marked(self) -> str:
        declared = markup.item("handle", self.handle, "") if self.handle else ""
        return markup.item("link", self.url, self.text) + declared


@dataclass(frozen=True, slots=True)
class Detail:
    """A line of personal details: a birth date or a protected characteristic.

    ``item`` is what must not survive parsing when the bare ``value`` would
    be ambiguous (``Age 38`` rather than ``38``); ``also`` lists further forms
    of the same fact, such as the birth year on its own.
    """

    kind: str
    label: str
    value: str
    item: str | None = None
    also: tuple[str, ...] = ()

    def marked_value(self) -> str:
        shown = None if self.item is None else self.value
        declared = "".join(markup.item(self.kind, extra, "") for extra in self.also)
        return markup.item(self.kind, self.item or self.value, shown) + declared


@dataclass(frozen=True, slots=True)
class Person:
    """The invented candidate. ``address`` lines are written with markup."""

    name: str
    given: str
    family: str
    email: str
    phone: str
    location: str = ""
    address: tuple[str, ...] = ()
    links: tuple[Link, ...] = ()
    details: tuple[Detail, ...] = ()
    suffix: str = ""

    def marked_name(self, shown: str | None = None) -> str:
        """The name as printed; the given and family names are declared as variants."""
        variants = "".join(markup.item("name", part, "") for part in (self.given, self.family))
        return markup.item("name", shown or self.name) + variants

    def marked_email(self) -> str:
        return marked_email(self.email)

    def marked_phone(self) -> str:
        return markup.item("phone", self.phone)


def marked_email(address: str) -> str:
    """An email address; its local part is declared as a handle of its own."""
    return markup.item("email", address) + markup.item("handle", address.split("@", 1)[0], "")


@dataclass(frozen=True, slots=True)
class Referee:
    """Somebody else's personal data, as found in a References section."""

    name: str
    given: str
    family: str
    position: str
    email: str = ""
    phone: str = ""

    def marked_name(self) -> str:
        variants = "".join(markup.item("name", part, "") for part in (self.given, self.family))
        return markup.item("name", self.name) + variants


@dataclass(frozen=True, slots=True)
class SkillGroup:
    name: str
    items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EducationSpec:
    degree: str
    school: str
    years: str = ""
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Extra:
    """A further section (certifications, languages, interests ...).

    ``form`` is ``bullets``, ``lines`` (one paragraph each) or ``inline``
    (joined into one paragraph).
    """

    key: str
    lines: tuple[str, ...]
    form: str = "bullets"


@dataclass(frozen=True, slots=True)
class LayoutStyle:
    """Everything about how a resume looks; see ``layouts`` for the values."""

    kind: str = "single"
    page: str = "A4"
    font: str = "sans"
    contact: str = "centered"
    contact_separator: str = " | "
    contact_labels: tuple[str, str, str] = ("Address", "Phone", "Email")
    order: tuple[str, ...] = ("summary", "skills", "experience", "education")
    sidebar: tuple[str, ...] = ()
    sidebar_side: str = "left"
    headings: tuple[tuple[str, str], ...] = ()
    heading_case: str = "upper"
    heading_mode: str = "style"
    role: str = "title_line"
    role_body: str = "bullets"
    role_order: str = "recent_first"
    table_form: str = "columns"
    bullet: str = "\N{BULLET}"
    bullet_mode: str = "list"
    skills: str = "comma"
    education: str = "one_line"
    dates: DateStyle = DateStyle()
    header: str = ""
    footer: str = ""
    running_first: bool = True
    hyperlinks: bool = False
    meta_title: str = ""
    meta_author: str = ""


@dataclass(frozen=True, slots=True)
class ResumeSpec:
    id: str
    split: str
    fmt: str
    domain: str
    person: Person
    roles: tuple[RoleSpec, ...]
    style: LayoutStyle
    tagline: str = ""
    summary: str = ""
    skills: tuple[SkillGroup, ...] = ()
    education: tuple[EducationSpec, ...] = ()
    extras: tuple[Extra, ...] = ()
    referees: tuple[Referee, ...] = ()
    references_note: str = ""
    features: tuple[str, ...] = ()

    @property
    def file(self) -> str:
        return f"resumes/{self.split}/{self.id}_{self.domain}.{self.fmt}"

    def role_truths(self) -> tuple[RoleTruth, ...]:
        return tuple(resolve_role(role, self.id, index) for index, role in enumerate(self.roles))

    def date_style(self, role: RoleSpec) -> DateStyle:
        return role.dates or self.style.dates


def resolve_role(role: RoleSpec, spec_id: str, role_index: int) -> RoleTruth:
    """True dates and duration of a role, to ``REFERENCE_DATE`` when it is ongoing."""
    reference = YearMonth(REFERENCE_DATE.year, REFERENCE_DATE.month)
    year_only = len(role.start) == 4
    if role.end is not None and (len(role.end) == 4) != year_only:
        raise ValueError(f"{spec_id}: role {role.title!r} mixes year and month precision")

    if year_only:
        start_year = int(role.start)
        last = reference.month if start_year == reference.year else 12
        start = YearMonth(start_year, hidden_month(spec_id, role_index, "start", 1, last))
    else:
        start = _parse_month(role.start)

    if role.end is None:
        end = None
        effective_end = reference
    elif year_only:
        end_year = int(role.end)
        first = start.month if end_year == start.year else 1
        last = reference.month if end_year == reference.year else 12
        end = effective_end = YearMonth(end_year, hidden_month(spec_id, role_index, "end", first, last))
    else:
        end = effective_end = _parse_month(role.end)

    if not start <= effective_end <= reference:
        raise ValueError(f"{spec_id}: role {role.title!r} has impossible dates")
    return RoleTruth(
        start=start,
        end=end,
        year_only=year_only,
        duration_months=months_inclusive(start, effective_end),
    )


def _parse_month(text: str) -> YearMonth:
    year, month = text.split("-")
    value = YearMonth(int(year), int(month))
    if not 1 <= value.month <= 12:
        raise ValueError(f"not a month: {text!r}")
    return value
