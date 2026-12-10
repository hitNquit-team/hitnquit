"""Text extraction from PDF and DOCX bytes, and what happens to files that cannot or must not be read."""
from __future__ import annotations

import pytest

from app.services.resume_parser import MIME_DOCX, MIME_PDF, ParsingFailedError, UnreadableDocumentError, extraction
from app.services.resume_parser.extraction import extract_text
from app.services.resume_parser.text import MAX_LINE_CHARS, MAX_TEXT_CHARS, normalize_text
from tests import resume_fixtures as fixtures

PROSE = "The quarterly report was prepared by the finance team and reviewed by the controller."


def test_pdf_text_is_extracted_line_by_line_across_pages() -> None:
    content = fixtures.build_pdf([["Work Experience", "Data Analyst, Acme", "Jan 2020 - Mar 2022"], ["Skills", PROSE]])

    assert extract_text(content, MIME_PDF).split("\n") == [
        "Work Experience",
        "Data Analyst, Acme",
        "Jan 2020 - Mar 2022",
        "Skills",
        PROSE,
    ]


def test_pdf_wrapped_lines_are_joined_but_headings_and_dated_lines_stay_apart() -> None:
    content = fixtures.build_pdf([[
        "Summary",
        "Analyst with nine years of experience in retail who likes turning",
        "messy data into decisions.",
        "Experience",
        "Data Analyst, Acme",
        "Jan 2020 - Mar 2022",
    ]])

    lines = extract_text(content, MIME_PDF).split("\n")

    assert "Analyst with nine years of experience in retail who likes turning messy data into decisions." in lines
    assert lines[-3:] == ["Experience", "Data Analyst, Acme", "Jan 2020 - Mar 2022"]


def test_pdf_page_numbers_are_dropped_and_bullets_normalised() -> None:
    content = fixtures.build_pdf([["Experience", "• Built the reporting pipeline for the sales team.", "Page 1 of 2"]])

    assert extract_text(content, MIME_PDF).split("\n") == [
        "Experience",
        "• Built the reporting pipeline for the sales team.",
    ]


def test_pdf_reads_at_most_the_page_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_PDF_PAGES", 2)
    pages = [[f"Page marker number {index}", PROSE] for index in range(4)]

    text = extract_text(fixtures.build_pdf(pages), MIME_PDF)

    assert "Page marker number 1" in text
    assert "Page marker number 2" not in text


def test_docx_paragraphs_list_items_and_tables_are_read_in_document_order() -> None:
    content = fixtures.build_docx([
        "Work Experience",
        ("table", [
            ["2019-01 - 2020-06", "Accountant", "Acme Storage"],
            ["2020-07 - present", "Controller", "Acme"],
        ]),
        ("bullet", "Closed the books of three legal entities every month."),
        "Education",
    ])

    assert extract_text(content, MIME_DOCX).split("\n") == [
        "Work Experience",
        "2019-01 - 2020-06 | Accountant | Acme Storage",
        "2020-07 - present | Controller | Acme",
        "• Closed the books of three legal entities every month.",
        "Education",
    ]


def test_docx_layout_table_is_read_cell_by_cell() -> None:
    sidebar = "Skills\nSQL\nPython"
    main = "Experience\nData Analyst, Acme\nJan 2020 - Mar 2022\nBuilt dashboards for the sales team every week."
    content = fixtures.build_docx([("table", [[sidebar, main]])])

    assert extract_text(content, MIME_DOCX).split("\n") == [
        "Skills",
        "SQL",
        "Python",
        "Experience",
        "Data Analyst, Acme",
        "Jan 2020 - Mar 2022",
        "Built dashboards for the sales team every week.",
    ]


def test_docx_header_comes_first_and_footer_last() -> None:
    content = fixtures.build_docx(
        ["Experience", PROSE], header="Jordan Whitfield - Curriculum Vitae", footer="jordan@example.com"
    )

    lines = extract_text(content, MIME_DOCX).split("\n")

    assert lines[0] == "Jordan Whitfield - Curriculum Vitae"
    assert lines[-1] == "jordan@example.com"


def test_mime_type_parameters_and_case_are_ignored() -> None:
    content = fixtures.build_pdf([["Experience", PROSE]])

    assert extract_text(content, "Application/PDF; charset=binary") == extract_text(content, MIME_PDF)


@pytest.mark.parametrize("mime_type", ["text/plain", "application/msword", "image/png", ""])
def test_unsupported_type_fails_parsing(mime_type: str) -> None:
    with pytest.raises(ParsingFailedError) as caught:
        extract_text(b"anything", mime_type)

    assert caught.value.code == "PARSING_FAILED"


@pytest.mark.parametrize("mime_type", [MIME_PDF, MIME_DOCX])
def test_empty_file_is_unreadable(mime_type: str) -> None:
    with pytest.raises(UnreadableDocumentError) as caught:
        extract_text(b"", mime_type)

    assert caught.value.code == "UNREADABLE_DOCUMENT"


@pytest.mark.parametrize(
    ("content", "mime_type"),
    [
        (b"this is not a pdf at all, just some bytes that say hello", MIME_PDF),
        (b"%PDF-1.4\n" + b"\x00\xffbroken" * 200, MIME_PDF),
        (fixtures.build_pdf([["Experience", PROSE]])[:300], MIME_PDF),
        (b"PK\x03\x04" + b"not a zip archive" * 50, MIME_DOCX),
        (fixtures.build_docx(["Experience", PROSE])[:2000], MIME_DOCX),
        (fixtures.build_pdf([["Experience", PROSE]]), MIME_DOCX),
        (fixtures.build_docx(["Experience", PROSE]), MIME_PDF),
    ],
    ids=["no-magic", "garbage-pdf", "truncated-pdf", "garbage-zip", "truncated-docx", "pdf-as-docx", "docx-as-pdf"],
)
def test_corrupt_or_mislabelled_file_is_unreadable(content: bytes, mime_type: str) -> None:
    with pytest.raises(UnreadableDocumentError):
        extract_text(content, mime_type)


def test_pdf_without_text_layer_is_unreadable() -> None:
    with pytest.raises(UnreadableDocumentError, match="no readable text layer"):
        extract_text(fixtures.build_image_only_pdf(), MIME_PDF)


def test_pdf_with_a_few_stray_characters_counts_as_a_scan() -> None:
    with pytest.raises(UnreadableDocumentError, match="no readable text layer"):
        extract_text(fixtures.build_pdf([["p. 1"], ["p. 2"]]), MIME_PDF)


def test_docx_without_text_is_unreadable() -> None:
    with pytest.raises(UnreadableDocumentError, match="no readable text layer"):
        extract_text(fixtures.build_docx(["", "  "]), MIME_DOCX)


def test_encrypted_pdf_is_unreadable() -> None:
    with pytest.raises(UnreadableDocumentError, match="encrypted"):
        extract_text(fixtures.build_encrypted_pdf([fixtures.RESUME_LINES]), MIME_PDF)


def test_zip_that_unpacks_to_more_than_the_limit_is_refused_before_unpacking() -> None:
    docx = fixtures.build_docx(["Experience", PROSE])
    bomb = fixtures.add_zip_entry(docx, "word/media/filler.bin", bytes(extraction.MAX_DOCX_UNPACKED_BYTES + 1))

    assert len(bomb) < 1024 * 1024
    with pytest.raises(UnreadableDocumentError, match="too large when unpacked"):
        extract_text(bomb, MIME_DOCX)


def test_oversized_xml_part_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_DOCX_XML_PART_BYTES", 10_000)
    docx = fixtures.build_docx(["Experience", *[PROSE] * 400])

    with pytest.raises(UnreadableDocumentError, match="too large when unpacked"):
        extract_text(docx, MIME_DOCX)


def test_docx_with_too_many_parts_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_DOCX_ENTRIES", 5)

    with pytest.raises(UnreadableDocumentError, match="too many parts"):
        extract_text(fixtures.build_docx(["Experience", PROSE]), MIME_DOCX)


def test_docx_with_a_document_type_declaration_is_refused() -> None:
    docx = fixtures.build_docx(["Experience", PROSE])
    hostile = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>"
    )

    with pytest.raises(UnreadableDocumentError, match="does not accept"):
        extract_text(fixtures.replace_zip_entry(docx, "word/document.xml", hostile), MIME_DOCX)


def test_zip_that_is_not_a_word_document_is_unreadable() -> None:
    docx = fixtures.build_docx(["Experience", PROSE])
    renamed = fixtures.add_zip_entry(b"PK\x05\x06" + bytes(18), "xl/workbook.xml", b"<workbook/>")

    with pytest.raises(UnreadableDocumentError, match="not a Word document"):
        extract_text(renamed, MIME_DOCX)
    assert extract_text(docx, MIME_DOCX)


def test_content_above_the_size_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_CONTENT_BYTES", 100)

    with pytest.raises(UnreadableDocumentError, match="larger than the parser accepts"):
        extract_text(fixtures.build_pdf([["Experience", PROSE]]), MIME_PDF)


def test_error_messages_never_quote_the_document() -> None:
    marker = b"Marisol Vandersteen marisol@example.com"
    for content, mime_type in (
        (b"%PDF-1.4\n" + marker * 40, MIME_PDF),
        (b"PK\x03\x04" + marker * 40, MIME_DOCX),
        (marker * 40, MIME_PDF),
    ):
        with pytest.raises(UnreadableDocumentError) as caught:
            extract_text(content, mime_type)
        message = str(caught.value)
        assert "Marisol" not in message and "example.com" not in message
        assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_very_long_text_is_capped() -> None:
    lines = ["Experience", *[f"{PROSE} {index}" for index in range(4000)]]

    text = extract_text(fixtures.build_docx(lines), MIME_DOCX)

    assert len(text) <= MAX_TEXT_CHARS


def test_normalize_text_is_stable_and_bounds_line_length() -> None:
    raw = "E X P E R I E N C E\r\n•\tBuilt  things fast – really\n" + "x" * (MAX_LINE_CHARS * 2 + 10) + "\n\n\n\nEnd"

    once = normalize_text(raw)

    assert normalize_text(once) == once
    assert once.split("\n")[0] == "EXPERIENCE"
    assert once.split("\n")[1] == "• Built things fast – really"
    assert max(len(line) for line in once.split("\n")) <= MAX_LINE_CHARS
    assert "\n\n\n" not in once
