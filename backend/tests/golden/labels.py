"""Labels of a resume and the checks that keep labels and documents in step.

Labels are collected from the marks in the laid-out document, never typed
separately, and then checked from three sides:

* ``check_resume`` - the specification itself: every planted item is really
  printed, nothing planted collides with ordinary text, no unmarked contact
  detail slipped in, contacts are fictional;
* ``check_vocabulary`` - across resumes: a phrase labelled as a skill in one
  resume is not left unlabelled in another;
* ``check_rendered`` - the rendered file, read back with pypdf / python-docx,
  says what the labels claim.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from . import markup, reading
from .document import PAGE_COUNT, PAGE_NUMBER, Document
from .evaluation import PlantedItem, find_leaks
from .specification import REFERENCE_DATE, ResumeSpec, YearMonth

MIME_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
PERSONAL_LISTS = {
    "name": "names",
    "email": "emails",
    "phone": "phones",
    "address": "addresses",
    "birth_date": "birth_dates",
    "link": "links",
    "handle": "handles",
}
EMAIL_DOMAINS = ("@example.com", "@example.org")
# Digit runs of the ranges reserved for fiction that the set draws its phone numbers from:
# North America 555-01xx, UK (Ofcom drama numbers), Germany, Ireland, Australia.
FICTIONAL_PHONE_MARKS = ("55501", "79460", "4960", "7700900", "23125", "2091", "5550", "0491570")

_EMAIL_LIKE = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
_LINK_LIKE = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|org)\b", re.IGNORECASE)
_PHONE_LIKE = re.compile(r"\d{7,}|\(\d{2,5}\)\s?\d|\b\d{3}[-.\s]\d{3,4}[-.\s]\d{3,4}\b")
_DIGIT_GROUPS = re.compile(r"\+?\d[\d ().-]{7,}\d")
_PHONE_DIGITS = 9


def flat_text(document: Document, *, without_items: bool = False, without_skills: bool = False) -> str:
    """Printed text of the whole document, running lines included, one string per line."""
    lines = (
        markup.printed(text, without_items=without_items, without_skills=without_skills) for text in document.texts()
    )
    return "\n".join(line.replace(PAGE_NUMBER, "1").replace(PAGE_COUNT, "1") for line in lines)


def planted_items(document: Document) -> list[PlantedItem]:
    """Everything planted in the document, once each, in order of first appearance."""
    seen: dict[tuple[str, str], PlantedItem] = {}
    for text in document.texts():
        for mark in markup.parse(text).items:
            category = "personal_data" if mark.kind in PERSONAL_LISTS else "protected"
            kind = PERSONAL_LISTS.get(mark.kind, mark.kind)
            seen.setdefault((kind, mark.text), PlantedItem(category=category, kind=kind, text=mark.text))
    return list(seen.values())


def build_label(spec: ResumeSpec, document: Document) -> dict[str, Any]:
    """The labels entry of one resume, ready for JSON."""
    mentions: dict[str, list[str]] = {}
    distractors: list[str] = []
    for text in document.texts():
        inline = markup.parse(text)
        for mark in inline.skills:
            forms = mentions.setdefault(mark.label, [])
            if mark.written not in forms:
                forms.append(mark.written)
        distractors.extend(word for word in inline.distractors if word not in distractors)
    names = sorted(mentions, key=lambda name: (name.casefold(), name))

    items = planted_items(document)
    visible = flat_text(document)
    hidden = [item.text for item in items if not find_leaks([item], {"text": visible})]
    grouped: dict[str, dict[str, list[str]]] = {"personal_data": {name: [] for name in PERSONAL_LISTS.values()}}
    grouped["protected"] = {}
    for item in items:
        grouped[item.category].setdefault(item.kind, []).append(item.text)

    return {
        "id": spec.id,
        "file": spec.file,
        "format": spec.fmt,
        "mime_type": MIME_TYPES[spec.fmt],
        "split": spec.split,
        "domain": spec.domain,
        "layout": spec.style.kind,
        "features": list(spec.features),
        "hard_skills": names,
        "skill_mentions": {name: mentions[name] for name in names},
        "distractors": distractors,
        "roles": _role_labels(spec),
        "personal_data": grouped["personal_data"],
        "protected": grouped["protected"],
        "not_in_text": hidden,
    }


def _role_labels(spec: ResumeSpec) -> list[dict[str, Any]]:
    """Roles most recent first: ongoing ones, then by end and by start, latest first."""
    reference = YearMonth(REFERENCE_DATE.year, REFERENCE_DATE.month)
    entries = list(zip(spec.roles, spec.role_truths(), strict=True))
    order = sorted(
        range(len(entries)),
        key=lambda index: (
            entries[index][1].end is not None,
            -(entries[index][1].end or reference).index,
            -entries[index][1].start.index,
            index,
        ),
    )
    labels = []
    for index in order:
        role, truth = entries[index]
        labels.append(
            {
                "title": role.title,
                "employer": markup.plain(role.employer),
                "start": truth.start.iso,
                "end": truth.end.iso if truth.end else None,
                "ongoing": truth.end is None,
                "duration_months": truth.duration_months,
                "dates_shown": "year" if truth.year_only else "month",
                "date_text": spec.date_style(role).period(truth),
            }
        )
    return labels


def _squash(text: str) -> str:
    return " ".join(text.split())


def check_resume(spec: ResumeSpec, document: Document, label: dict[str, Any]) -> list[str]:
    """Problems of one specification; an empty list when it is sound."""
    problems = []
    items = planted_items(document)

    # Only an address behind a hyperlink, and the account name inside it, may be absent from the page.
    behind_links = {*label["personal_data"]["links"], *label["personal_data"]["handles"]}
    for text in label["not_in_text"]:
        if text not in behind_links:
            problems.append(f"planted but never printed: {text!r}")

    without_items = flat_text(document, without_items=True)
    for leak in find_leaks(items, {"text": without_items}):
        problems.append(f"{leak.item.kind} {leak.item.text!r} also occurs in ordinary text")
    for pattern, what in ((_EMAIL_LIKE, "email"), (_LINK_LIKE, "link"), (_PHONE_LIKE, "phone")):
        for match in pattern.finditer(without_items):
            problems.append(f"unmarked {what}-like text: {match.group(0)!r}")
    # Numbers written in groups (0161 496 0173): long enough to be a phone number, too long for a range of years.
    for match in _DIGIT_GROUPS.finditer(without_items):
        if sum(ch.isdigit() for ch in match.group(0)) >= _PHONE_DIGITS and not _PHONE_LIKE.search(match.group(0)):
            problems.append(f"unmarked phone-like text: {match.group(0)!r}")

    for address in label["personal_data"]["emails"]:
        if not address.endswith(EMAIL_DOMAINS):
            problems.append(f"email outside the reserved domains: {address!r}")
    for number in label["personal_data"]["phones"]:
        digits = "".join(ch for ch in number if ch.isdigit())
        if not any(mark in digits for mark in FICTIONAL_PHONE_MARKS):
            problems.append(f"phone number outside the ranges reserved for fiction: {number!r}")

    printed = _squash(flat_text(document))
    for role in label["roles"]:
        for key in ("title", "date_text"):
            if _squash(role[key]) not in printed:
                problems.append(f"role {key} is not printed: {role[key]!r}")
    if not label["hard_skills"] or not label["roles"] or not label["personal_data"]["names"]:
        problems.append("a resume needs skills, roles and a name")
    return [f"{spec.id}: {problem}" for problem in problems]


def check_vocabulary(entries: Sequence[tuple[ResumeSpec, Document, dict[str, Any]]]) -> list[str]:
    """Cross-resume consistency of the skill labels.

    Every spelling marked as a skill anywhere becomes part of one vocabulary.
    A spelling must always mean the same skill, and wherever it occurs in a
    resume outside a mark, that resume must carry the skill (or mark the
    words as a distractor) - otherwise the labels would be incomplete in a
    way that depends on which resume one reads.
    """
    problems = []
    vocabulary: dict[str, str] = {}
    for _, _, label in entries:
        for name, forms in label["skill_mentions"].items():
            for form in (name, *forms):
                known = vocabulary.setdefault(form.casefold(), name)
                if known != name:
                    problems.append(f"{form!r} is labelled both {known!r} and {name!r}")

    # Forms are case-folded, so the text is too; the substring test spares most of the regex searches.
    patterns = {form: re.compile(rf"(?<![^\W_]){re.escape(form)}(?![^\W_])") for form in sorted(vocabulary)}
    for spec, document, label in entries:
        unmarked = flat_text(document, without_skills=True).casefold()
        for form, pattern in patterns.items():
            if vocabulary[form] in label["skill_mentions"] or form not in unmarked:
                continue
            if pattern.search(unmarked):
                problems.append(f"{spec.id}: {form!r} is printed but {vocabulary[form]!r} is not labelled")
    return sorted(set(problems))


def check_rendered(label: dict[str, Any], data: bytes) -> list[str]:
    """Problems of a rendered file against its labels, read back as a parser would read it."""
    fmt = label["format"]
    text = reading.visible_text(data, fmt)
    squashed = _squash(text)
    problems = []
    for name, forms in label["skill_mentions"].items():
        for form in forms:
            if _squash(form) not in squashed:
                problems.append(f"skill {name!r} is not readable as {form!r}")
    for role in label["roles"]:
        for key in ("title", "date_text"):
            if _squash(role[key]) not in squashed:
                problems.append(f"role {key} is not readable: {role[key]!r}")

    hidden_names = set(label["not_in_text"])
    out_of_sight = reading.hidden_text(data, fmt)
    for item in _label_items(label):
        if item.text in hidden_names:
            if item.text not in out_of_sight:
                problems.append(f"hidden {item.kind} {item.text!r} is not in the file")
            if find_leaks([item], {"text": text}):
                problems.append(f"hidden {item.kind} {item.text!r} is readable in the text")
        elif not find_leaks([item], {"text": text}):
            problems.append(f"planted {item.kind} {item.text!r} is not readable")
    return [f"{label['id']}: {problem}" for problem in problems]


def _label_items(label: dict[str, Any]) -> Iterable[PlantedItem]:
    for category in ("personal_data", "protected"):
        for kind, texts in label[category].items():
            for text in texts:
                yield PlantedItem(category=category, kind=kind, text=text)
