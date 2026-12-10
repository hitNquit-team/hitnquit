"""DOCX renderer (python-docx).

python-docx stamps every zip entry with the current time, so the package it
writes is repacked with fixed entry metadata; the document properties get a
fixed date as well. The result is byte-stable for a given python-docx and
zlib build.

A two-column resume is a borderless one-row table, the way such resumes are
built in Word. Running headers and footers live in their own parts of the
package, with real ``PAGE`` fields.
"""
from __future__ import annotations

import datetime
import io
import zipfile

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from docx.text.run import Run

from . import markup
from .document import PAGE_COUNT, PAGE_NUMBER, Block, Bullets, Document, Gap, Grid, Paragraph, Split

_PAGE_SIZES = {"A4": (Mm(210), Mm(297)), "LETTER": (Mm(215.9), Mm(279.4))}
_FONTS = {"sans": "Calibri", "serif": "Times New Roman"}
_MARGIN = Mm(18)
_SIDEBAR_SHARE = 0.31
_FIXED_TIME = datetime.datetime(2026, 11, 15, 9, 0, 0)
_ZIP_TIME = (2026, 11, 15, 9, 0, 0)
_SIZES = {"name": 18, "tagline": 12, "contact": 9.5, "heading": 11.5, "body": 10.5, "meta": 9.5, "small": 9.5}
_ALIGNMENTS = {"left": None, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}
_GREY = RGBColor(0x59, 0x59, 0x59)
_FIELDS = {PAGE_NUMBER: "PAGE", PAGE_COUNT: "NUMPAGES"}


def render(document: Document) -> bytes:
    """The document as a DOCX file."""
    package = docx.Document()
    section = package.sections[0]
    section.page_width, section.page_height = _PAGE_SIZES[document.page]
    section.left_margin = section.right_margin = _MARGIN
    section.top_margin = section.bottom_margin = _MARGIN
    content_width = section.page_width - 2 * _MARGIN

    normal = package.styles["Normal"]
    normal.font.name = _FONTS[document.font]
    normal.font.size = Pt(_SIZES["body"])
    normal.paragraph_format.space_after = Pt(2)

    properties = package.core_properties
    properties.title = markup.plain(document.meta_title)
    properties.author = markup.plain(document.meta_author)
    properties.last_modified_by = markup.plain(document.meta_author)
    properties.comments = ""
    properties.created = properties.modified = _FIXED_TIME

    writer = _Writer(document)
    if document.sidebar:
        shares = (_SIDEBAR_SHARE, 1 - _SIDEBAR_SHARE)
        if document.sidebar_side != "left":
            shares = shares[::-1]
        table = package.add_table(rows=1, cols=2)
        table.autofit = False
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for cell, share, blocks in zip(table.rows[0].cells, shares, document.columns(), strict=True):
            cell.width = int(content_width * share)
            writer.fill_cell(cell, blocks, int(content_width * share) - Mm(4))
    else:
        writer.write(package, document.main, content_width)

    for template, part in ((document.header, section.header), (document.footer, section.footer)):
        if template:
            part.is_linked_to_previous = False
            _running_line(part.paragraphs[0], template)

    buffer = io.BytesIO()
    package.save(buffer)
    return _repack(buffer.getvalue())


class _Writer:
    """Writes blocks into the document body or into a table cell."""

    def __init__(self, document: Document) -> None:
        self._document = document

    def fill_cell(self, cell, blocks: tuple[Block, ...], width: int) -> None:
        placeholder = cell.paragraphs[0]
        self.write(cell, blocks, width)
        # A new cell starts with an empty paragraph; drop it unless it is the only content.
        if len(cell.paragraphs) > 1 or cell.tables:
            placeholder._p.getparent().remove(placeholder._p)
        if cell._tc[-1].tag != qn("w:p"):
            cell.add_paragraph()

    def write(self, container, blocks: tuple[Block, ...], width: int) -> None:
        for block in blocks:
            if isinstance(block, Paragraph):
                self._paragraph(container, block)
            elif isinstance(block, Split):
                paragraph = container.add_paragraph()
                paragraph.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
                self._runs(paragraph, block.left, "body")
                paragraph.add_run("\t")
                self._runs(paragraph, block.right, "body")
            elif isinstance(block, Bullets):
                self._bullets(container, block)
            elif isinstance(block, Grid):
                self._grid(container, block, width)
            elif isinstance(block, Gap):
                spacer = container.add_paragraph()
                spacer.paragraph_format.space_after = Pt(0)
                spacer.add_run().font.size = Pt(max(block.points, 2))
            else:
                raise TypeError(f"unknown block {block!r}")

    def _paragraph(self, container, block: Paragraph) -> None:
        if block.style == "heading" and self._document.heading_mode == "style":
            paragraph = container.add_paragraph(style="Heading 1")
            self._runs(paragraph, block.text, None)
            return
        paragraph = container.add_paragraph()
        paragraph.alignment = _ALIGNMENTS[block.align]
        if block.style == "heading":
            paragraph.paragraph_format.space_before = Pt(8)
            self._runs(paragraph, f"[b]{block.text}[/b]", "heading")
        elif block.style == "name":
            self._runs(paragraph, f"[b]{block.text}[/b]", "name")
        else:
            self._runs(paragraph, block.text, block.style)

    def _bullets(self, container, block: Bullets) -> None:
        for entry in block.items:
            if self._document.bullet_mode == "list":
                self._runs(container.add_paragraph(style="List Bullet"), entry, "body")
            else:
                paragraph = container.add_paragraph()
                paragraph.paragraph_format.left_indent = Mm(5)
                paragraph.paragraph_format.first_line_indent = Mm(-4)
                self._runs(paragraph, f"{block.marker} {entry}", "body")

    def _grid(self, container, block: Grid, width: int) -> None:
        table = container.add_table(rows=len(block.rows), cols=len(block.widths))
        if block.ruled:
            table.style = "Table Grid"
        table.autofit = False
        for row_index, (row, cells) in enumerate(zip(block.rows, (r.cells for r in table.rows), strict=True)):
            for cell, share, text in zip(cells, block.widths, row, strict=True):
                cell.width = int(width * share)
                lines = text.split("\n")
                for line_index, line in enumerate(lines):
                    paragraph = cell.paragraphs[0] if line_index == 0 else cell.add_paragraph()
                    self._runs(paragraph, f"[b]{line}[/b]" if block.header_row and row_index == 0 else line, "body")

    def _runs(self, paragraph, text: str, style: str | None) -> None:
        for span in markup.parse(text, hyperlinks=self._document.hyperlinks).spans:
            if span.href:
                run = _hyperlink_run(paragraph, span.href)
                run.font.color.rgb = RGBColor(0x1A, 0x4F, 0x8B)
                run.font.underline = True
                run.text = span.text
            else:
                run = paragraph.add_run(span.text)
            if span.bold:
                run.bold = True
            if span.italic:
                run.italic = True
            if style is not None:
                run.font.size = Pt(_SIZES[style])
                if style == "meta" and not span.href:
                    run.font.color.rgb = _GREY


def _hyperlink_run(paragraph, target: str):
    """Append ``<w:hyperlink>`` pointing at ``target`` and return its run."""
    relationship = paragraph.part.relate_to(target, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship)
    element = OxmlElement("w:r")
    hyperlink.append(element)
    paragraph._p.append(hyperlink)
    return Run(element, paragraph)


def _running_line(paragraph, template: str) -> None:
    """Fill a header or footer paragraph; page placeholders become Word fields."""
    text = markup.plain(template)
    parts = text.split("\t")
    if len(parts) == 2:
        text = f"{parts[0]}\t\t{parts[1]}"  # the Header and Footer styles have a centre and a right tab stop
    elif len(parts) == 1:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    position = 0
    while position < len(text):
        hits = [(text.find(token, position), token) for token in _FIELDS if text.find(token, position) != -1]
        if not hits:
            _small_run(paragraph, text[position:])
            break
        start, token = min(hits)
        _small_run(paragraph, text[position:start])
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), _FIELDS[token])
        paragraph._p.append(field)
        position = start + len(token)


def _small_run(paragraph, text: str) -> None:
    if text:
        paragraph.add_run(text).font.size = Pt(8.5)


def _repack(data: bytes) -> bytes:
    """The same package with fixed zip entry metadata, in the same entry order."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(buffer, "w") as target:
        for entry in source.infolist():
            info = zipfile.ZipInfo(entry.filename, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            target.writestr(info, source.read(entry.filename), compresslevel=9)
    return buffer.getvalue()
