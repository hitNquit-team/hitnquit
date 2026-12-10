"""Format-neutral description of a laid-out resume.

``layouts`` turns a specification into a ``Document``; ``render_pdf`` and
``render_docx`` turn a ``Document`` into bytes. All text still carries the
inline markup, so the labels can be collected from exactly what is printed.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from . import markup

PAGE_NUMBER = "#PAGE#"
PAGE_COUNT = "#PAGES#"


@dataclass(frozen=True, slots=True)
class Paragraph:
    """``style`` is one of name, tagline, contact, heading, body, meta, small."""

    text: str
    style: str = "body"
    align: str = "left"


@dataclass(frozen=True, slots=True)
class Split:
    """One line with text on the left and text flushed to the right margin."""

    left: str
    right: str


@dataclass(frozen=True, slots=True)
class Bullets:
    items: tuple[str, ...]
    marker: str = "\N{BULLET}"


@dataclass(frozen=True, slots=True)
class Grid:
    """A table. A cell is text; a line break in it starts a new paragraph."""

    rows: tuple[tuple[str, ...], ...]
    widths: tuple[float, ...]
    header_row: bool = False
    ruled: bool = True


@dataclass(frozen=True, slots=True)
class Gap:
    points: float = 6.0


Block = Paragraph | Split | Bullets | Grid | Gap


@dataclass(frozen=True, slots=True)
class Document:
    main: tuple[Block, ...]
    sidebar: tuple[Block, ...] = ()
    sidebar_side: str = "left"
    page: str = "A4"
    font: str = "sans"
    heading_mode: str = "style"
    bullet_mode: str = "list"
    header: str = ""
    footer: str = ""
    running_first: bool = True
    hyperlinks: bool = False
    meta_title: str = ""
    meta_author: str = ""

    def columns(self) -> tuple[tuple[Block, ...], ...]:
        """Body columns in reading order, left to right."""
        if not self.sidebar:
            return (self.main,)
        return (self.sidebar, self.main) if self.sidebar_side == "left" else (self.main, self.sidebar)

    def texts(self) -> Iterator[str]:
        """Every marked-up string of the document: the body, running lines, then properties."""
        for column in self.columns():
            for block in column:
                yield from block_texts(block)
        yield from (text for text in (self.header, self.footer, self.meta_title, self.meta_author) if text)

    def body_text(self) -> str:
        """The printed text of the body in reading order, without running lines."""
        lines = []
        for column in self.columns():
            for block in column:
                lines.extend(" ".join(markup.plain(text).split()) for text in block_texts(block))
        return "\n".join(line for line in lines if line)


def block_texts(block: Block) -> Iterator[str]:
    if isinstance(block, Paragraph):
        yield block.text
    elif isinstance(block, Split):
        yield block.left
        yield block.right
    elif isinstance(block, Bullets):
        yield from block.items
    elif isinstance(block, Grid):
        for row in block.rows:
            yield from row
