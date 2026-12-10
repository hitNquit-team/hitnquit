"""Documents the parser must refuse, and oversized documents built at test time.

Each committed case names the error code of the parser contract it must end
in: ``UNREADABLE_DOCUMENT`` for a file no text can be read from (nothing in
it, damaged, or a scan without a text layer) and ``PARSING_FAILED`` for a
readable document that is not a resume.

The scan and the damaged files are written byte by byte here, without any
library, so they cannot change with a library version. The two documents
that are not resumes go through the same renderers as the resumes.

A document over the 5 MB upload limit is never committed; ``oversized_docx``
and ``oversized_scan_pdf`` build one when a test asks for it.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .document import Document, Gap, Grid, Paragraph
from .labels import MIME_TYPES
from .specification import SEED

UNREADABLE_DOCUMENT = "UNREADABLE_DOCUMENT"
PARSING_FAILED = "PARSING_FAILED"
UPLOAD_LIMIT_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class EdgeCaseSpec:
    id: str
    name: str
    fmt: str
    expected_error: str
    description: str
    builder: Callable[[], bytes]

    @property
    def file(self) -> str:
        return f"resumes/edge/{self.id}_{self.name}.{self.fmt}"

    def build(self) -> bytes:
        return self.builder()

    def label(self) -> dict[str, str]:
        return {
            "id": self.id,
            "file": self.file,
            "format": self.fmt,
            "mime_type": MIME_TYPES[self.fmt],
            "expected_error": self.expected_error,
            "description": self.description,
        }


# --------------------------------------------------------------------------
# A scan: one page that is a picture of text
# --------------------------------------------------------------------------

# Capital letters, digits and a little punctuation as 5 x 7 dot matrices: seven rows, five bits each.
_GLYPHS = {
    " ": "00 00 00 00 00 00 00",
    "A": "0E 11 11 1F 11 11 11",
    "B": "1E 11 11 1E 11 11 1E",
    "C": "0E 11 10 10 10 11 0E",
    "D": "1E 11 11 11 11 11 1E",
    "E": "1F 10 10 1E 10 10 1F",
    "F": "1F 10 10 1E 10 10 10",
    "G": "0E 11 10 17 11 11 0F",
    "H": "11 11 11 1F 11 11 11",
    "I": "0E 04 04 04 04 04 0E",
    "J": "07 02 02 02 02 12 0C",
    "K": "11 12 14 18 14 12 11",
    "L": "10 10 10 10 10 10 1F",
    "M": "11 1B 15 15 11 11 11",
    "N": "11 11 19 15 13 11 11",
    "O": "0E 11 11 11 11 11 0E",
    "P": "1E 11 11 1E 10 10 10",
    "Q": "0E 11 11 11 15 12 0D",
    "R": "1E 11 11 1E 14 12 11",
    "S": "0F 10 10 0E 01 01 1E",
    "T": "1F 04 04 04 04 04 04",
    "U": "11 11 11 11 11 11 0E",
    "V": "11 11 11 11 11 0A 04",
    "W": "11 11 11 15 15 15 0A",
    "X": "11 11 0A 04 0A 11 11",
    "Y": "11 11 11 0A 04 04 04",
    "Z": "1F 01 02 04 08 10 1F",
    "0": "0E 11 13 15 19 11 0E",
    "1": "04 0C 04 04 04 04 0E",
    "2": "0E 11 01 02 04 08 1F",
    "3": "1F 02 04 02 01 11 0E",
    "4": "02 06 0A 12 1F 02 02",
    "5": "1F 10 1E 01 01 11 0E",
    "6": "06 08 10 1E 11 11 0E",
    "7": "1F 01 02 04 08 08 08",
    "8": "0E 11 11 0E 11 11 0E",
    "9": "0E 11 11 0F 01 02 0C",
    ".": "00 00 00 00 00 0C 0C",
    ",": "00 00 00 00 0C 04 08",
    "-": "00 00 00 1F 00 00 00",
    ":": "00 0C 0C 00 0C 0C 00",
    "/": "00 01 02 04 08 10 00",
    "(": "02 04 08 08 08 04 02",
    ")": "08 04 02 02 02 04 08",
    "&": "0C 12 14 08 15 12 0D",
    "'": "0C 04 08 00 00 00 00",
    "+": "00 04 04 1F 04 04 00",
}
_GLYPH_ROWS = {char: tuple(int(row, 16) for row in rows.split()) for char, rows in _GLYPHS.items()}

SCAN_LINES = (
    "CURRICULUM VITAE",
    "",
    "HELGA STORMARK",
    "14 FJORDGATA, BERGEN",
    "TELEPHONE 555 0199",
    "",
    "EXPERIENCE",
    "MARCH 2018 - PRESENT",
    "WAREHOUSE SUPERVISOR, NORDKAPP FREIGHT",
    "RECEIVING, STOCK CONTROL AND A TEAM OF TWELVE",
    "",
    "JUNE 2012 - FEBRUARY 2018",
    "FORKLIFT OPERATOR, VESTLAND TIMBER",
    "LOADING, YARD SAFETY, DAILY TRUCK CHECKS",
    "",
    "SKILLS",
    "FORKLIFT LICENCE, STOCK CONTROL, SAP, FIRST AID",
    "",
    "EDUCATION",
    "2010 UPPER SECONDARY CERTIFICATE, BERGEN",
)

_SCAN_WIDTH, _SCAN_HEIGHT = 1240, 1754  # an A4 page at 150 dpi
_SCAN_SCALE = 3
_SCAN_MARGIN = 120
_SCAN_LINE_HEIGHT = 11 * _SCAN_SCALE
_PAGE_POINTS = (595, 842)


def _scan_rows(lines: Sequence[str]) -> list[bytes]:
    """The page as rows of a 1-bit image, most significant bit first; 1 is white paper."""
    row_bytes = (_SCAN_WIDTH + 7) // 8
    white = bytes([0xFF]) * row_bytes
    rows = [white] * _SCAN_HEIGHT
    for line_index, line in enumerate(lines):
        top = _SCAN_MARGIN + line_index * _SCAN_LINE_HEIGHT
        for glyph_row in range(7):
            dark = bytearray(row_bytes)
            for position, char in enumerate(line):
                bits = _GLYPH_ROWS[char][glyph_row]
                left = _SCAN_MARGIN + position * 6 * _SCAN_SCALE
                for column in range(5):
                    if bits & (0x10 >> column):
                        for x in range(left + column * _SCAN_SCALE, left + (column + 1) * _SCAN_SCALE):
                            dark[x // 8] |= 0x80 >> (x % 8)
            row = bytes(0xFF ^ value for value in dark)
            for y in range(top + glyph_row * _SCAN_SCALE, top + (glyph_row + 1) * _SCAN_SCALE):
                rows[y] = row
    return rows


def _run_length_encode(data: bytes) -> bytes:
    """PDF ``RunLengthDecode`` data: runs of two or more equal bytes, literals otherwise."""
    encoded = bytearray()
    position = 0
    while position < len(data):
        run = 1
        while run < 128 and position + run < len(data) and data[position + run] == data[position]:
            run += 1
        if run > 1:
            encoded += bytes([257 - run, data[position]])
            position += run
            continue
        start = position
        position += 1
        while (
            position < len(data)
            and position - start < 128
            and (position + 1 >= len(data) or data[position] != data[position + 1])
        ):
            position += 1
        encoded += bytes([position - start - 1]) + data[start:position]
    encoded.append(128)
    return bytes(encoded)


def _pdf_file(objects: Sequence[bytes]) -> bytes:
    """A PDF file of the given objects (numbered from 1; the first is the catalog)."""
    buffer = io.BytesIO()
    buffer.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(buffer.tell())
        buffer.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    start = buffer.tell()
    buffer.write(b"xref\n0 %d\n" % (len(objects) + 1))
    buffer.write(b"0000000000 65535 f \n")
    for offset in offsets:
        buffer.write(b"%010d 00000 n \n" % offset)
    buffer.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    return buffer.getvalue()


def _stream(dictionary: bytes, data: bytes) -> bytes:
    return b"<< " + dictionary + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"


def scan_pdf(lines: Sequence[str] = SCAN_LINES, *, padding: int = 0) -> bytes:
    """A one-page PDF whose page is a bitmap of ``lines``: a scan, without a text layer.

    ``padding`` adds an unused stream of that many bytes, which is how the
    oversized variant is made.
    """
    image = _run_length_encode(b"".join(_scan_rows(lines)))
    content = b"q %d 0 0 %d 0 0 cm /Im0 Do Q" % _PAGE_POINTS
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] " % _PAGE_POINTS
        + b"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>",
        _stream(
            b"/Type /XObject /Subtype /Image /Width %d /Height %d " % (_SCAN_WIDTH, _SCAN_HEIGHT)
            + b"/ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /RunLengthDecode",
            image,
        ),
        _stream(b"", content),
    ]
    if padding:
        objects.append(_stream(b"/Type /Padding", bytes(padding)))
    return _pdf_file(objects)


# --------------------------------------------------------------------------
# Damaged files
# --------------------------------------------------------------------------


def _noise(name: str, length: int) -> bytes:
    """Reproducible bytes without structure."""
    blocks = []
    counter = 0
    while sum(len(block) for block in blocks) < length:
        blocks.append(hashlib.sha256(f"{SEED}:{name}:{counter}".encode()).digest())
        counter += 1
    return b"".join(blocks)[:length]


def corrupt_pdf() -> bytes:
    """The beginning of a PDF whose page content, cross-reference table and trailer are lost."""
    head = (
        b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>\nendobj\n"
        b"4 0 obj\n<< /Length 2913 /Filter /FlateDecode >>\nstream\n"
    )
    return head + _noise("corrupt.pdf", 3000)


def corrupt_docx() -> bytes:
    """The first bytes of a zip package followed by noise: no central directory, no document part."""
    head = b"PK\x03\x04\x14\x00\x00\x00\x08\x00" + b"\x00" * 16 + b"\x13\x00\x00\x00" + b"[Content_Types].xml"
    return head + _noise("corrupt.docx", 3000)


# --------------------------------------------------------------------------
# Readable documents that are not resumes
# --------------------------------------------------------------------------


def _invoice() -> Document:
    rows = (
        ("Description", "Qty", "Unit price", "Amount"),
        ("Height-adjustable desk, oak top, 160 x 80 cm", "4", "£412.00", "£1,648.00"),
        ("Task chair with lumbar support, grey", "4", "£189.50", "£758.00"),
        ("Pedestal, three drawers, lockable", "2", "£96.00", "£192.00"),
        ("Delivery and assembly, ground floor", "1", "£85.00", "£85.00"),
    )
    main = (
        Paragraph("INVOICE", "name"),
        Paragraph("Kelderwick Office Furnishings Ltd", "tagline"),
        Paragraph("Unit 12, Stonebeck Trading Estate, Harrogate", "contact"),
        Gap(8),
        Paragraph("[b]Invoice number:[/b] KOF-2026-0417"),
        Paragraph("[b]Invoice date:[/b] 3 November 2026"),
        Paragraph("[b]Payment due:[/b] 3 December 2026"),
        Paragraph("[b]Your order:[/b] PO 88231 of 14 October 2026"),
        Gap(8),
        Paragraph("Bill to", "heading"),
        Paragraph("Brindlemoor Dental Practice"),
        Paragraph("For the attention of the practice manager"),
        Paragraph("3 Chapel Garth, Ripon"),
        Gap(8),
        Paragraph("Items", "heading"),
        Grid(rows=rows, widths=(0.52, 0.1, 0.19, 0.19), header_row=True),
        Gap(6),
        Paragraph("Subtotal: £2,683.00", align="right"),
        Paragraph("VAT at 20%: £536.60", align="right"),
        Paragraph("[b]Total due: £3,219.60[/b]", align="right"),
        Gap(8),
        Paragraph("Payment terms", "heading"),
        Paragraph(
            "Payment within 30 days of the invoice date by bank transfer, quoting the invoice number. Goods "
            "remain the property of the seller until the invoice is paid in full. Interest is charged on "
            "overdue amounts at the statutory rate."
        ),
        Paragraph("Thank you for your order."),
    )
    footer = "Kelderwick Office Furnishings Ltd\tPage #PAGE# of #PAGES#"
    return Document(main=main, page="A4", font="sans", footer=footer)


def _minutes() -> Document:
    main = (
        Paragraph("Larchfield Residents' Association", "name"),
        Paragraph("Minutes of the committee meeting held on 12 October 2026 at 7.30 pm in the community room"),
        Gap(6),
        Paragraph("Attendance", "heading"),
        Paragraph(
            "Present: Agnes Wetherby (chair), Callum Dray (treasurer), Noor Bashir (secretary), Ines Okafor, "
            "Walter Trimm and nine residents. Apologies were received from Greta Lund."
        ),
        Paragraph("1. Minutes of the last meeting", "heading"),
        Paragraph("The minutes of the meeting of 14 September were agreed and signed by the chair."),
        Paragraph("2. Matters arising", "heading"),
        Paragraph(
            "The council has confirmed that the street lamp outside number 22 will be repaired before the end of "
            "the month. The secretary will write again about the blocked drain in the car park."
        ),
        Paragraph("3. Treasurer's report", "heading"),
        Paragraph(
            "The balance of the account stands at £1,284.16. The summer fair raised £412 after costs. The "
            "committee agreed to spend up to £300 on new bulbs and compost for the planters."
        ),
        Paragraph("4. Bin store", "heading"),
        Paragraph(
            "Several residents complained that the bin store is left unlocked. It was agreed to ask the managing "
            "agent for a quotation for a keypad lock and to bring it to the next meeting."
        ),
        Paragraph("5. Winter gathering", "heading"),
        Paragraph(
            "The gathering will take place on Saturday 12 December from four o'clock. Ines Okafor will organise "
            "the food rota and Walter Trimm will borrow the urn from the church hall."
        ),
        Paragraph("6. Any other business", "heading"),
        Paragraph("A resident asked whether the notice board could be moved under cover. The chair will look into it."),
        Paragraph("Date of the next meeting", "heading"),
        Paragraph("Monday 9 November 2026 at 7.30 pm. The meeting closed at 8.50 pm."),
    )
    return Document(main=main, page="A4", font="serif", heading_mode="bold")


def _invoice_pdf() -> bytes:
    from . import render_pdf

    return render_pdf.render(_invoice())


def _minutes_docx() -> bytes:
    from . import render_docx

    return render_docx.render(_minutes())


# --------------------------------------------------------------------------
# The committed cases
# --------------------------------------------------------------------------

CASES: tuple[EdgeCaseSpec, ...] = (
    EdgeCaseSpec("e01", "empty", "pdf", UNREADABLE_DOCUMENT, "A file of zero bytes sent as a PDF.", bytes),
    EdgeCaseSpec("e02", "empty", "docx", UNREADABLE_DOCUMENT, "A file of zero bytes sent as a DOCX.", bytes),
    EdgeCaseSpec(
        "e03",
        "scan_image_only",
        "pdf",
        UNREADABLE_DOCUMENT,
        "A scanned resume: the only page is a bitmap of the text and the PDF has no text layer.",
        scan_pdf,
    ),
    EdgeCaseSpec(
        "e04",
        "corrupt",
        "pdf",
        UNREADABLE_DOCUMENT,
        "A damaged PDF: a valid beginning, then noise; no page content, cross-reference table or trailer.",
        corrupt_pdf,
    ),
    EdgeCaseSpec(
        "e05",
        "corrupt",
        "docx",
        UNREADABLE_DOCUMENT,
        "A damaged DOCX: the first bytes of a zip package, then noise.",
        corrupt_docx,
    ),
    EdgeCaseSpec(
        "e06",
        "not_a_resume_invoice",
        "pdf",
        PARSING_FAILED,
        "A readable PDF that is not a resume: an invoice for office furniture.",
        _invoice_pdf,
    ),
    EdgeCaseSpec(
        "e07",
        "not_a_resume_minutes",
        "docx",
        PARSING_FAILED,
        "A readable DOCX that is not a resume: minutes of a residents' association meeting.",
        _minutes_docx,
    ),
)


# --------------------------------------------------------------------------
# Oversized documents, built when a test asks for them
# --------------------------------------------------------------------------


def oversized_docx(original: bytes, *, minimum_size: int = UPLOAD_LIMIT_BYTES + 1) -> bytes:
    """``original`` with an unused, uncompressed part added so that the file exceeds ``minimum_size``.

    The text of the document does not change: the added part is not
    referenced from anywhere, as leftover media in a real package would be.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(buffer, "w") as target:
        for entry in source.infolist():
            target.writestr(entry, source.read(entry.filename), compress_type=entry.compress_type)
        info = zipfile.ZipInfo("word/media/unused.bin", date_time=(2026, 11, 15, 9, 0, 0))
        info.compress_type = zipfile.ZIP_STORED
        target.writestr(info, bytes(max(minimum_size - len(original), 0) + 1))
    return buffer.getvalue()


def oversized_scan_pdf(*, minimum_size: int = UPLOAD_LIMIT_BYTES + 1) -> bytes:
    """The scan with an unused stream added so that the file exceeds ``minimum_size``."""
    return scan_pdf(padding=minimum_size)
