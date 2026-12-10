"""PDF renderer (reportlab).

Output is byte-stable: reportlab runs in invariant mode (fixed creation date
and document id) and content streams are left uncompressed, so not even the
zlib build can change a byte. Only the 14 standard fonts are used; nothing is
read from the machine.

Reading order in the content stream is decided here, as a real producer
would decide it: the sidebar of a two-column page and the running header and
footer are drawn either before or after the body of the page.
"""
from __future__ import annotations

import io
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, HRFlowable, PageTemplate, Spacer, Table, TableStyle
from reportlab.platypus import Paragraph as RLParagraph

from . import markup
from .document import PAGE_COUNT, PAGE_NUMBER, Block, Bullets, Document, Gap, Grid, Paragraph, Split

_PAGE_SIZES = {"A4": A4, "LETTER": LETTER}
_FONTS = {
    "sans": ("Helvetica", "Helvetica-Bold"),
    "serif": ("Times-Roman", "Times-Bold"),
}
_MARGIN = 17 * mm
_SIDEBAR_SHARE = 0.31
_GUTTER = 6 * mm
_RUNNING_SIZE = 8
_LINK_COLOR = "#1a4f8b"
_GREY = colors.Color(0.35, 0.35, 0.35)


def render(document: Document) -> bytes:
    """The document as a PDF file."""
    _, pages = _build(document, page_count=1)
    data, _ = _build(document, page_count=pages)
    return data


def _styles(document: Document) -> dict[str, ParagraphStyle]:
    regular, bold = _FONTS[document.font]
    base = ParagraphStyle("body", fontName=regular, fontSize=9.5, leading=12.5)
    return {
        "body": base,
        "name": ParagraphStyle("name", parent=base, fontName=bold, fontSize=18, leading=22, spaceAfter=2),
        "tagline": ParagraphStyle("tagline", parent=base, fontSize=11, leading=14, spaceAfter=2),
        "contact": ParagraphStyle("contact", parent=base, fontSize=9, leading=12),
        "heading": ParagraphStyle(
            "heading", parent=base, fontName=bold, fontSize=10.5, leading=13, spaceBefore=5, spaceAfter=2
        ),
        "meta": ParagraphStyle("meta", parent=base, fontSize=9, leading=12, textColor=_GREY),
        "small": ParagraphStyle("small", parent=base, fontSize=8.5, leading=11),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=11, bulletIndent=1),
    }


def _xml(text: str, document: Document) -> str:
    """Marked-up text as reportlab paragraph markup."""
    pieces = []
    for span in markup.parse(text, hyperlinks=document.hyperlinks).spans:
        span.text.encode("cp1252")  # the standard fonts cannot print anything else
        piece = escape(span.text)
        if span.bold:
            piece = f"<b>{piece}</b>"
        if span.italic:
            piece = f"<i>{piece}</i>"
        if span.href:
            piece = f"<a href={quoteattr(span.href)} color={quoteattr(_LINK_COLOR)}>{piece}</a>"
        pieces.append(piece)
    return "".join(pieces)


def _aligned(style: ParagraphStyle, align: str) -> ParagraphStyle:
    if align == "center":
        return ParagraphStyle(f"{style.name}-center", parent=style, alignment=TA_CENTER)
    if align == "right":
        return ParagraphStyle(f"{style.name}-right", parent=style, alignment=TA_RIGHT)
    return style


def _flowables(blocks: tuple[Block, ...], width: float, document: Document, *, narrow: bool) -> list[Flowable]:
    styles = _styles(document)
    flowables: list[Flowable] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            style = _aligned(styles[block.style], block.align)
            flowables.append(RLParagraph(_xml(block.text, document), style))
            if block.style == "heading" and not narrow:
                flowables.append(HRFlowable(width="100%", thickness=0.6, color=_GREY, spaceBefore=0, spaceAfter=3))
        elif isinstance(block, Split):
            body = styles["body"]
            right_width = stringWidth(markup.plain(block.right), body.fontName, body.fontSize) + 2
            table = Table(
                [
                    [
                        RLParagraph(_xml(block.left, document), body),
                        RLParagraph(_xml(block.right, document), _aligned(body, "right")),
                    ]
                ],
                colWidths=[width - right_width, right_width],
            )
            table.setStyle(_table_style(ruled=False, padding=0))
            flowables.append(table)
        elif isinstance(block, Bullets):
            for entry in block.items:
                flowables.append(RLParagraph(_xml(entry, document), styles["bullet"], bulletText=block.marker))
        elif isinstance(block, Grid):
            cell_style = styles["small"] if narrow else styles["body"]
            rows = [
                [
                    [
                        RLParagraph(_xml(f"[b]{line}[/b]" if heading else line, document), cell_style)
                        for line in cell.split("\n")
                    ]
                    for cell in row
                ]
                for heading, row in ((block.header_row and index == 0, row) for index, row in enumerate(block.rows))
            ]
            table = Table(rows, colWidths=[share * width for share in block.widths])
            table.setStyle(_table_style(ruled=block.ruled, padding=3 if block.ruled else 1))
            flowables.append(table)
        elif isinstance(block, Gap):
            flowables.append(Spacer(1, block.points))
        else:
            raise TypeError(f"unknown block {block!r}")
    return flowables


def _table_style(*, ruled: bool, padding: float) -> TableStyle:
    commands: list[tuple] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), padding),
        ("RIGHTPADDING", (0, 0), (-1, -1), padding),
        ("TOPPADDING", (0, 0), (-1, -1), padding),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
    ]
    if ruled:
        commands.append(("GRID", (0, 0), (-1, -1), 0.5, _GREY))
    return TableStyle(commands)


def _build(document: Document, *, page_count: int) -> tuple[bytes, int]:
    page_width, page_height = _PAGE_SIZES[document.page]
    content_width = page_width - 2 * _MARGIN
    top = _MARGIN + (5 * mm if document.header else 0)
    bottom = _MARGIN + (5 * mm if document.footer else 0)
    frame_height = page_height - top - bottom

    if document.sidebar:
        side_width = content_width * _SIDEBAR_SHARE
        main_width = content_width - side_width - _GUTTER
        if document.sidebar_side == "left":
            side_x, main_x = _MARGIN, _MARGIN + side_width + _GUTTER
        else:
            main_x, side_x = _MARGIN, _MARGIN + main_width + _GUTTER
    else:
        side_width, side_x = 0.0, 0.0
        main_width, main_x = content_width, _MARGIN

    def frame(x: float, width: float, name: str) -> Frame:
        padding = {"leftPadding": 0, "rightPadding": 0, "topPadding": 0, "bottomPadding": 0}
        return Frame(x, bottom, width, frame_height, id=name, **padding)

    def draw_sidebar(canvas) -> None:
        leftover = _flowables(document.sidebar, side_width, document, narrow=True)
        frame(side_x, side_width, "sidebar").addFromList(leftover, canvas)
        if leftover:
            raise ValueError("the sidebar does not fit on the first page")

    def draw_running(canvas, page_number: int) -> None:
        regular, _ = _FONTS[document.font]
        canvas.saveState()
        canvas.setFont(regular, _RUNNING_SIZE)
        canvas.setFillColor(_GREY)
        for template, y in ((document.header, page_height - _MARGIN + 1 * mm), (document.footer, _MARGIN - 3 * mm)):
            if not template:
                continue
            text = markup.plain(template).replace(PAGE_NUMBER, str(page_number)).replace(PAGE_COUNT, str(page_count))
            text.encode("cp1252")
            parts = text.split("\t")
            if len(parts) == 1:
                canvas.drawCentredString(page_width / 2, y, parts[0])
            else:
                canvas.drawString(_MARGIN, y, parts[0])
                canvas.drawRightString(page_width - _MARGIN, y, parts[-1])
                if len(parts) == 3:
                    canvas.drawCentredString(page_width / 2, y, parts[1])
        canvas.restoreState()

    def before_body(canvas, template) -> None:
        if document.sidebar and document.sidebar_side == "left" and template.page == 1:
            draw_sidebar(canvas)
        if document.running_first:
            draw_running(canvas, template.page)

    def after_body(canvas, template) -> None:
        if document.sidebar and document.sidebar_side != "left" and template.page == 1:
            draw_sidebar(canvas)
        if not document.running_first:
            draw_running(canvas, template.page)

    buffer = io.BytesIO()
    template = BaseDocTemplate(
        buffer,
        pagesize=(page_width, page_height),
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=top,
        bottomMargin=bottom,
        title=markup.plain(document.meta_title) or None,
        author=markup.plain(document.meta_author) or None,
        invariant=1,
        pageCompression=0,
    )
    template.addPageTemplates(
        [PageTemplate(id="page", frames=[frame(main_x, main_width, "main")], onPage=before_body, onPageEnd=after_body)]
    )
    template.build(_flowables(document.main, main_width, document, narrow=False))
    return buffer.getvalue(), template.page
