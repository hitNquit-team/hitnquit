"""Masking of personal data and removal of protected characteristics before anything else reads the text."""
from __future__ import annotations

import pytest

from app.services.resume_parser.sanitizer import contains_personal_data, sanitize

BODY = "\nExperience\nData Analyst, Acme Corp\nJan 2020 - Mar 2022\n"


def _sanitized(text: str) -> str:
    return sanitize(text).text


def test_name_in_the_header_is_masked_with_its_later_repetitions() -> None:
    text = (
        "John Smith\nData Analyst\njohn@example.com" + BODY
        + "John Smith led the migration. J. Smith presented it. Smith, John was credited. Reviewed by JOHN."
    )

    result = sanitize(text)

    assert result.text.split("\n")[0] == "[NAME]"
    assert result.text.split("\n")[-1] == (
        "[NAME] led the migration. [NAME] presented it. [NAME] was credited. Reviewed by [NAME]."
    )
    assert "john" not in result.text.lower() and "smith" not in result.text.lower()
    assert result.names == ("john", "smith")


def test_job_title_and_headings_are_not_taken_for_a_name() -> None:
    text = "Curriculum Vitae\nSenior Data Analyst\nProfessional Summary\nAnalyst with ten years of experience." + BODY

    result = sanitize(text)

    assert result.names == ()
    assert "Senior Data Analyst" in result.text and "[NAME]" not in result.text


def test_labelled_name_is_masked() -> None:
    text = "Curriculum Vitae\nName: Olena Kovalenko\nEmail: o.kovalenko@example.com" + BODY + "Olena built reports."
    result = sanitize(text)

    assert "Name: [NAME]" in result.text
    assert "[NAME] built reports." in result.text
    assert "olena" not in result.text.lower() and "kovalenko" not in result.text.lower()


def test_name_is_recognised_through_the_email_address() -> None:
    text = "RESUME\nOkonkwo Adaeze\nadaeze.okonkwo@example.com" + BODY + "Thanks, Adaeze"

    lowered = _sanitized(text).lower()

    assert "adaeze" not in lowered and "okonkwo" not in lowered


def test_name_in_table_cells_and_footer_is_masked() -> None:
    text = "Name | Piotr Zielonka\nAddress | ul. Dluga 5, 31-147 Krakow" + BODY + "Piotr Zielonka - page 1"

    lowered = _sanitized(text).lower()

    assert "piotr" not in lowered and "zielonka" not in lowered
    assert "dluga" not in lowered and "31-147" not in lowered


@pytest.mark.parametrize(
    "email",
    ["ann.lee+jobs@example.co.uk", "ann_lee@example.org", "ANN.LEE@EXAMPLE.COM", "a.lee@mail.example.com"],
)
def test_email_addresses_are_masked(email: str) -> None:
    text = "Ann Lee" + BODY + f"Contact me at {email} for details."

    result = _sanitized(text)

    assert "Contact me at [EMAIL] for details." in result
    assert "example" not in result.lower()


@pytest.mark.parametrize(
    "phone",
    [
        "+380 (44) 555-01-42",
        "+380445550142",
        "+380 44 555 01 42",
        "(555) 010-0142",
        "555.010.0199",
        "555-010-0142",
        "+1 555 010 0177",
        "+1 (555) 010-0177",
        "+44 20 7946 0958",
        "+49 30 5550 0142",
    ],
)
def test_phone_numbers_are_masked_in_the_header_and_in_the_body(phone: str) -> None:
    text = f"Ann Lee\n{phone}" + BODY + f"Call {phone} any time."

    result = _sanitized(text)

    assert result.split("\n")[1] == "[PHONE]"
    assert "Call [PHONE] any time." in result
    assert not any(char.isdigit() for char in result.split("\n")[1])


def test_labelled_and_bare_local_numbers_are_masked_in_the_header() -> None:
    result = _sanitized("Ann Lee\ntel: 5550100142\nMobile: 044 555 01 42" + BODY)

    assert "5550100142" not in result and "555 01 42" not in result
    assert result.count("[PHONE]") == 2


def test_years_amounts_and_date_ranges_are_not_taken_for_phones() -> None:
    line = "Grew revenue from 2019-2021 by 1 500 000 units; budget 2020 - 2022, 12/2019 - 03/2021."

    assert line in _sanitized("Ann Lee" + BODY + line)


@pytest.mark.parametrize(
    "address",
    [
        "221B Baker Street, London NW1 6XE",
        "1600 Pennsylvania Ave NW, Washington, DC 20500",
        "14 Larkspur Lane, Apt 5, Belfast BT7 1NN",
        "Address: vul. Khreshchatyk 22, Kyiv, 01001",
        "P.O. Box 123, Springfield",
        "Kyiv, Ukraine",
    ],
)
def test_postal_addresses_in_the_header_are_masked(address: str) -> None:
    result = _sanitized(f"Ann Lee\n{address}\nann@example.com" + BODY)

    header = result.split("\n")[1]
    assert "[ADDRESS]" in header
    assert not any(char.isdigit() for char in header)
    for word in ("Baker", "Pennsylvania", "Larkspur", "Khreshchatyk", "Springfield", "Kyiv", "Belfast"):
        assert word not in header


def test_street_address_is_masked_anywhere_but_job_locations_stay() -> None:
    result = _sanitized("Ann Lee" + BODY + "Opened the office at 45 Market Street.\nAnalyst, Acme, London, UK")

    assert "45 Market Street" not in result and "Opened the office at [ADDRESS]" in result
    assert "Analyst, Acme, London, UK" in result


@pytest.mark.parametrize(
    "line",
    [
        "Date of Birth: 12/03/1988",
        "DOB: 1988-03-12",
        "Born: March 12, 1988",
        "Born on 12 March 1988 in Leeds",
        "Date of birth | 12.03.1988",
        "D.O.B. 12 Mar 1988",
    ],
)
def test_date_of_birth_is_masked(line: str) -> None:
    result = _sanitized(f"Ann Lee\n{line}" + BODY)

    assert "1988" not in result
    assert "[DATE_OF_BIRTH]" in result or "[REDACTED]" in result
    assert "Jan 2020 - Mar 2022" in result


@pytest.mark.parametrize(
    "link",
    [
        "linkedin.com/in/ann-lee",
        "https://www.linkedin.com/in/ann-lee-123456/",
        "github.com/annlee",
        "https://annlee.dev/portfolio",
        "www.example.com",
        "@ann_lee",
        "http://example.com/project?id=3",
    ],
)
def test_links_and_handles_are_masked(link: str) -> None:
    result = _sanitized(f"Ann Lee\n{link}" + BODY + f"See {link} for my work.")

    assert result.split("\n")[1] == "[LINK]"
    assert "See [LINK] for my work." in result


@pytest.mark.parametrize(
    "line",
    [
        "Gender: Female",
        "Sex: F",
        "Age: 34",
        "Marital Status: Married",
        "Nationality: Ukrainian",
        "Religion: Catholic",
        "Pronouns: she/her",
        "Children: 2",
        "34 years old, married, two children",
        "Marital status | Single",
        "Nationality | Irish",
        "He/Him",
    ],
)
def test_lines_stating_protected_characteristics_are_removed_whole(line: str) -> None:
    result = _sanitized(f"Ann Lee\n{line}" + BODY)

    assert result.split("\n")[:2] == ["[NAME]", "[REDACTED]"]
    gone = ("Female", "34", "Married", "Ukrainian", "Catholic", "she/her", "Single", "Irish", "He/Him", "children")
    for word in gone:
        assert word not in result


def test_protected_values_in_a_personal_details_block_are_removed() -> None:
    text = (
        "Ann Lee" + BODY
        + "Personal Details\nDate of birth | 12.03.1988\nNationality | Irish\nMarital status | Single\n"
        + "Driving licence | Full, clean\nMale"
    )

    result = _sanitized(text)

    for word in ("1988", "Irish", "Single", "Male", "Nationality", "Marital"):
        assert word not in result
    assert "Driving licence | Full, clean" in result


def test_work_that_mentions_age_or_gender_is_kept() -> None:
    line = "Managed age verification for the store and led the gender pay gap review."

    assert line in _sanitized("Ann Lee" + BODY + line)


def test_referees_are_dropped_with_their_contacts() -> None:
    text = (
        "Ann Lee" + BODY
        + "References\nDr. Tobias Ellingham, Head of Analytics, Acme\ntobias.ellingham@example.org, +44 20 7946 0321\n"
        + "Skills\nSQL"
    )

    result = _sanitized(text)

    assert "Ellingham" not in result and "Tobias" not in result
    assert result.split("\n")[-4:] == ["References", "[REDACTED]", "Skills", "SQL"]


def test_sanitizing_twice_changes_nothing() -> None:
    text = (
        "Ann Lee\n14 Larkspur Lane, Belfast BT7 1NN\n"
        "+380 44 555 01 42 | ann.lee@example.com | linkedin.com/in/ann-lee\n"
        "Date of birth: 12 March 1988\nNationality: Irish" + BODY + "Ann presented the results."
    )

    once = sanitize(text)

    assert sanitize(once.text).text == once.text


def test_contains_personal_data_recognises_names_and_contacts() -> None:
    names = sanitize("Ann Lee\nann@example.com" + BODY).names

    assert contains_personal_data("Report by Ann Lee", names)
    assert contains_personal_data("write to someone@example.com", ())
    assert contains_personal_data("call +380 44 555 01 42", ())
    assert contains_personal_data("see linkedin.com/in/someone", ())
    assert not contains_personal_data("Senior Data Analyst", names)
    assert not contains_personal_data("Led a team of 12 analysts in 2020 - 2022.", names)


@pytest.mark.parametrize(
    ("header", "parts"),
    [
        ("DR. JOHN A. SMITH, PhD", ("john", "smith")),
        ("Anneke van der Berg", ("anneke", "berg")),
        ("Siobhan O'Connor", ("siobhan", "connor")),
        ("Jean-Luc Picard", ("jean", "luc", "picard")),
        ("MARÍA JOSÉ GARCÍA LÓPEZ", ("maría", "garcía", "lópez")),
        ("Curriculum Vitae of Tomasz Wiśniewski", ("tomasz", "wiśniewski")),
        ("Mr Oluwaseun Adebayo-Williams", ("oluwaseun", "adebayo", "williams")),
        ("K. Müller", ("müller",)),
        ("SMITH, John", ("smith", "john")),
        ("Katarzyna Nowak, MBA, ACCA", ("katarzyna", "nowak")),
        ("Björn Åkesson | Product Designer", ("björn", "åkesson")),
        ("Seán Ó Briain", ("seán", "briain")),
    ],
)
def test_names_of_many_shapes_are_masked_everywhere(header: str, parts: tuple[str, ...]) -> None:
    family = header.replace(",", " ").split("|")[0].split()[-1]
    if family in ("PhD", "ACCA"):
        family = parts[-1].capitalize()

    result = _sanitized(f"{header}\njob@example.com" + BODY + f"Report signed by {family}.")

    lowered = result.lower()
    assert all(part not in lowered for part in parts)
    assert "[NAME]" in result.split("\n")[0]
    assert "Report signed by [NAME]." in result


@pytest.mark.parametrize("header", ["Senior Product Designer", "Project Manager | Scrum Master", "Registered Nurse"])
def test_a_job_title_in_the_first_line_is_kept(header: str) -> None:
    assert _sanitized(header + "\njob@example.com" + BODY).split("\n")[0] == header


@pytest.mark.parametrize(
    "line",
    [
        "Musterstraße 12, 10115 Berlin",
        "12 rue de la Paix, 75002 Paris",
        "Calle Mayor 5, 28013 Madrid",
        "Keizersgracht 123, 1015 CJ Amsterdam",
        "ul. Długa 5, 31-147 Kraków",
    ],
)
def test_addresses_in_other_national_formats_are_masked_in_the_header(line: str) -> None:
    assert _sanitized(f"Ann Lee\n{line}\nann@example.com" + BODY).split("\n")[1] == "[ADDRESS]"


@pytest.mark.parametrize(
    "line", ["07700 900123", "555 0100", "tel.: 555 0100", "Phone 020 7946 0958", "0044 20 7946 0958"]
)
def test_local_phone_numbers_are_masked_in_the_header(line: str) -> None:
    masked = _sanitized(f"Ann Lee\n{line}\nann@example.com" + BODY).split("\n")[1]

    assert "[PHONE]" in masked and not any(char.isdigit() for char in masked)


@pytest.mark.parametrize(
    "line",
    [
        "Date of Birth 03 Nov 1990 | Nationality British | Status Single",
        "Single, no children",
        "Status: Married",
        "Male, 39 years old",
        "Place of birth: Cork",
        "Visa status: EU citizen",
    ],
)
def test_combined_personal_details_lines_are_removed(line: str) -> None:
    assert _sanitized(f"Ann Lee\n{line}\nann@example.com" + BODY).split("\n")[1] == "[REDACTED]"


def test_header_tagline_with_numbers_is_not_taken_for_contact_data() -> None:
    for line in ("Senior Analyst | 8 years of experience", "ISO 9001 Lead Auditor", "Available from 2025"):
        assert _sanitized(f"Ann Lee\n{line}\nann@example.com" + BODY).split("\n")[1] == line
