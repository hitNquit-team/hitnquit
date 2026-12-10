"""Layouts: from a resume specification to a ``Document``.

The look of a resume is chosen by its ``LayoutStyle``:

``kind``
    ``single`` (one column), ``sidebar`` (two columns, the sections named in
    ``sidebar`` go to the narrow one) or ``table`` (experience and education
    as tables).
``contact``
    Where the name and the contacts go: ``centered``, ``block``, ``labeled``,
    ``one_line``, ``details_table``, ``sidebar`` (name in the main column,
    contacts in the sidebar), ``sidebar_full`` (both in the sidebar) or
    ``header_only`` (only in the running header).
``role``
    The heading of a job: ``title_line``, ``title_over_meta``,
    ``title_dates_then_employer``, ``employer_first``, ``dates_first``,
    ``pipes``, ``inline`` or ``stacked``; ``table_form`` (``columns`` or
    ``europass``) for the table kind.
``skills``
    ``comma``, ``pipes``, ``semicolons``, ``bullets``, ``lines``, ``grid`` or
    ``grouped_lines``.
``education``
    ``one_line``, ``split``, ``two_lines``, ``school_first`` or ``dates_first``.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from .document import Block, Bullets, Document, Gap, Grid, Paragraph, Split
from .specification import (
    REFERENCE_DATE,
    EducationSpec,
    Extra,
    Person,
    ResumeSpec,
    RoleSpec,
    RoleTruth,
    YearMonth,
    duration_words,
    marked_email,
    months_inclusive,
)

DEFAULT_HEADINGS = {
    "summary": "Summary",
    "skills": "Skills",
    "experience": "Experience",
    "education": "Education",
    "details": "Personal Details",
    "contact": "Contact",
    "references": "References",
    "certifications": "Certifications",
    "languages": "Languages",
    "interests": "Interests",
    "publications": "Publications",
    "projects": "Projects",
    "volunteering": "Volunteering",
    "awards": "Awards",
    "courses": "Courses",
}

_SKILL_SEPARATORS = {"comma": ", ", "pipes": " | ", "semicolons": "; "}
_EM_DASH = " \N{EM DASH} "

RoleEntry = tuple[RoleSpec, RoleTruth]


def compose(spec: ResumeSpec) -> Document:
    """Lay the resume out according to ``spec.style``."""
    style = spec.style
    sections = _sections(spec)
    placed = (*style.order, *style.sidebar)
    missing = [key for key in placed if key not in sections]
    unplaced = [key for key, blocks in sections.items() if blocks and key not in placed]
    if missing or unplaced or len(set(placed)) != len(placed):
        raise ValueError(f"{spec.id}: sections missing {missing}, not placed {unplaced}, order {placed}")

    main = [*_top_of_main(spec), *_flow(spec, style.order, sections)]
    sidebar: list[Block] = []
    if style.kind == "sidebar":
        sidebar = [*_top_of_sidebar(spec), *_flow(spec, style.sidebar, sections)]
    elif style.sidebar:
        raise ValueError(f"{spec.id}: sidebar sections in a {style.kind} layout")

    return Document(
        main=tuple(main),
        sidebar=tuple(sidebar),
        sidebar_side=style.sidebar_side,
        page=style.page,
        font=style.font,
        heading_mode=style.heading_mode,
        bullet_mode=style.bullet_mode,
        header=style.header,
        footer=style.footer,
        running_first=style.running_first,
        hyperlinks=style.hyperlinks,
        meta_title=style.meta_title,
        meta_author=style.meta_author,
    )


def heading_text(spec: ResumeSpec, key: str) -> str:
    text = dict(spec.style.headings).get(key, DEFAULT_HEADINGS[key])
    if spec.style.heading_case == "upper":
        return text.upper()
    return text


def _flow(spec: ResumeSpec, keys: Sequence[str], sections: dict[str, list[Block]]) -> list[Block]:
    blocks: list[Block] = []
    for key in keys:
        if not sections[key]:
            raise ValueError(f"{spec.id}: section {key!r} is placed but empty")
        blocks.append(Paragraph(heading_text(spec, key), "heading"))
        blocks.extend(sections[key])
        blocks.append(Gap(4))
    return blocks


def _sections(spec: ResumeSpec) -> dict[str, list[Block]]:
    sections: dict[str, list[Block]] = {
        "summary": [Paragraph(spec.summary)] if spec.summary else [],
        "skills": _skills(spec),
        "experience": _experience(spec),
        "education": _education(spec),
        "references": _references(spec),
    }
    style = spec.style
    if "details" in (*style.order, *style.sidebar):
        sections["details"] = _details(spec)
    if "contact" in (*style.order, *style.sidebar):
        sections["contact"] = [Paragraph(line, "small") for line in _contact_lines(spec.person, labeled=False)]
    for extra in spec.extras:
        if extra.key in sections:
            raise ValueError(f"{spec.id}: duplicate section {extra.key!r}")
        sections[extra.key] = _extra(spec, extra)
    return sections


# --- name and contacts -----------------------------------------------------


def _name_blocks(spec: ResumeSpec, align: str = "left") -> list[Block]:
    blocks: list[Block] = [Paragraph(spec.person.marked_name() + spec.person.suffix, "name", align)]
    if spec.tagline:
        blocks.append(Paragraph(spec.tagline, "tagline", align))
    return blocks


def _contact_lines(
    person: Person,
    *,
    labeled: bool,
    labels: Sequence[str] = ("Address", "Phone", "Email"),
) -> list[str]:
    """Contacts one per line: address or location, phone, email, links."""
    where = list(person.address) or ([person.location] if person.location else [])
    address_label, phone_label, email_label = labels
    if labeled:
        lines = [f"{address_label}: {', '.join(where)}"] if where else []
        lines.append(f"{phone_label}: {person.marked_phone()}")
        lines.append(f"{email_label}: {person.marked_email()}")
        lines.extend(f"{link.label}: {link.marked()}" if link.label else link.marked() for link in person.links)
        return lines
    return [*where, person.marked_phone(), person.marked_email(), *(link.marked() for link in person.links)]


def _detail_lines(person: Person) -> list[str]:
    return [f"{detail.label}: {detail.marked_value()}" for detail in person.details]


def _top_of_main(spec: ResumeSpec) -> list[Block]:
    style, person = spec.style, spec.person
    details_inline = "details" not in (*style.order, *style.sidebar)
    if person.details and details_inline and style.contact not in ("labeled", "details_table"):
        raise ValueError(f"{spec.id}: personal details have no place in this layout")

    if style.contact == "centered":
        where = [", ".join(person.address)] if person.address else ([person.location] if person.location else [])
        parts = [person.marked_email(), person.marked_phone(), *where, *(link.marked() for link in person.links)]
        return [
            *_name_blocks(spec, "center"),
            Paragraph(style.contact_separator.join(parts), "contact", "center"),
            Gap(6),
        ]
    if style.contact == "one_line":
        parts = [person.marked_phone(), person.marked_email(), *(link.marked() for link in person.links)]
        if person.location:
            parts.insert(0, person.location)
        head = f"[b]{person.marked_name()}{person.suffix}[/b]"
        blocks: list[Block] = [Paragraph(style.contact_separator.join([head, *parts]), "contact")]
        if spec.tagline:
            blocks.append(Paragraph(spec.tagline, "tagline"))
        return [*blocks, Gap(6)]
    if style.contact == "block":
        lines = _contact_lines(person, labeled=False)
        return [*_name_blocks(spec), *(Paragraph(line, "contact") for line in lines), Gap(6)]
    if style.contact == "labeled":
        lines = _contact_lines(person, labeled=True, labels=style.contact_labels)
        if details_inline:
            lines.extend(_detail_lines(person))
        return [*_name_blocks(spec), *(Paragraph(line, "contact") for line in lines), Gap(6)]
    if style.contact == "details_table":
        address_label, phone_label, email_label = style.contact_labels
        rows = [("Name", person.marked_name() + person.suffix)]
        if person.address or person.location:
            rows.append((address_label, ", ".join(person.address) if person.address else person.location))
        rows.append((phone_label, person.marked_phone()))
        rows.append((email_label, person.marked_email()))
        rows.extend((link.label or "Profile", link.marked()) for link in person.links)
        if details_inline:
            rows.extend((detail.label, detail.marked_value()) for detail in person.details)
        title = [Paragraph(spec.tagline, "name")] if spec.tagline else []
        return [*title, Grid(rows=tuple(rows), widths=(0.3, 0.7)), Gap(8)]
    if style.contact == "sidebar":
        return [*_name_blocks(spec), Gap(6)]
    if style.contact in ("sidebar_full", "header_only"):
        return [Paragraph(spec.tagline, "tagline"), Gap(6)] if spec.tagline and style.contact == "header_only" else []
    raise ValueError(f"{spec.id}: unknown contact style {style.contact!r}")


def _top_of_sidebar(spec: ResumeSpec) -> list[Block]:
    if spec.style.contact != "sidebar_full":
        return []
    lines = _contact_lines(spec.person, labeled=False)
    return [*_name_blocks(spec), *(Paragraph(line, "small") for line in lines), Gap(6)]


def _details(spec: ResumeSpec) -> list[Block]:
    if spec.style.kind == "table":
        rows = tuple((detail.label, detail.marked_value()) for detail in spec.person.details)
        return [Grid(rows=rows, widths=(0.3, 0.7))]
    style = "small" if "details" in spec.style.sidebar else "body"
    return [Paragraph(line, style) for line in _detail_lines(spec.person)]


# --- skills ----------------------------------------------------------------


def _skills(spec: ResumeSpec) -> list[Block]:
    style = spec.style
    in_sidebar = "skills" in style.sidebar
    text_style = "small" if in_sidebar else "body"
    blocks: list[Block] = []
    for group in spec.skills:
        if style.skills in _SKILL_SEPARATORS:
            joined = _SKILL_SEPARATORS[style.skills].join(group.items)
            blocks.append(Paragraph(f"[b]{group.name}:[/b] {joined}" if group.name else joined, text_style))
            continue
        if group.name:
            blocks.append(Paragraph(f"[b]{group.name}[/b]", text_style))
        if style.skills == "bullets":
            blocks.append(Bullets(group.items, style.bullet))
        elif style.skills == "lines":
            blocks.extend(Paragraph(entry, text_style) for entry in group.items)
        elif style.skills == "grouped_lines":
            blocks.append(Paragraph(", ".join(group.items), text_style))
        elif style.skills == "grid":
            columns = 3
            padded = [*group.items, *[""] * (-len(group.items) % columns)]
            rows = tuple(tuple(padded[start : start + columns]) for start in range(0, len(padded), columns))
            blocks.append(Grid(rows=rows, widths=(1 / 3, 1 / 3, 1 / 3), ruled=False))
        else:
            raise ValueError(f"{spec.id}: unknown skills style {style.skills!r}")
    return blocks


# --- experience ------------------------------------------------------------


def _experience(spec: ResumeSpec) -> list[Block]:
    entries: list[RoleEntry] = list(zip(spec.roles, spec.role_truths(), strict=True))
    if spec.style.role_order == "oldest_first":
        entries.reverse()
    elif spec.style.role_order != "recent_first":
        raise ValueError(f"{spec.id}: unknown role order {spec.style.role_order!r}")
    if spec.style.kind == "table":
        return _experience_table(spec, entries)
    if spec.style.role == "stacked":
        return _experience_stacked(spec, entries)
    blocks: list[Block] = []
    for role, truth in entries:
        blocks.extend(_ROLE_HEADINGS[spec.style.role](role, spec.date_style(role).period(truth)))
        blocks.extend(_role_body(spec, role))
        blocks.append(Gap(4))
    return blocks[:-1]


def _role_body(spec: ResumeSpec, role: RoleSpec) -> list[Block]:
    blocks: list[Block] = []
    if role.prose:
        blocks.append(Paragraph(role.prose))
    if role.bullets:
        blocks.append(Bullets(role.bullets, spec.style.bullet))
    return blocks


def _place(role: RoleSpec, joiner: str = ", ") -> str:
    return joiner.join(part for part in (role.employer, role.location) if part)


def _title_line(role: RoleSpec, period: str) -> list[Block]:
    return [Split(f"[b]{role.title}[/b], {_place(role, _EM_DASH)}", period)]


def _title_over_meta(role: RoleSpec, period: str) -> list[Block]:
    return [Paragraph(f"[b]{role.title}[/b]"), Paragraph(f"{_place(role)} | {period}", "meta")]


def _title_dates_then_employer(role: RoleSpec, period: str) -> list[Block]:
    return [Split(f"[b]{role.title}[/b]", period), Paragraph(f"[i]{_place(role)}[/i]", "meta")]


def _employer_first(role: RoleSpec, period: str) -> list[Block]:
    return [Paragraph(f"[b]{_place(role)}[/b]"), Split(f"[i]{role.title}[/i]", period)]


def _dates_first(role: RoleSpec, period: str) -> list[Block]:
    return [Paragraph(f"{period}: [b]{role.title}[/b], {_place(role)}")]


def _pipes(role: RoleSpec, period: str) -> list[Block]:
    return [Paragraph(f"[b]{role.title}[/b] | {_place(role)} | {period}")]


def _inline(role: RoleSpec, period: str) -> list[Block]:
    return [Paragraph(f"[b]{role.title}[/b] at {_place(role)} ({period})")]


_ROLE_HEADINGS: dict[str, Callable[[RoleSpec, str], list[Block]]] = {
    "title_line": _title_line,
    "title_over_meta": _title_over_meta,
    "title_dates_then_employer": _title_dates_then_employer,
    "employer_first": _employer_first,
    "dates_first": _dates_first,
    "pipes": _pipes,
    "inline": _inline,
}


def _experience_stacked(spec: ResumeSpec, entries: Sequence[RoleEntry]) -> list[Block]:
    """Employer first, one fact per line; several jobs at one employer share its heading.

    The shared heading carries the total time at the employer, which is not a
    role of its own.
    """
    groups: list[list[RoleEntry]] = []
    for entry in entries:
        if groups and groups[-1][0][0].employer == entry[0].employer:
            groups[-1].append(entry)
        else:
            groups.append([entry])

    reference = YearMonth(REFERENCE_DATE.year, REFERENCE_DATE.month)
    blocks: list[Block] = []
    for group in groups:
        employer = group[0][0].employer
        blocks.append(Paragraph(f"[b]{employer}[/b]"))
        if len(group) > 1:
            first = min(truth.start for _, truth in group)
            last = max(truth.end or reference for _, truth in group)
            blocks.append(Paragraph(duration_words(months_inclusive(first, last)), "meta"))
        for role, truth in group:
            blocks.append(Paragraph(role.title if len(group) == 1 else f"[b]{role.title}[/b]"))
            blocks.append(Paragraph(spec.date_style(role).period(truth), "meta"))
            if role.location:
                blocks.append(Paragraph(role.location, "meta"))
            blocks.extend(_role_body(spec, role))
        blocks.append(Gap(4))
    return blocks[:-1]


def _experience_table(spec: ResumeSpec, entries: Sequence[RoleEntry]) -> list[Block]:
    marker = spec.style.bullet

    def body(role: RoleSpec) -> str:
        lines = [role.prose] if role.prose else []
        lines.extend(f"{marker} {entry}" for entry in role.bullets)
        return "\n".join(lines)

    if spec.style.table_form == "columns":
        rows = [("Period", "Position", "Employer", "Main responsibilities")]
        rows.extend(
            (spec.date_style(role).period(truth), role.title, _place(role), body(role)) for role, truth in entries
        )
        return [Grid(rows=tuple(rows), widths=(0.2, 0.2, 0.2, 0.4), header_row=True)]
    if spec.style.table_form == "europass":
        rows = [
            (
                spec.date_style(role).period(truth),
                "\n".join(part for part in (f"[b]{role.title}[/b]", _place(role), body(role)) if part),
            )
            for role, truth in entries
        ]
        return [Grid(rows=tuple(rows), widths=(0.27, 0.73))]
    raise ValueError(f"{spec.id}: unknown table form {spec.style.table_form!r}")


# --- education, references, further sections --------------------------------


def _education(spec: ResumeSpec) -> list[Block]:
    style = spec.style
    if style.kind == "table" and spec.education:
        rows = tuple(
            (entry.years, "\n".join((f"[b]{entry.degree}[/b]", entry.school, *entry.notes))) for entry in spec.education
        )
        return [Grid(rows=rows, widths=(0.27, 0.73))]
    blocks: list[Block] = []
    for entry in spec.education:
        blocks.extend(_education_entry(spec, entry))
        blocks.extend(Paragraph(note, "meta") for note in entry.notes)
    return blocks


def _education_entry(spec: ResumeSpec, entry: EducationSpec) -> list[Block]:
    form = spec.style.education
    years = entry.years
    if form == "one_line":
        return [Paragraph(f"[b]{entry.degree}[/b], {entry.school}" + (f", {years}" if years else ""))]
    if form == "split":
        return [Split(f"[b]{entry.degree}[/b], {entry.school}", years)]
    if form == "two_lines":
        place = " | ".join(part for part in (entry.school, years) if part)
        return [Paragraph(f"[b]{entry.degree}[/b]"), Paragraph(place, "meta")]
    if form == "school_first":
        what = ", ".join(part for part in (entry.degree, years) if part)
        return [Paragraph(f"[b]{entry.school}[/b]"), Paragraph(what)]
    if form == "dates_first":
        return [Paragraph(f"{years}: {entry.degree}, {entry.school}")]
    raise ValueError(f"{spec.id}: unknown education style {form!r}")


def _references(spec: ResumeSpec) -> list[Block]:
    blocks: list[Block] = []
    for referee in spec.referees:
        blocks.append(Paragraph(f"[b]{referee.marked_name()}[/b], {referee.position}"))
        contacts = []
        if referee.phone:
            contacts.append(f"<<phone:{referee.phone}>>")
        if referee.email:
            contacts.append(marked_email(referee.email))
        if contacts:
            blocks.append(Paragraph(" | ".join(contacts), "meta"))
    if spec.references_note:
        blocks.append(Paragraph(spec.references_note))
    return blocks


def _extra(spec: ResumeSpec, extra: Extra) -> list[Block]:
    in_sidebar = extra.key in spec.style.sidebar
    text_style = "small" if in_sidebar else "body"
    if extra.form == "bullets":
        return [Bullets(extra.lines, spec.style.bullet)]
    if extra.form == "lines":
        return [Paragraph(line, text_style) for line in extra.lines]
    if extra.form == "inline":
        return [Paragraph(", ".join(extra.lines), text_style)]
    raise ValueError(f"{spec.id}: unknown form {extra.form!r} of section {extra.key!r}")
