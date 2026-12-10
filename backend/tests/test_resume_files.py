"""An uploaded file is recognised by its bytes, never by what the client says."""
from __future__ import annotations

import pytest

from app.services import resume_files
from app.services.resume_files import (
    DOCX_MIME_TYPE,
    PDF_MIME_TYPE,
    UnsupportedResumeFile,
    detect_resume_type,
)
from tests.conftest import make_docx, make_pdf, make_zip


def test_pdf_and_docx_are_recognised_by_their_signature() -> None:
    assert detect_resume_type(make_pdf()) == PDF_MIME_TYPE
    assert detect_resume_type(make_docx()) == DOCX_MIME_TYPE


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"Jane Doe\nSenior engineer\n", id="plain text"),
        pytest.param(b" %PDF-1.7", id="PDF signature not at the start"),
        pytest.param(b"\x89PNG\r\n\x1a\n" + b"\0" * 32, id="PNG image"),
        pytest.param(b"MZ\x90\x00" + b"\0" * 64, id="Windows executable"),
        pytest.param(b"{\\rtf1 resume}", id="RTF"),
        pytest.param(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64, id="legacy .doc"),
        pytest.param(b"<html><script>alert(1)</script></html>", id="HTML"),
        pytest.param(make_zip({"readme.txt": b"hello"}), id="ZIP that is not a document"),
        pytest.param(
            make_zip({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<workbook/>"}),
            id="another Office format (XLSX)",
        ),
        pytest.param(make_zip({"word/document.xml": b"<w:document/>"}), id="DOCX without content types"),
        pytest.param(b"PK\x03\x04" + b"not really a zip archive", id="ZIP signature only"),
    ],
)
def test_other_content_is_refused(data: bytes) -> None:
    with pytest.raises(UnsupportedResumeFile):
        detect_resume_type(data)


def test_docx_that_unpacks_beyond_the_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small archive may declare a huge document (a decompression bomb)."""
    bomb = make_zip(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"0" * 300_000,
        }
    )
    assert len(bomb) < 2_000

    monkeypatch.setattr(resume_files, "MAX_DOCX_UNPACKED_BYTES", 200_000)
    with pytest.raises(UnsupportedResumeFile, match="too large when unpacked"):
        detect_resume_type(bomb)

    monkeypatch.setattr(resume_files, "MAX_DOCX_UNPACKED_BYTES", 400_000)
    assert detect_resume_type(bomb) == DOCX_MIME_TYPE


def test_docx_with_too_many_parts_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resume_files, "MAX_DOCX_ENTRIES", 2)
    crowded = make_zip(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<w:document/>",
            "word/styles.xml": b"<w:styles/>",
        }
    )

    with pytest.raises(UnsupportedResumeFile):
        detect_resume_type(crowded)
