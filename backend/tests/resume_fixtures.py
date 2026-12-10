"""Builders of resume files for the parser tests.

Everything is generated in memory and is deterministic: a hand-written PDF
writer (one text line per row, standard Helvetica), DOCX documents through
python-docx, and the hostile variants - an encrypted PDF, a PDF that is only a
picture, a zip that declares far more data than it holds. Every person,
employer and address in the sample texts is invented.
"""
from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence

from docx import Document
from pypdf import PdfReader, PdfWriter

Table = Sequence[Sequence[str]]
# A paragraph, a list item ("bullet", text) or a table ("table", rows).
Block = str | tuple[str, str] | tuple[str, Table]

REFERENCE_DATE_ISO = "2025-06-15"

PERSON = {
    "given": "Marisol",
    "family": "Vandersteen",
    "email": "marisol.vandersteen@example.com",
    "email_local": "marisol.vandersteen",
    "phone": "+380 44 555 01 42",
    "phone_digits": "5550142",
    "street": "14 Larkspur Lane",
    "postcode": "BT7 1NN",
    "linkedin": "linkedin.com/in/marisol-vandersteen",
    "handle": "@marisolv",
    "birth_date": "12 March 1988",
    "birth_year": "1988",
}

# The lines of an ordinary one-column resume. Used for both PDF and DOCX fixtures.
RESUME_LINES: tuple[str, ...] = (
    "Marisol Vandersteen",
    "Senior Data Analyst",
    "14 Larkspur Lane, Belfast BT7 1NN, United Kingdom",
    "Phone: +380 44 555 01 42 | Email: marisol.vandersteen@example.com",
    "linkedin.com/in/marisol-vandersteen | @marisolv",
    "Date of birth: 12 March 1988",
    "Gender: Female",
    "Marital status: Married",
    "Nationality: Dutch",
    "",
    "Summary",
    "Data analyst with nine years of experience in retail and logistics. I excel at turning messy data into "
    "decisions and enjoy mentoring junior analysts.",
    "",
    "Work Experience",
    "Senior Data Analyst, Northwind Traders Ltd, Belfast",
    "Jan 2021 - Present",
    "- Built Tableau dashboards and wrote SQL for the pricing team; cut reporting time by 40%.",
    "- Automated the weekly forecast in Python with pandas and scheduled it in Airflow.",
    "- Presented findings to the board every quarter and trained six colleagues in Power BI.",
    "Data Analyst, Brightwater Logistics, Dublin",
    "Mar 2018 - Dec 2020",
    "- Analysed delivery data in Excel and R; found route changes worth 300k a year.",
    "- Worked with the R&D team on a demand model.",
    "Junior Analyst, Brightwater Logistics, Dublin",
    "2016 - 2018",
    "- Prepared monthly reports with pivot tables and VLOOKUP.",
    "",
    "Education",
    "MSc Statistics, Harbour City University, 2014 - 2015",
    "BSc Mathematics, Harbour City University, 2011 - 2014",
    "",
    "Skills",
    "SQL, Python, R, Tableau, Power BI, MS Excel, Git, A/B testing",
    "",
    "Languages",
    "Dutch (native), English (fluent)",
    "",
    "References",
    "Dr. Tobias Ellingham, Head of Analytics, Northwind Traders, tobias.ellingham@example.org, +44 20 7946 0321",
)

# The same kind of career laid out in tables, the way "Europass"-style resumes are.
TABLE_RESUME_BLOCKS: tuple[Block, ...] = (
    "Curriculum Vitae",
    ("table", (
        ("Name", "Marisol Vandersteen"),
        ("Address", "14 Larkspur Lane, Belfast BT7 1NN"),
        ("Telephone", "+380 44 555 01 42"),
        ("E-mail", "marisol.vandersteen@example.com"),
        ("Date of birth", "12 March 1988"),
        ("Nationality", "Dutch"),
        ("Gender", "Female"),
    )),
    "Work experience",
    ("table", (
        ("Period", "Position", "Employer", "Main responsibilities"),
        ("2021-01 \u2014 present", "Finance Manager", "Northwind Traders Ltd",
         "Lead the month-end close and financial reporting under IFRS.\nOwn budgeting and forecasting."),
        ("2017-09 \u2014 2020-12", "Senior Accountant", "Brightwater Logistics",
         "Prepared bank reconciliations in Excel with pivot tables and VLOOKUP."),
        ("2015 \u2014 2017", "Junior Accountant", "Brightwater Logistics", "Entered purchase invoices in SAP."),
    )),
    "Education",
    ("table", (("2010 \u2013 2015", "MSc Accounting and Finance", "Harbour City University"),)),
    "Key skills",
    "IFRS, financial reporting, budgeting, SAP, MS Excel, Power BI",
)

NOT_A_RESUME_LINES: tuple[str, ...] = (
    "Minutes of the allotment society meeting",
    "The committee met on the first Tuesday of the month in the village hall. Twelve members were present.",
    "The treasurer reported that the water bill had risen again and proposed raising the yearly plot fee.",
    "After a short discussion the proposal was carried by nine votes to three.",
    "The secretary reminded everyone that bonfires are not allowed before six in the evening.",
    "The next meeting will take place after the summer break. Tea and biscuits were served afterwards.",
)


def _pdf_string(text: str) -> bytes:
    encoded = text.encode("cp1252")
    return encoded.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _assemble_pdf(objects: Sequence[bytes]) -> bytes:
    """Serialise numbered objects (the first is the catalog) with a cross-reference table."""
    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(output)
    output += b"xref\n0 %d\n" % (len(objects) + 1)
    output += b"0000000000 65535 f \n"
    for offset in offsets:
        output += b"%010d 00000 n \n" % offset
    output += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(output)


def _stream(data: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s>>\nstream\n" % (len(data), extra) + data + b"\nendstream"


def build_pdf(pages: Sequence[Sequence[str]]) -> bytes:
    """A PDF with a text layer: every string is one line of its page."""
    page_count = len(pages)
    kids = b" ".join(b"%d 0 R" % (4 + 2 * index) for index in range(page_count))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % page_count,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for index, lines in enumerate(pages):
        content = bytearray(b"BT /F1 10 Tf 13 TL 56 790 Td\n")
        for line in lines:
            if line:
                content += b"(" + _pdf_string(line) + b") Tj "
            content += b"T*\n"
        content += b"ET"
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * index)
        )
        objects.append(_stream(bytes(content)))
    return _assemble_pdf(objects)


def build_image_only_pdf() -> bytes:
    """What a scanner produces: a page that shows a picture and has no text layer."""
    image = _stream(
        b"\x80", b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 "
    )
    return _assemble_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
        _stream(b"q 595 0 0 842 0 0 cm /Im1 Do Q"),
        image,
    ])


def build_encrypted_pdf(pages: Sequence[Sequence[str]], password: str = "open sesame") -> bytes:
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(build_pdf(pages))).pages:
        writer.add_page(page)
    writer.encrypt(password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def build_docx(blocks: Sequence[Block], *, header: str | None = None, footer: str | None = None) -> bytes:
    """A DOCX made of paragraphs, list items and tables, optionally with a page header and footer."""
    document = Document()
    for block in blocks:
        if isinstance(block, str):
            document.add_paragraph(block)
        elif block[0] == "bullet":
            document.add_paragraph(str(block[1]), style="List Bullet")
        else:
            rows = [list(row) for row in block[1]]
            table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows))
            for row_index, row in enumerate(rows):
                for column_index, text in enumerate(row):
                    cell = table.cell(row_index, column_index)
                    first, *rest = str(text).split("\n")
                    cell.text = first
                    for paragraph in rest:
                        cell.add_paragraph(paragraph)
    section = document.sections[0]
    if header is not None:
        section.header.paragraphs[0].text = header
    if footer is not None:
        section.footer.paragraphs[0].text = footer
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def docx_from_lines(lines: Sequence[str]) -> bytes:
    """Lines starting with "- " become real list items, the rest plain paragraphs."""
    blocks: list[Block] = [("bullet", line[2:]) if line.startswith("- ") else line for line in lines]
    return build_docx(blocks)


def add_zip_entry(package: bytes, name: str, data: bytes) -> bytes:
    """A copy of the zip ``package`` with one more (well compressed) entry."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr(name, data)
    return buffer.getvalue()


def replace_zip_entry(package: bytes, name: str, data: bytes) -> bytes:
    """A copy of the zip ``package`` in which the entry ``name`` holds ``data``."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            target.writestr(item.filename, data if item.filename == name else source.read(item.filename))
    return buffer.getvalue()
