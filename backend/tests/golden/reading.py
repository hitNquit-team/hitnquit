"""Reading rendered documents back, to check them against their labels.

A golden set whose files do not say what the labels say is worse than none,
so every rendered document is read again with the libraries a parser would
use (pypdf, python-docx) and compared with its labels. Nothing here is used
to produce labels.
"""
from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator

FORMATS = ("pdf", "docx")


def visible_text(data: bytes, fmt: str) -> str:
    """Text a reader of the document sees: body, tables, running headers and footers."""
    if fmt == "pdf":
        return "\n".join(pdf_pages(data))
    if fmt == "docx":
        return docx_text(data)
    raise ValueError(f"unknown format {fmt!r}")


def hidden_text(data: bytes, fmt: str) -> str:
    """Text that is in the file but not on the page: properties and link targets."""
    if fmt == "pdf":
        return pdf_hidden_text(data)
    if fmt == "docx":
        return docx_hidden_text(data)
    raise ValueError(f"unknown format {fmt!r}")


def pdf_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader

    return [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]


def pdf_hidden_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pieces = [str(value) for value in (reader.metadata or {}).values()]
    for page in reader.pages:
        for annotation in page.get("/Annots") or ():
            action = annotation.get_object().get("/A")
            if action is not None and "/URI" in action:
                pieces.append(str(action["/URI"]))
    return "\n".join(pieces)


def docx_text(data: bytes) -> str:
    import docx

    package = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    for section in package.sections:
        lines.extend(_container_lines(section.header))
    lines.extend(_container_lines(package))
    for section in package.sections:
        lines.extend(_container_lines(section.footer))
    return "\n".join(lines)


def _container_lines(container) -> Iterator[str]:
    """Paragraphs of a body, cell, header or footer in order, descending into tables."""
    from docx.table import Table

    for element in container.iter_inner_content():
        if isinstance(element, Table):
            for row in element.rows:
                for cell in row.cells:
                    yield from _container_lines(cell)
        else:
            yield element.text


def docx_hidden_text(data: bytes) -> str:
    """Core properties and relationship targets, as raw XML text."""
    pieces = []
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for name in package.namelist():
            if name.endswith(".rels") or name == "docProps/core.xml":
                pieces.append(package.read(name).decode("utf-8").replace("&amp;", "&"))
    return "\n".join(pieces)
