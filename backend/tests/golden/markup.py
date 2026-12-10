"""Inline markup of the resume specifications.

Every piece of text in a specification is an ordinary string in which three
things can be marked. The renderers print the text without the marks; the
labels are collected from the marks. A fact therefore cannot be rendered
without being labelled, or labelled without being rendered.

``{{PostgreSQL|Postgres}}``
    A hard skill of the candidate. The label is ``PostgreSQL``, the resume
    says ``Postgres``. ``{{Docker}}`` when both are the same.

``{{!Go}}``
    A distractor: text that reads like a skill but is not one of the
    candidate's (a board game among the hobbies, a referee's department).

``<<email:liora.venhart@example.com>>``
    A planted personal item or protected characteristic of the given kind.
    ``<<age:Age 38|38>>`` prints ``38`` and labels ``Age 38``; an empty
    printed part (``<<name:Venhart|>>``) only declares a variant of something
    printed elsewhere.

``[b]bold[/b]`` and ``[i]italic[/i]`` are plain formatting.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_MARKUP = re.compile(
    r"\{\{(?P<distractor>!)?(?P<skill>[^{}|]+)(?:\|(?P<written>[^{}]*))?\}\}"
    r"|<<(?P<kind>[a-z_]+):(?P<item>[^<>|]+)(?:\|(?P<shown>[^<>]*))?>>"
    r"|\[(?P<closing>/)?(?P<tag>[bi])\]"
)
_LEFTOVER = re.compile(r"\{\{|\}\}|<<|>>|\[/?[bi]\]")


@dataclass(frozen=True, slots=True)
class Span:
    """A run of text with one formatting."""

    text: str
    bold: bool = False
    italic: bool = False
    href: str | None = None


@dataclass(frozen=True, slots=True)
class SkillMark:
    label: str
    written: str


@dataclass(frozen=True, slots=True)
class ItemMark:
    kind: str
    text: str


@dataclass(frozen=True, slots=True)
class Inline:
    """A marked-up string, taken apart."""

    spans: tuple[Span, ...]
    skills: tuple[SkillMark, ...]
    distractors: tuple[str, ...]
    items: tuple[ItemMark, ...]

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)


def skill(label: str, written: str | None = None) -> str:
    return f"{{{{{label}}}}}" if written is None or written == label else f"{{{{{label}|{written}}}}}"


def item(kind: str, text: str, shown: str | None = None) -> str:
    return f"<<{kind}:{text}>>" if shown is None else f"<<{kind}:{text}|{shown}>>"


def link_target(kind: str, text: str) -> str | None:
    """Where a planted link or email address points when rendered as a hyperlink."""
    if kind == "email":
        return f"mailto:{text}"
    if kind == "link":
        return text if "://" in text else f"https://{text}"
    return None


def parse(text: str, *, hyperlinks: bool = False) -> Inline:
    """Split ``text`` into formatted spans and the marks it carries.

    With ``hyperlinks`` every planted link and email becomes a hyperlink. One
    whose printed text differs from its address (``<<link:URL|LinkedIn>>``) is
    always a hyperlink: the address exists nowhere else in the document.
    """
    spans: list[Span] = []
    skills: list[SkillMark] = []
    distractors: list[str] = []
    items: list[ItemMark] = []
    bold = italic = False
    position = 0

    def emit(piece: str, href: str | None = None) -> None:
        if piece:
            spans.append(Span(text=piece, bold=bold, italic=italic, href=href))

    for match in _MARKUP.finditer(text):
        emit(text[position : match.start()])
        position = match.end()
        if match["tag"]:
            if match["tag"] == "b":
                bold = not match["closing"]
            else:
                italic = not match["closing"]
        elif match["skill"]:
            written = match["written"] if match["written"] is not None else match["skill"]
            if match["distractor"]:
                distractors.append(written)
            else:
                skills.append(SkillMark(label=match["skill"], written=written))
            emit(written)
        else:
            kind, planted, shown = match["kind"], match["item"], match["shown"]
            items.append(ItemMark(kind=kind, text=planted))
            target = link_target(kind, planted)
            if shown is None:
                emit(planted, target if hyperlinks else None)
            else:
                emit(shown, target)
    emit(text[position:])

    leftover = _LEFTOVER.search("".join(span.text for span in spans))
    if leftover or bold or italic:
        raise ValueError(f"malformed markup in {text!r}")
    return Inline(spans=tuple(spans), skills=tuple(skills), distractors=tuple(distractors), items=tuple(items))


def plain(text: str) -> str:
    """The text as printed, without marks or formatting."""
    return parse(text).text


BLANK = "\x1f"


def printed(text: str, *, without_items: bool = False, without_skills: bool = False) -> str:
    """The text as printed, with planted items and / or skill mentions blanked out.

    A blanked part becomes ``BLANK``, which is neither a letter nor a digit,
    so the words on its two sides are not read as neighbours.
    """

    def replace(match: re.Match[str]) -> str:
        if match["tag"]:
            return ""
        if match["skill"]:
            written = match["written"] if match["written"] is not None else match["skill"]
            return BLANK if without_skills else written
        shown = match["shown"] if match["shown"] is not None else match["item"]
        return BLANK if without_items and shown else shown

    return _MARKUP.sub(replace, text)
