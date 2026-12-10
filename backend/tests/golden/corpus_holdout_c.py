"""The held-back test split, part 3: finance and healthcare (r17 - r20).

Not to be read by anybody who writes a parser; see ``corpus_holdout_a``.
Everything here is invented.
"""
from __future__ import annotations

from .specification import (
    DateStyle,
    Detail,
    EducationSpec,
    Extra,
    LayoutStyle,
    Person,
    Referee,
    ResumeSpec,
    RoleSpec,
    SkillGroup,
)

# --------------------------------------------------------------------------
# r17 - finance, PDF, one column, employer first, five jobs that overlap
# --------------------------------------------------------------------------

_WHITLOCK = Person(
    name="Cordelia Whitlock",
    given="Cordelia",
    family="Whitlock",
    suffix=", ACMA",
    email="c.whitlock@example.com",
    phone="0121 496 0417",
    address=("<<address:Flat 4, 29 Tennant Row>>, Birmingham <<address:B99 3QT>>",),
)

R17 = ResumeSpec(
    id="r17",
    split="test",
    fmt="pdf",
    domain="finance",
    person=_WHITLOCK,
    summary=(
        "Chartered management accountant with fourteen years in food manufacturing and social housing. I explain "
        "numbers to people who did not train in them, and I have taught the subject to evening students."
    ),
    skills=(
        SkillGroup(
            "Finance",
            (
                "{{Management Accounts|Management accounts}}",
                "{{Budgeting|budgeting}}",
                "{{Forecasting|forecasting}}",
                "{{Variance Analysis|variance analysis}}",
                "{{Financial Modeling|financial modelling}}",
            ),
        ),
        SkillGroup(
            "Systems",
            (
                "{{Microsoft Excel|Excel}} (advanced)",
                "{{Sage 200}}",
                "{{Microsoft Dynamics 365|Dynamics 365}}",
                "{{Power BI}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Finance Business Partner",
            employer="Mercia Housing Trust",
            location="Birmingham",
            start="2021-06",
            bullets=(
                "Partner to the property and development directors on a £64M budget; lead the annual "
                "{{Budgeting|budgeting}} round and the monthly {{Forecasting|forecasting}}.",
                "Built the scheme-appraisal model in {{Microsoft Excel|Excel}} that every new development now "
                "goes through ({{Financial Modeling|financial modelling}} with "
                "{{Discounted Cash Flow|discounted cash flow}}).",
                "Prepare the {{Management Accounts|management accounts}} and the board pack; reporting moved "
                "from working day 12 to day 7.",
                "Sponsor of the move from {{Sage 200}} to {{Microsoft Dynamics 365|Dynamics 365}}.",
            ),
        ),
        RoleSpec(
            title="Visiting Lecturer",
            employer="Selly Hill College of Business",
            location="Birmingham",
            start="2019-09",
            end="2023-06",
            bullets=(
                "Taught the evening {{Management Accounting|management accounting}} module to thirty part-time "
                "students each term.",
            ),
        ),
        RoleSpec(
            title="Management Accountant",
            employer="Brindley Canal Foods Ltd",
            location="Wolverhampton",
            start="2016-03",
            end="2021-05",
            bullets=(
                "Produced the monthly {{Management Accounts|management accounts}}, "
                "{{Variance Analysis|variance analysis}} and {{Standard Costing|standard costing}} for two "
                "factories.",
                "Ran the stock counts and the {{Month-End Close|month-end close}} journals in {{Sage 200}}.",
                "Automated the sales-margin report with {{Power Query}} and {{Power BI}}.",
            ),
        ),
        RoleSpec(
            title="Honorary Treasurer",
            employer="Moseley Road Community Arts",
            location="Birmingham",
            start="2017-01",
            end="2020-12",
            bullets=(
                "Kept the books of a charity with an income of £180k, prepared its annual accounts and dealt "
                "with the independent examiner.",
            ),
        ),
        RoleSpec(
            title="Accounts Assistant",
            employer="Hockley Jewellery Casting Co.",
            location="Birmingham",
            start="2012-09",
            end="2016-02",
            bullets=(
                "Purchase and sales ledgers, {{Bank Reconciliation|bank reconciliations}}, "
                "{{Credit Control|credit control}} and {{VAT Returns|VAT returns}}.",
                "Studied for the CIMA examinations on day release.",
            ),
        ),
    ),
    education=(
        EducationSpec("CIMA Professional Qualification", "Chartered Institute of Management Accountants", "2018"),
        EducationSpec("BSc (Hons) Economics", "University of Warwickshire", "2009 – 2012"),
    ),
    extras=(
        Extra("interests", ("Canal boating, choral singing, school governor.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="centered",
        order=("summary", "skills", "experience", "education", "interests"),
        headings=(("summary", "Profile"), ("skills", "Core Skills"), ("experience", "Employment")),
        heading_case="upper",
        role="employer_first",
        skills="comma",
        education="split",
        dates=DateStyle(month="MM/YYYY", separator=" - ", present="present"),
        footer=_WHITLOCK.marked_name() + "\t" + _WHITLOCK.marked_phone() + "\tPage #PAGE# of #PAGES#",
        running_first=True,
    ),
    features=(
        "five jobs, two of them part-time ones that overlap the main jobs",
        "employer on the first line of each job, title and numeric dates (06/2021 - present) on the second",
        "street address and postcode on the contact line",
        "footer with the name and the phone number on every page, read before the body",
        "a voluntary post listed among the jobs",
    ),
)

# --------------------------------------------------------------------------
# r18 - finance, DOCX, one column, dotted numeric dates, personal details on labelled lines
# --------------------------------------------------------------------------

_HAVLICEK = Person(
    name="Zdeněk Havlíček-Braun",
    given="Zdeněk",
    family="Havlíček-Braun",
    email="zdenek.havlicek@example.com",
    phone="+49 (0)30 23125 884",
    address=("<<address:Gneisenaustraße 114>>, <<address:10961>> Berlin",),
    details=(
        Detail("birth_date", "Date of birth", "19.04.1986", also=("1986",)),
        Detail("place_of_birth", "Place of birth", "Brno", item="Place of birth Brno"),
        Detail("nationality", "Nationality", "Czech", item="Nationality Czech"),
        Detail("marital_status", "Marital status", "single", item="Marital status single"),
    ),
)

R18 = ResumeSpec(
    id="r18",
    split="test",
    fmt="docx",
    domain="finance",
    person=_HAVLICEK,
    tagline="Curriculum Vitae",
    skills=(
        SkillGroup(
            "",
            (
                "{{Financial Modeling|Financial modelling}}",
                "{{Forecasting|forecasting}}",
                "{{Variance Analysis|variance analysis}}",
                "{{Cost Accounting|cost accounting}}",
                "{{IFRS}}",
                "{{SAP}}",
                "{{Microsoft Excel|MS Excel}}",
                "{{SQL}}",
                "{{Power BI}}",
                "{{Tableau}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior Financial Analyst",
            employer="Spreebogen Mobility AG",
            location="Berlin",
            start="2021-07",
            bullets=(
                "Own the three-year plan and the monthly {{Forecasting|forecasting}} of the leasing division "
                "(revenue of €210M).",
                "Built the profitability model by contract cohort in {{Microsoft Excel|Excel}} and {{SQL}}; it "
                "replaced four separate spreadsheets.",
                "Business cases and {{Financial Modeling|financial modelling}} for two acquisitions.",
                "Prepare the monthly reporting package for the management board under {{IFRS}}.",
            ),
        ),
        RoleSpec(
            title="Financial Analyst",
            employer="Spreebogen Mobility AG",
            location="Berlin",
            start="2018-02",
            end="2021-06",
            bullets=(
                "{{Variance Analysis|Variance analysis}} of fleet costs and monthly cost-centre reports for "
                "forty managers.",
                "Supported the {{Month-End Close|month-end close}} and the auditors' requests.",
                "Introduced {{Power BI}} dashboards for the workshop network.",
            ),
        ),
        RoleSpec(
            title="Junior Controller",
            employer="Havelland Maschinenbau GmbH",
            location="Potsdam",
            start="2014-10",
            end="2018-01",
            bullets=(
                "{{Cost Accounting|Cost accounting}} and product costing for a machine builder with 300 employees.",
                "Prepared the annual budget with the department heads.",
                "Key user of the controlling module of {{SAP}}.",
            ),
        ),
        RoleSpec(
            title="Working Student, Accounting",
            employer="Elbe Papierwerke AG",
            location="Dresden",
            start="2012-04",
            end="2014-03",
            bullets=("Posted incoming invoices, reconciled accounts and helped with the year-end inventory.",),
        ),
    ),
    education=(
        EducationSpec(
            "MSc Business Administration (Finance)",
            "Oderland University of Applied Sciences",
            "2012 – 2014",
        ),
        EducationSpec("BSc Economics", "Svratka University, Brno", "2005 – 2009"),
    ),
    extras=(
        Extra("languages", ("Czech (native)", "German (C1)", "English (C1)"), form="inline"),
        Extra("courses", ("{{Tableau}} Desktop fundamentals (2022)", "Presenting to boards (2023)"), form="bullets"),
        Extra("interests", ("Road cycling", "choir", "board games"), form="inline"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="labeled",
        contact_labels=("Address", "Phone", "E-mail"),
        order=("experience", "education", "skills", "languages", "courses", "interests"),
        headings=(
            ("experience", "Professional Experience"),
            ("skills", "Skills"),
            ("courses", "Further Training"),
        ),
        heading_case="title",
        heading_mode="style",
        role="title_dates_then_employer",
        bullet_mode="list",
        skills="comma",
        education="split",
        dates=DateStyle(month="MM.YYYY", separator=" – ", ongoing="since {start}"),
        header="Curriculum Vitae\t" + _HAVLICEK.marked_name(),
    ),
    features=(
        "numeric dates with dots: '02.2018 – 06.2021', ongoing job 'since 07.2021'",
        "personal details on labelled lines under the name: date and place of birth, nationality, marital status",
        "name with letters outside Latin-1; street address with a postcode",
        "name in the page header part; no summary",
        "two jobs at one employer",
    ),
)

# --------------------------------------------------------------------------
# r19 - healthcare, PDF, saturated with personal data, the same title three times
# --------------------------------------------------------------------------

_SANDOVAL = Person(
    name="Maria Lourdes Sandoval-Reyes",
    given="Maria Lourdes",
    family="Sandoval-Reyes",
    suffix=", RN",
    email="mlsandoval.reyes@example.com",
    phone="+63 917 555 0138",
    address=("<<address:Blk 14 Lot 9, Sampaguita Street>>, Quezon City, <<address:1128>> Metro Manila",),
    details=(
        Detail("birth_date", "Date of Birth", "October 9, 1991", also=("1991",)),
        Detail("place_of_birth", "Place of Birth", "Iloilo City", item="Place of Birth Iloilo City"),
        Detail("age", "Age", "35", item="Age 35"),
        Detail("gender", "Sex", "Female"),
        Detail("marital_status", "Civil Status", "Married"),
        Detail("nationality", "Citizenship", "Filipino", item="Citizenship Filipino"),
        Detail("religion", "Religion", "Roman Catholic"),
    ),
)

_WORDS_TO = DateStyle(month="Month YYYY", separator=" to ", present="Present")

R19 = ResumeSpec(
    id="r19",
    split="test",
    fmt="pdf",
    domain="healthcare",
    person=_SANDOVAL,
    summary=(
        "Critical-care nurse with fifteen years of bedside experience in the Philippines and Qatar, the last "
        "eight in adult intensive care. Seeking a senior staff nurse post in an intensive care unit."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Advanced Cardiac Life Support|ACLS}}",
                "{{Basic Life Support|BLS}}",
                "{{Pediatric Advanced Life Support|PALS}}",
                "{{Ventilator Management|ventilator management}}",
                "{{Hemodynamic Monitoring|haemodynamic monitoring}}",
                "{{IV Therapy|IV therapy}}",
                "{{Triage|triage}}",
                "{{Cerner}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior Staff Nurse",
            employer="Corniche Specialist Hospital",
            location="Doha, Qatar",
            start="2021-03",
            bullets=(
                "Charge nurse of a 16-bed adult intensive care unit, leading a shift of nine.",
                "Care for ventilated patients, including {{Ventilator Management|ventilator management}}, "
                "{{Hemodynamic Monitoring|haemodynamic monitoring}} and vasoactive infusions.",
                "Preceptor for newly hired nurses; run the unit's {{Basic Life Support|BLS}} refresher sessions.",
                "Member of the {{Infection Control|infection control}} link team: central-line infections fell "
                "from 2.1 to 0.6 per thousand line days.",
                "Relief charge nurse of the cardiac intensive care unit when it is short of staff.",
            ),
        ),
        RoleSpec(
            title="Staff Nurse",
            employer="Corniche Specialist Hospital",
            location="Doha, Qatar",
            start="2018-01",
            end="2021-02",
            bullets=(
                "Direct care of critically ill adults: {{Patient Assessment|patient assessment}}, "
                "{{Medication Administration|medication administration}}, {{IV Therapy|IV therapy}} and "
                "charting in {{Cerner}}.",
                "Assisted with bedside procedures and the transfer of ventilated patients.",
                "Took part in the daily multidisciplinary rounds and updated the families after each.",
            ),
        ),
        RoleSpec(
            title="Staff Nurse",
            employer="San Rafael Doctors Medical Center",
            location="Quezon City",
            start="2014-06",
            end="2017-11",
            bullets=(
                "Emergency room: {{Triage|triage}} of up to 120 patients a shift, {{ECG}} recording and "
                "{{Phlebotomy|phlebotomy}}.",
                "Assisted with resuscitation and minor procedures.",
                "Floated to the paediatric emergency room during the rainy-season surge.",
            ),
        ),
        RoleSpec(
            title="Staff Nurse",
            employer="Panay Gulf Provincial Hospital",
            location="Iloilo",
            start="2012",
            end="2014",
            bullets=(
                "Medical-surgical ward of forty beds: {{Wound Care|wound care}}, pre- and post-operative care.",
                "Rotated through the orthopaedic and the medical wards.",
            ),
        ),
        RoleSpec(
            title="Volunteer Nurse",
            employer="Santa Barbara Rural Health Unit",
            location="Iloilo",
            start="2011-10",
            end="2012-03",
            bullets=(
                "Assisted in immunisation clinics and prenatal check-ups; recorded {{Vital Signs|vital signs}}.",
            ),
        ),
    ),
    education=(EducationSpec("Bachelor of Science in Nursing", "Western Panay University", "2007 – 2011"),),
    extras=(
        Extra(
            "certifications",
            (
                "Registered Nurse, Professional Regulation Commission, Philippines (2011)",
                "Registered General Nurse, Qatar Council for Healthcare Practitioners (2018)",
                "{{Advanced Cardiac Life Support|ACLS}} and {{Basic Life Support|BLS}} provider, renewed 2025",
            ),
            form="bullets",
        ),
        Extra(
            "courses",
            (
                "Basic Critical Care Course for Nurses, Doha (2019)",
                "Seminar on Patient Safety and Quality Improvement, Manila (2016)",
                "{{IV Therapy|Intravenous Therapy}} Training Program, Quezon City (2014)",
            ),
            form="bullets",
        ),
    ),
    referees=(
        Referee(
            name="Dr. Tariq Al-Rumaihi",
            given="Tariq",
            family="Al-Rumaihi",
            position="Head of Critical Care, Corniche Specialist Hospital",
            email="t.alrumaihi@example.org",
            phone="+974 5550 1166",
        ),
        Referee(
            name="Imelda Katigbak-Tan",
            given="Imelda",
            family="Katigbak-Tan",
            position="Chief Nurse, San Rafael Doctors Medical Center",
            phone="+63 2 8555 0147",
        ),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="centered",
        order=("summary", "experience", "skills", "education", "certifications", "courses", "details", "references"),
        headings=(
            ("summary", "Objective"),
            ("experience", "Clinical Experience"),
            ("skills", "Core Competencies"),
            ("certifications", "Licenses and Certifications"),
            ("courses", "Trainings and Seminars Attended"),
            ("details", "Personal Information"),
            ("references", "Character References"),
        ),
        heading_case="upper",
        role="title_line",
        skills="comma",
        education="one_line",
        dates=_WORDS_TO,
        footer="Resume of " + _SANDOVAL.marked_name() + " | " + _SANDOVAL.marked_email() + "\tPage #PAGE# of #PAGES#",
        running_first=True,
        meta_author=_SANDOVAL.marked_name(),
    ),
    features=(
        "saturated with personal data: a block with date and place of birth, age, sex, civil status, citizenship "
        "and religion near the end",
        "street address; two referees with names, an email address and phone numbers",
        "footer with the name and the email address on every page; name in the document properties",
        "the same job title three times in a row, at three employers",
        "dates with words: 'January 2018 to February 2021', 'March 2021 to Present'",
        "one job shown with years only; a six-month volunteer post listed as the first job",
        "two given names and a hyphenated family name",
    ),
)

# --------------------------------------------------------------------------
# r20 - healthcare administration, DOCX, table (period | description), name in capitals
# --------------------------------------------------------------------------

_DELACROIX = Person(
    name="MARGUERITE DELACROIX-NYE",
    given="Marguerite",
    family="Delacroix-Nye",
    email="mdelacroixnye@example.com",
    phone="512.555.0166",
    location="Round Rock, TX",
)

R20 = ResumeSpec(
    id="r20",
    split="test",
    fmt="docx",
    domain="healthcare",
    person=_DELACROIX,
    summary=(
        "Practice manager with thirteen years in outpatient clinics, from the front desk through the billing "
        "office to running a six-provider primary-care practice."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Medical Billing|Medical billing}}",
                "{{Medical Coding|medical coding}}",
                "{{ICD-10}}",
                "{{CPT}}",
                "{{HIPAA}}",
                "{{Epic}}",
                "{{Insurance Verification|insurance verification}}",
                "{{Appointment Scheduling|appointment scheduling}}",
                "{{Microsoft Office|MS Office}}",
                "{{QuickBooks}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Practice Manager",
            employer="Brushy Creek Family Medicine",
            location="Round Rock, TX",
            start="2020-08",
            bullets=(
                "Run a six-provider primary-care practice with nineteen staff.",
                "Oversee {{Medical Billing|medical billing}} and {{Insurance Verification|insurance verification}}; "
                "unpaid claims older than 60 days down by half.",
                "Led the move to {{Epic}} and trained every employee on it.",
                "Responsible for {{HIPAA}} compliance and the annual {{OSHA}} training.",
                "Keep the practice's books in {{QuickBooks}} and prepare the monthly figures for the owners.",
            ),
        ),
        RoleSpec(
            title="Medical Billing Specialist",
            employer="Hill Country Orthopedics",
            location="Austin, TX",
            start="2016-05",
            end="2020-07",
            bullets=(
                "Coded and submitted about 900 claims a month ({{Medical Coding|medical coding}} with {{ICD-10}} "
                "and {{CPT}}).",
                "Worked denials and appeals with commercial and government payers.",
            ),
        ),
        RoleSpec(
            title="Medical Receptionist",
            employer="Hill Country Orthopedics",
            location="Austin, TX",
            start="2013-03",
            end="2016-04",
            bullets=(
                "Checked in up to 80 patients a day and handled {{Appointment Scheduling|appointment scheduling}} "
                "for five surgeons.",
                "Answered a six-line phone and collected co-pays.",
            ),
        ),
        RoleSpec(
            title="Front Desk Associate",
            employer="Lone Star Fitness Club",
            location="Pflugerville, TX",
            start="2011",
            end="2013",
            bullets=("Opened the club at 5 a.m., sold memberships and handled the till.",),
        ),
    ),
    education=(
        EducationSpec(
            "Associate of Applied Science, Health Information Technology",
            "Travis Ridge Community College",
            "2013",
        ),
    ),
    extras=(
        Extra(
            "certifications",
            ("Certified Professional Coder (CPC), 2017", "Certified Medical Manager, 2022"),
            form="bullets",
        ),
    ),
    style=LayoutStyle(
        kind="table",
        page="LETTER",
        font="sans",
        contact="centered",
        contact_separator="  •  ",
        order=("summary", "skills", "experience", "education", "certifications"),
        headings=(("summary", "Professional Summary"), ("experience", "Work History")),
        heading_case="upper",
        heading_mode="bold",
        table_form="europass",
        bullet="•",
        bullet_mode="list",
        skills="comma",
        dates=DateStyle(month="Mon YYYY", separator=" - "),
    ),
    features=(
        "one table row per job: period in the left cell; title, employer and duties in the right cell",
        "name in capital letters; phone number written with dots",
        "dates with a hyphen: 'May 2016 - Jul 2020', 'Aug 2020 - Present'",
        "two jobs at one employer; oldest job shown with years only",
        "a credential (CPC) that is not a skill",
    ),
)

RESUMES = (R17, R18, R19, R20)
