"""Recognise an uploaded resume by its content.

The type a client declares (file name, part Content-Type) is never trusted:
only the bytes decide. Nothing here extracts text; that is the parser's job.
"""
from __future__ import annotations

import io
import zipfile
from typing import Literal

ResumeMimeType = Literal[
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]

PDF_MIME_TYPE: ResumeMimeType = "application/pdf"
DOCX_MIME_TYPE: ResumeMimeType = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_PDF_SIGNATURE = b"%PDF-"
_ZIP_SIGNATURE = b"PK\x03\x04"
# Parts every Word document has. A ZIP archive without them (another Office
# format, a JAR, a plain archive) is not a DOCX.
_DOCX_REQUIRED_PARTS = frozenset({"[Content_Types].xml", "word/document.xml"})
# A DOCX is a ZIP archive, and a small archive can declare gigabytes of
# content. The parser never reads more than an entry declares, so limiting the
# declared total bounds the memory a document can demand.
MAX_DOCX_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_DOCX_ENTRIES = 2000


class UnsupportedResumeFile(Exception):
    """The content is not an acceptable resume file. The message is safe to show."""


def detect_resume_type(data: bytes) -> ResumeMimeType:
    """Return the media type of ``data`` or raise ``UnsupportedResumeFile``."""
    if data.startswith(_PDF_SIGNATURE):
        return PDF_MIME_TYPE
    if data.startswith(_ZIP_SIGNATURE):
        _check_docx_archive(data)
        return DOCX_MIME_TYPE
    raise UnsupportedResumeFile("The file is not a PDF or DOCX document.")


def _check_docx_archive(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError) as exc:
        raise UnsupportedResumeFile("The file is not a valid DOCX document.") from exc

    if not _DOCX_REQUIRED_PARTS <= {entry.filename for entry in entries}:
        raise UnsupportedResumeFile("The file is not a PDF or DOCX document.")
    if len(entries) > MAX_DOCX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_DOCX_UNPACKED_BYTES:
        raise UnsupportedResumeFile("The DOCX document is too large when unpacked.")
