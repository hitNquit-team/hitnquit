"""Text extraction from PDF and DOCX bytes.

The input is an upload from outside, so nothing here trusts it: sizes are
checked before anything is unpacked, page count and text length are capped,
and every failure of the document libraries becomes ``UnreadableDocumentError``
with a message that says what kind of failure it was and nothing about the
content. Document properties (author, title) are never read: they usually
hold the person's name.
"""
from __future__ import annotations

import contextlib
import io
import logging
import re
import zipfile
from collections.abc import Iterator
from typing import Any

from app.services.resume_parser.errors import ParsingFailedError, UnreadableDocumentError
from app.services.resume_parser.interface import MIME_DOCX, MIME_PDF
from app.services.resume_parser.sections import has_dated_entry, heading_kind, inline_heading
from app.services.resume_parser.text import BULLET_PREFIX, normalize_text, unwrap_lines

# Larger than any upload the API accepts (5 MB); a second line of defence, not the policy.
MAX_CONTENT_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_DOCX_ENTRIES = 2_000
MAX_DOCX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_DOCX_XML_PART_BYTES = 16 * 1024 * 1024
# A resume has thousands of characters; below these there is no text layer worth reading.
MIN_TEXT_CHARS = 50
MIN_TEXT_CHARS_PER_PDF_PAGE = 25

_PDF_MAGIC = b"%PDF-"
_PDF_MAGIC_WINDOW = 1024
_PDF_STREAM_LIMIT = 32 * 1024 * 1024
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?$", re.IGNORECASE)
_LIST_STYLE = re.compile(r"^List\s?(?:Bullet|Number)", re.IGNORECASE)
_XML_PARTS = (".xml", ".rels")
_FORBIDDEN_XML = (b"<!DOCTYPE", b"<!ENTITY")

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_SKIPPED = frozenset({_W + "del", _W + "moveFrom", _W + "pPr", _W + "rPr", _W + "instrText", _MC + "Fallback"})
_TRANSPARENT_BLOCKS = frozenset({_W + "ins", _W + "moveTo", _W + "smartTag", _W + "customXml"})
_MARGIN_PARTS = ("header", "first_page_header", "even_page_header"), ("footer", "first_page_footer", "even_page_footer")

# pypdf reports malformed objects through logging, sometimes quoting them. Fragments
# of a resume must not reach the application log.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def extract_text(content: bytes, mime_type: str) -> str:
    """Return the normalised text of a PDF or DOCX document.

    Raises ``ParsingFailedError`` for an unsupported type and
    ``UnreadableDocumentError`` for an empty, damaged, encrypted, oversized or
    image-only document.
    """
    kind = mime_type.split(";")[0].strip().lower()
    if kind not in (MIME_PDF, MIME_DOCX):
        raise ParsingFailedError("unsupported document type; expected PDF or DOCX")
    if not content:
        raise UnreadableDocumentError("the document is empty")
    if len(content) > MAX_CONTENT_BYTES:
        raise UnreadableDocumentError("the document is larger than the parser accepts")
    if kind == MIME_PDF:
        text, pages = _pdf_text(content)
    else:
        text, pages = _docx_text(content), 0
    letters = sum(1 for char in text if char.isalnum())
    if letters < MIN_TEXT_CHARS or (pages and letters < pages * MIN_TEXT_CHARS_PER_PDF_PAGE):
        raise UnreadableDocumentError("the document has no readable text layer")
    return text


# --- PDF ---------------------------------------------------------------------------------------


@contextlib.contextmanager
def _pdf_limits() -> Iterator[None]:
    """Tighten pypdf's decompression limits where the installed version has them."""
    import pypdf

    apply = getattr(pypdf, "apply_configuration", None)
    wanted = {
        "maximum_declared_stream_length": _PDF_STREAM_LIMIT,
        "array_based_stream_maximum_output_length": _PDF_STREAM_LIMIT,
        "zlib_maximum_output_length": _PDF_STREAM_LIMIT,
        "lzw_maximum_output_length": _PDF_STREAM_LIMIT,
        "run_length_maximum_output_length": _PDF_STREAM_LIMIT,
        "page_tree_maximum_entries": 10_000,
    }
    try:
        from pypdf._configuration import Configuration

        known = set(getattr(Configuration, "__dataclass_fields__", ()))
    except ImportError:
        known = set()
    overwrites = {name: value for name, value in wanted.items() if name in known}
    if apply is None or not overwrites:
        yield
        return
    with apply(**overwrites):
        yield


def _pdf_text(content: bytes) -> tuple[str, int]:
    if _PDF_MAGIC not in content[:_PDF_MAGIC_WINDOW]:
        raise UnreadableDocumentError("the file is not a PDF document")
    from pypdf import PdfReader

    pages: list[str] = []
    encrypted = False
    failure: str | None = None
    try:
        with _pdf_limits():
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted:
                encrypted = True
            else:
                for index, page in enumerate(reader.pages):
                    if index >= MAX_PDF_PAGES:
                        break
                    pages.append(page.extract_text() or "")
    except Exception as error:  # noqa: BLE001 - any failure of the library means an unreadable file
        failure = type(error).__name__
    # Raised outside the handler so that the library's own message, which may quote the file, is not chained.
    if failure is not None:
        raise UnreadableDocumentError(f"the PDF could not be read ({failure})")
    if encrypted:
        raise UnreadableDocumentError("the PDF is encrypted")
    if not pages:
        raise UnreadableDocumentError("the PDF has no pages")

    lines = [
        line
        for page in pages
        for line in normalize_text(page).split("\n")
        if not _PAGE_NUMBER.match(line)
    ]
    text = "\n".join(unwrap_lines(lines, _is_boundary))
    return normalize_text(text), len(pages)


def _is_boundary(line: str) -> bool:
    """Lines that must stay on their own when wrapped PDF lines are joined: headings and dated entries."""
    return heading_kind(line) is not None or inline_heading(line) is not None or has_dated_entry(line)


# --- DOCX --------------------------------------------------------------------------------------


def _check_docx_package(content: bytes) -> None:
    """Refuse a package that is not a Word document or would be unsafe to unpack."""
    reason: str | None = None
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if len(entries) > MAX_DOCX_ENTRIES:
                reason = "the DOCX has too many parts"
            elif sum(entry.file_size for entry in entries) > MAX_DOCX_UNPACKED_BYTES:
                reason = "the DOCX is too large when unpacked"
            elif any(
                entry.file_size > MAX_DOCX_XML_PART_BYTES and entry.filename.lower().endswith(_XML_PARTS)
                for entry in entries
            ):
                reason = "a part of the DOCX is too large when unpacked"
            elif any(entry.flag_bits & 0x1 for entry in entries):
                reason = "the DOCX is encrypted"
            elif "word/document.xml" not in names or "[Content_Types].xml" not in names:
                reason = "the file is not a Word document"
            else:
                for entry in entries:
                    if not entry.filename.lower().endswith(_XML_PARTS):
                        continue
                    data = archive.read(entry)
                    if any(marker in data for marker in _FORBIDDEN_XML):
                        reason = "the DOCX contains XML the parser does not accept"
                        break
    except Exception as error:  # noqa: BLE001 - a damaged archive fails in many ways
        reason = f"the DOCX could not be opened ({type(error).__name__})"
    if reason is not None:
        raise UnreadableDocumentError(reason)


def _docx_text(content: bytes) -> str:
    _check_docx_package(content)
    import docx

    lines: list[str] = []
    failure: str | None = None
    try:
        document = docx.Document(io.BytesIO(content))
        header, footer = _margin_lines(document)
        lines = [*header, *_block_lines(document.element.body), *footer]
    except Exception as error:  # noqa: BLE001 - any failure of the library means an unreadable file
        failure = type(error).__name__
    if failure is not None:
        raise UnreadableDocumentError(f"the DOCX could not be read ({failure})")
    return normalize_text("\n".join(lines))


def _margin_lines(document: Any) -> tuple[list[str], list[str]]:
    """Text of page headers and footers, each distinct block once."""
    collected: tuple[list[str], list[str]] = ([], [])
    seen: set[tuple[str, ...]] = set()
    for section in document.sections:
        for target, names in zip(collected, _MARGIN_PARTS, strict=True):
            for name in names:
                part = getattr(section, name, None)
                if part is None or part.is_linked_to_previous:
                    continue
                block = tuple(line for line in _block_lines(part._element) if line.strip())
                if block and block not in seen:
                    seen.add(block)
                    target.extend(block)
    return collected


def _block_lines(container: Any) -> list[str]:
    """Lines of the paragraphs and tables directly inside ``container``, in document order."""
    lines: list[str] = []
    for child in container:
        tag = child.tag
        if tag == _W + "p":
            lines.extend(_paragraph_lines(child))
        elif tag == _W + "tbl":
            lines.extend(_table_lines(child))
        elif tag == _W + "sdt":
            content = child.find(_W + "sdtContent")
            if content is not None:
                lines.extend(_block_lines(content))
        elif tag in _TRANSPARENT_BLOCKS:
            lines.extend(_block_lines(child))
    return lines


def _paragraph_lines(paragraph: Any) -> list[str]:
    parts: list[str] = []
    boxes: list[Any] = []
    _collect_text(paragraph, parts, boxes)
    text = "".join(parts)
    if text.strip() and _is_list_item(paragraph):
        text = BULLET_PREFIX + text.strip()
    lines = text.split("\n")
    for box in boxes:
        lines.extend(_block_lines(box))
    return lines


def _collect_text(element: Any, parts: list[str], boxes: list[Any]) -> None:
    for child in element:
        tag = child.tag
        if not isinstance(tag, str) or tag in _SKIPPED:
            continue
        if tag == _W + "t":
            parts.append(child.text or "")
        elif tag == _W + "tab":
            parts.append("\t")
        elif tag in (_W + "br", _W + "cr"):
            parts.append("\n")
        elif tag == _W + "noBreakHyphen":
            parts.append("-")
        elif tag == _W + "txbxContent":
            # A text box hangs off a run of this paragraph; its text is a block of its own.
            boxes.append(child)
        else:
            _collect_text(child, parts, boxes)


def _is_list_item(paragraph: Any) -> bool:
    """True for a numbered or bulleted paragraph: numbering of its own, or a list style ("List Bullet 2")."""
    properties = paragraph.find(_W + "pPr")
    if properties is None:
        return False
    if properties.find(_W + "numPr") is not None:
        return True
    style = properties.find(_W + "pStyle")
    return style is not None and bool(_LIST_STYLE.match(style.get(_W + "val") or ""))


def _table_lines(table: Any) -> list[str]:
    """A table as lines.

    A row whose cells hold one line each is a record ("2020 - 2022 | Analyst")
    and becomes one line with the cells separated. A row with longer cells is
    page layout (a sidebar next to the main column), so its cells are read
    one after another.
    """
    lines: list[str] = []
    for row in table.iter(_W + "tr"):
        if _enclosing_table(row) is not table:
            continue
        cells = [[line for line in _block_lines(cell) if line.strip()] for cell in row.iterchildren(_W + "tc")]
        filled = [cell for cell in cells if cell]
        if filled and all(len(cell) == 1 for cell in filled):
            lines.append("\t".join(cell[0].strip() for cell in filled))
        else:
            for cell in filled:
                lines.extend(cell)
    return lines


def _enclosing_table(row: Any) -> Any:
    parent = row.getparent()
    while parent is not None and parent.tag != _W + "tbl":
        parent = parent.getparent()
    return parent
