"""The dev split: six resumes the parser author is allowed to see.

They are a sample of the same population as the test split - the same kinds
of layout, date style, noise and personal data - not an easier or a harder
one. Everything here is invented.
"""
from __future__ import annotations

from .specification import (
    DateStyle,
    Detail,
    EducationSpec,
    Extra,
    LayoutStyle,
    Link,
    Person,
    Referee,
    ResumeSpec,
    RoleSpec,
    SkillGroup,
)

# --------------------------------------------------------------------------
# r01 - software, PDF, one column, bullets, running footer with name and email
# --------------------------------------------------------------------------

_RENKVIST = Person(
    name="Tobias Renkvist",
    given="Tobias",
    family="Renkvist",
    email="tobias.renkvist@example.com",
    phone="+1 (512) 555-0142",
    location="Austin, TX",
    links=(
        Link("linkedin.com/in/tobias-renkvist", handle="tobias-renkvist"),
        Link("github.com/trenkvist", handle="trenkvist"),
    ),
)

R01 = ResumeSpec(
    id="r01",
    split="dev",
    fmt="pdf",
    domain="software",
    person=_RENKVIST,
    tagline="Senior Backend Engineer",
    summary=(
        "Backend engineer with twelve years of experience building {{Python}} and {{Go}} services for logistics "
        "and ticketing platforms. Comfortable owning a service from design review to on-call, and happiest when "
        "a slow system gets measurably faster. Looking for a staff-level role on a platform or infrastructure team."
    ),
    skills=(
        SkillGroup("Languages", ("{{Python}}", "{{Go}}", "{{JavaScript|JS}}", "{{SQL}}")),
        SkillGroup("Frameworks", ("{{FastAPI}}", "{{Django}}", "{{React}}")),
        SkillGroup("Data", ("{{PostgreSQL|Postgres}}", "{{Redis}}", "{{Apache Kafka|Kafka}}")),
        SkillGroup("Infrastructure", ("{{Docker}}", "{{Kubernetes|K8s}}", "{{AWS}}", "{{Terraform}}")),
        SkillGroup("Tools", ("{{Git}}", "{{GitHub Actions}}", "{{Jenkins}}", "{{Grafana}}")),
    ),
    roles=(
        RoleSpec(
            title="Senior Backend Engineer",
            employer="Kestrel Freight Systems",
            location="Austin, TX",
            start="2022-04",
            bullets=(
                "Lead a team of five building the shipment-tracking platform: {{Python}} services on "
                "{{Kubernetes}} processing 4M events a day through {{Apache Kafka|Kafka}}.",
                "Cut p95 latency of the pricing API from 480 ms to 120 ms by redesigning {{PostgreSQL}} indexes "
                "and adding a {{Redis}} cache.",
                "Designed the event schema and the replay tooling that let support staff answer "
                "where-is-my-shipment questions without calling an engineer.",
                "Moved deployments from {{Jenkins}} to {{GitHub Actions}}; a release now takes 12 minutes "
                "instead of an hour.",
                "Wrote the service template the other teams start from: {{Docker}} image, health checks, "
                "structured logging and dashboards in {{Grafana}}.",
                "Mentor three engineers and run the backend hiring loop.",
            ),
        ),
        RoleSpec(
            title="Backend Engineer",
            employer="Lumen Harbor Labs",
            location="Remote",
            start="2019-02",
            end="2022-03",
            bullets=(
                "Built {{REST API|REST APIs}} in {{FastAPI}} for a carrier marketplace used by 300 freight brokers.",
                "Replaced the nightly batch exports to brokers with webhooks, which ended a whole class of "
                "late-data complaints.",
                "Wrote the company's first {{Go}} service, a rate limiter in front of partner integrations "
                "that speaks {{gRPC}}.",
                "Wrote the {{pytest}} suite of the billing module and brought its coverage from 40% to 85%.",
                "Provisioned staging environments on {{AWS}} with {{Terraform}}.",
                "Paired with the analysts on the first dynamic-pricing experiments.",
                "On call one week in five; wrote the runbooks for the payment and quoting services and led "
                "the post-incident reviews for both.",
            ),
        ),
        RoleSpec(
            title="Software Engineer",
            employer="Pinecrest Ticketing",
            location="Denver, CO",
            start="2016-07",
            end="2018-10",
            bullets=(
                "Developed the seat-reservation engine in {{Django}}, handling on-sale peaks of 20,000 "
                "concurrent buyers.",
                "Added full-text event search on {{Elasticsearch}}.",
                "Migrated reporting queries from {{MySQL}} to {{PostgreSQL|Postgres}}.",
                "Built the box-office dashboard in {{React}} together with one front-end developer.",
                "Cut the monthly hosting bill by a third by right-sizing the database and the worker pool.",
                "Set up nightly load tests that replayed the previous on-sale against the staging system.",
            ),
        ),
        RoleSpec(
            title="Junior Web Developer",
            employer="Bluefinch Studio",
            location="Denver, CO",
            start="2014-09",
            end="2016-06",
            bullets=(
                "Built client websites with {{PHP}}, {{JavaScript}} and {{jQuery}}.",
                "Maintained a shared {{Linux}} hosting server for forty small-business customers.",
                "Answered support tickets from customers and trained two of them to edit their own pages.",
                "Wrote a small invoicing tool that the studio still uses.",
            ),
        ),
        RoleSpec(
            title="Software Engineering Intern",
            employer="Arkadia Mapping",
            location="Boulder, CO",
            start="2013-06",
            end="2013-08",
            bullets=(
                "Wrote {{Python}} scripts that checked map tiles for missing street names before each release.",
                "Fixed bugs in the command-line tools of the tile server and documented how to run them.",
            ),
        ),
    ),
    education=(EducationSpec("BSc Computer Science", "Colorado Mesa Institute of Technology", "2010 – 2014"),),
    extras=(
        Extra(
            "certifications",
            (
                "{{AWS}} Certified Solutions Architect – Associate (2021)",
                "Certified {{Kubernetes}} Administrator (2023)",
            ),
        ),
        Extra(
            "projects",
            (
                "Maintainer of an open-source {{Python}} client for carrier tracking feeds, used by about "
                "forty companies.",
                "Talk \"Zero-downtime {{PostgreSQL|Postgres}} migrations\" at the Lone Star Backend Meetup, 2023.",
                "Volunteer instructor at a weekend coding club for teenagers, teaching {{Git}} and the "
                "basics of {{SQL}}.",
            ),
        ),
        Extra("interests", ("Trail running, home espresso, restoring a 1978 sailboat.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="single",
        page="LETTER",
        font="sans",
        contact="centered",
        order=("summary", "skills", "experience", "projects", "education", "certifications", "interests"),
        headings=(
            ("skills", "Technical Skills"),
            ("experience", "Professional Experience"),
            ("projects", "Projects and Talks"),
        ),
        role="title_line",
        skills="comma",
        education="split",
        dates=DateStyle(month="Mon YYYY"),
        footer=_RENKVIST.marked_name() + " · " + _RENKVIST.marked_email() + " · Page #PAGE# of #PAGES#",
        running_first=True,
        meta_title="Resume - " + _RENKVIST.marked_name(),
        meta_author=_RENKVIST.marked_name(),
    ),
    features=(
        "skills section grouped by kind, further skills only in bullets",
        "aliases: JS, Postgres, K8s, Kafka",
        "two pages; footer with name and email on each, read before the body of the page",
        "name in the document properties",
        "five jobs with a gap between two of them; a three-month internship",
    ),
)

# --------------------------------------------------------------------------
# r02 - sales, PDF, two columns with a skills sidebar on the left
# --------------------------------------------------------------------------

_ETXANDI = Person(
    name="Marisol Etxandi",
    given="Marisol",
    family="Etxandi",
    email="m.etxandi@example.org",
    phone="+44 161 496 0173",
    location="Manchester, UK",
    links=(Link("linkedin.com/in/marisol-etxandi", handle="marisol-etxandi"),),
)

_NUMERIC = DateStyle(month="MM/YYYY", present="present")

R02 = ResumeSpec(
    id="r02",
    split="dev",
    fmt="pdf",
    domain="sales",
    person=_ETXANDI,
    tagline="Senior Account Executive - B2B payments",
    summary=(
        "Account executive with nine years in B2B sales, the last seven selling payment services to mid-market "
        "retailers and hospitality groups. Known for patient discovery, active listening and persistence."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Salesforce}}",
                "{{HubSpot}}",
                "{{LinkedIn Sales Navigator}}",
                "{{Microsoft Excel|MS Excel}}",
                "{{Microsoft PowerPoint|PowerPoint}}",
                "{{Lead Generation|Lead generation}}",
                "{{Cold Calling|Cold calling}}",
                "{{Contract Negotiation|Contract negotiation}}",
                "{{Sales Forecasting|Sales forecasting}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior Account Executive",
            employer="Halcyon Payments",
            location="Manchester",
            start="2022-03",
            bullets=(
                "Own a book of 45 mid-market accounts worth £3.2M in annual recurring revenue; 118% of quota "
                "in 2024 and 109% in 2025.",
                "Run the full cycle from discovery to {{Contract Negotiation|contract negotiation}}, with deals "
                "of £40k to £250k.",
                "Keep the forecast in {{Salesforce}} within 5% of actuals each quarter and present the "
                "{{Sales Forecasting|sales forecasting}} review to the regional director.",
                "Coach two new account executives through their first year.",
            ),
        ),
        RoleSpec(
            title="Account Executive",
            employer="Halcyon Payments",
            location="Manchester",
            start="2019-06",
            end="2022-02",
            bullets=(
                "Closed 61 new merchant accounts in the hospitality segment.",
                "Built outbound sequences in {{HubSpot}} and {{LinkedIn Sales Navigator}} that produced a third "
                "of the team's meetings.",
                "Introduced a shared {{Microsoft Excel|MS Excel}} model for commission checks, later adopted by "
                "the finance team.",
            ),
        ),
        RoleSpec(
            title="Business Development Representative",
            employer="Northgate Telecom",
            location="Leeds",
            start="2017-01",
            end="2019-05",
            bullets=(
                "Booked 15 to 20 qualified meetings a month through {{Cold Calling|cold calling}} and "
                "{{Lead Generation|lead generation}} campaigns aimed at regional retailers.",
                "Kept contact records clean in {{Zoho CRM}} and wrote the team's first call scripts.",
            ),
        ),
        RoleSpec(
            title="Sales Assistant",
            employer="Dunmore & Finch Outfitters",
            location="Leeds",
            start="2014",
            end="2016",
            bullets=("Served customers on the shop floor, handled returns and trained seasonal staff on the till.",),
        ),
    ),
    education=(
        EducationSpec("BA (Hons) Business Management", "University of Calderbridge", "2011 – 2014"),
        EducationSpec("Certificate in Professional Sales", "Northern Institute of Sales Practice", "2018"),
    ),
    extras=(
        Extra("languages", ("English – native", "Spanish – fluent", "Basque – conversational"), form="lines"),
        Extra("interests", ("Fell running", "Pottery", "Coaching a youth football team"), form="lines"),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="A4",
        font="sans",
        contact="sidebar",
        sidebar=("contact", "skills", "languages", "interests"),
        sidebar_side="left",
        order=("summary", "experience", "education"),
        headings=(("summary", "Profile"), ("experience", "Work History"), ("education", "Education & Training")),
        role="title_over_meta",
        skills="lines",
        education="two_lines",
        dates=_NUMERIC,
    ),
    features=(
        "two columns; the sidebar (contact, skills, languages, interests) comes first in the PDF",
        "numeric dates 01/2020 with a lower-case 'present'",
        "oldest job shown with years only",
        "two jobs at one employer",
        "alias: MS Excel",
    ),
)

# --------------------------------------------------------------------------
# r03 - healthcare, PDF, one column, prose, personal details and referees
# --------------------------------------------------------------------------

_KILVANE = Person(
    name="Bronagh Kilvane",
    given="Bronagh",
    family="Kilvane",
    suffix=", RGN",
    email="bronagh.kilvane@example.com",
    phone="+353 20 915 0147",
    address=("<<address:27 Larkspur Crescent>>, Galway, <<address:H91 X7K2>>",),
    details=(
        Detail("birth_date", "Date of birth", "14 March 1987", also=("1987",)),
        Detail("age", "Age", "39", item="Age 39"),
        Detail("nationality", "Nationality", "Irish", item="Nationality Irish"),
        Detail("marital_status", "Marital status", "Married"),
    ),
)

_LONG_HYPHEN = DateStyle(month="Month YYYY", separator=" - ", present="Present")

R03 = ResumeSpec(
    id="r03",
    split="dev",
    fmt="pdf",
    domain="healthcare",
    person=_KILVANE,
    summary=(
        "Registered general nurse with 17 years in acute and residential care. I {{!excel}} in busy wards where "
        "priorities change by the hour, and I am known for calm, clear communication with patients and families."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Basic Life Support|BLS}}",
                "{{Advanced Cardiac Life Support|ACLS}}",
                "{{Phlebotomy}}",
                "{{Catheterization|Catheterisation}}",
                "{{ECG}}",
                "{{Triage}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Clinical Nurse Manager",
            employer="St. Ailbe's University Hospital",
            location="Galway",
            start="2021-09",
            prose=(
                "Manage a 28-bed acute medical ward and a team of 34 nurses and healthcare assistants. Responsible "
                "for rostering, {{Infection Control|infection control}} audits and the ward's "
                "{{Discharge Planning|discharge planning}} process, which cut the average length of stay by 0.8 "
                "days. Introduced bedside handover and a falls-prevention checklist."
            ),
        ),
        RoleSpec(
            title="Staff Nurse",
            employer="St. Ailbe's University Hospital",
            location="Galway",
            start="2016-03",
            end="2021-08",
            prose=(
                "Delivered direct care on a busy medical-surgical ward: {{Patient Assessment|patient assessment}}, "
                "{{Medication Administration|medication administration}}, {{IV Therapy|IV therapy}} and "
                "{{Wound Care|wound care}}. Link nurse for {{Electronic Health Records|electronic health records}} "
                "during the hospital's move to {{Cerner}}."
            ),
        ),
        RoleSpec(
            title="Staff Nurse",
            employer="Corrib View Nursing Home",
            location="Galway",
            start="2012-10",
            end="2016-02",
            prose=(
                "Nursing care for 40 residents, many of them living with dementia. Led "
                "{{Palliative Care|palliative care}} planning with families and GPs and trained new staff in "
                "{{Manual Handling|manual handling}}."
            ),
        ),
        RoleSpec(
            title="Healthcare Assistant",
            employer="Ardfinnan Community Care",
            location="Tuam",
            start="2009",
            end="2012",
            prose="Helped residents with daily living and recorded {{Vital Signs|vital signs}} on every shift.",
        ),
    ),
    education=(
        EducationSpec("Postgraduate Diploma in Clinical Leadership", "Shannonside College of Nursing", "2020"),
        EducationSpec("BSc (Hons) General Nursing", "Shannonside College of Nursing", "2005 - 2009"),
    ),
    extras=(
        Extra(
            "certifications",
            ("Registered General Nurse, Nursing and Midwifery Board of Ireland (active registration)",),
            form="lines",
        ),
        Extra("languages", ("English (native)", "Irish (fluent)"), form="inline"),
    ),
    referees=(
        Referee(
            name="Orlaith Brannigan-Shaw",
            given="Orlaith",
            family="Brannigan-Shaw",
            position="Director of Nursing, St. Ailbe's University Hospital",
            email="orlaith.brannigan@example.org",
            phone="+353 20 915 0162",
        ),
        Referee(
            name="Dr. Eamon Tierneagh",
            given="Eamon",
            family="Tierneagh",
            position="Consultant Physician, St. Ailbe's University Hospital",
            phone="020 915 0188",
        ),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="serif",
        contact="labeled",
        contact_labels=("Address", "Mobile", "E-mail"),
        order=("summary", "experience", "skills", "education", "certifications", "languages", "references"),
        headings=(
            ("summary", "Personal Statement"),
            ("experience", "Employment History"),
            ("skills", "Clinical Skills"),
            ("education", "Education and Qualifications"),
            ("certifications", "Professional Registration"),
            ("references", "Referees"),
        ),
        heading_case="title",
        role="title_dates_then_employer",
        skills="comma",
        education="one_line",
        dates=_LONG_HYPHEN,
        footer="Curriculum Vitae – " + _KILVANE.marked_name() + "\tPage #PAGE#",
        running_first=False,
    ),
    features=(
        "jobs described in prose, without bullets",
        "the same job title twice",
        "personal details: date of birth, age, nationality, marital status",
        "two referees with their own names, email and phone numbers",
        "street address with a postcode",
        "footer with the name, read after the body of the page",
        "British spelling (Catheterisation); 'excel' used as a verb",
        "oldest job shown with years only",
    ),
)

# --------------------------------------------------------------------------
# r04 - finance, DOCX, table based, personal data table, header and footer parts
# --------------------------------------------------------------------------

_VOLNICEK = Person(
    name="Dariusz Volnicek",
    given="Dariusz",
    family="Volnicek",
    email="dariusz.volnicek@example.com",
    phone="+48 555 010 142",
    address=("<<address:ul. Lipowa 14/6>>, <<address:30-702>> Kraków, Poland",),
    links=(
        Link(
            "https://www.linkedin.com/in/dariusz-volnicek",
            text="LinkedIn profile",
            handle="dariusz-volnicek",
            label="Online",
        ),
    ),
    details=(
        Detail("birth_date", "Date of birth", "22.08.1985", also=("1985",)),
        Detail("gender", "Gender", "Male"),
        Detail("nationality", "Nationality", "Polish", item="Nationality Polish"),
    ),
)

_ISO = DateStyle(month="YYYY-MM", separator=" — ", present="present")

R04 = ResumeSpec(
    id="r04",
    split="dev",
    fmt="docx",
    domain="finance",
    person=_VOLNICEK,
    tagline="Curriculum Vitae",
    summary=(
        "Finance controller with 17 years in accounting for manufacturing and distribution companies, from "
        "{{Accounts Payable|accounts payable}} to group reporting."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{IFRS}}",
                "{{Financial Reporting|financial reporting}}",
                "{{Budgeting|budgeting}}",
                "{{Cash Flow Management|cash-flow management}}",
                "{{SAP}}",
                "{{Microsoft Excel|MS Excel}} (advanced)",
                "{{Power BI}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Finance Controller",
            employer="Baltica Cold Chain Sp. z o.o.",
            location="Kraków",
            start="2021-05",
            bullets=(
                "Lead the {{Month-End Close|month-end close}} of three legal entities and deliver "
                "{{Financial Reporting|financial reporting}} under {{IFRS}} within five working days.",
                "Own {{Budgeting|budgeting}} and quarterly {{Forecasting|forecasting}}; built the "
                "{{Variance Analysis|variance analysis}} pack the board now uses.",
                "Rolled out the finance modules of {{SAP}}; first point of contact for the external auditors.",
            ),
        ),
        RoleSpec(
            title="Senior Accountant",
            employer="Baltica Cold Chain Sp. z o.o.",
            location="Kraków",
            start="2017-09",
            end="2021-04",
            bullets=(
                "Prepared consolidated statements and {{Bank Reconciliation|bank reconciliations}}; shortened "
                "the close from nine days to six.",
                "Automated intercompany matching in {{Microsoft Excel|Excel}} with {{VLOOKUP}}, "
                "{{Pivot Tables|pivot tables}} and {{Power Query}}.",
            ),
        ),
        RoleSpec(
            title="Accountant",
            employer="Wawel Office Supplies S.A.",
            location="Kraków",
            start="2012-03",
            end="2017-08",
            bullets=(
                "Kept the {{General Ledger|general ledger}} and the fixed-asset register.",
                "Prepared {{VAT Returns|VAT returns}} and statutory filings under Polish accounting law.",
            ),
        ),
        RoleSpec(
            title="Accounts Payable Clerk",
            employer="Tatra Print House",
            location="Nowy Targ",
            start="2009-10",
            end="2012-02",
            bullets=(
                "Processed about 600 supplier invoices a month and reconciled supplier statements.",
            ),
        ),
    ),
    education=(
        EducationSpec("MSc Finance and Accounting", "Kraków School of Economics and Trade", "2004 – 2009"),
    ),
    extras=(
        Extra("certifications", ("ACCA member since 2015",), form="lines"),
        Extra("languages", ("Polish – native", "English – C1", "German – B1"), form="inline"),
        Extra("interests", ("Mountain hiking", "chess"), form="inline"),
    ),
    style=LayoutStyle(
        kind="table",
        page="A4",
        font="sans",
        contact="details_table",
        contact_labels=("Address", "Telephone", "E-mail"),
        order=("summary", "experience", "education", "skills", "certifications", "languages", "interests"),
        headings=(
            ("summary", "Profile"),
            ("experience", "Work experience"),
            ("education", "Education"),
            ("skills", "Key skills"),
            ("certifications", "Professional membership"),
            ("interests", "Hobbies"),
        ),
        heading_case="title",
        heading_mode="style",
        table_form="columns",
        bullet="•",
        skills="comma",
        dates=_ISO,
        header=_VOLNICEK.marked_name() + " – Curriculum Vitae\tpage #PAGE#",
        footer="tel. " + _VOLNICEK.marked_phone() + " · " + _VOLNICEK.marked_email(),
        meta_title="CV",
        meta_author=_VOLNICEK.marked_name(),
    ),
    features=(
        "tables: personal data, work experience (Period | Position | Employer | Main responsibilities), education",
        "ISO dates 2020-01 with an em dash",
        "date of birth, gender and nationality in the personal data table",
        "LinkedIn address only as a hyperlink target behind the words 'LinkedIn profile'",
        "name in the page header, phone and email in the page footer (separate DOCX parts)",
        "aliases: MS Excel, Excel",
    ),
)

# --------------------------------------------------------------------------
# r05 - laboratory / manufacturing, DOCX, one column, employer first
# --------------------------------------------------------------------------

_OOSTVELD = Person(
    name="Henrike Oostveld",
    given="Henrike",
    family="Oostveld",
    email="h.oostveld@example.org",
    phone="+31 6 5550 1427",
    location="Rotterdam, Netherlands",
)

_TO_DATE = DateStyle(month="Mon YYYY", ongoing="{start} to date")

R05 = ResumeSpec(
    id="r05",
    split="dev",
    fmt="docx",
    domain="laboratory",
    person=_OOSTVELD,
    tagline="Quality control analyst",
    skills=(
        SkillGroup(
            "",
            (
                "{{HPLC}}",
                "{{GC-MS}}",
                "{{FTIR}}",
                "{{Karl Fischer Titration|Karl Fischer titration}}",
                "{{GMP}}",
                "{{GLP}}",
                "{{LIMS}}",
                "{{Minitab}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior QC Analyst",
            employer="Maaskade Nutrition B.V.",
            location="Rotterdam",
            start="2020-03",
            bullets=(
                "Release testing of infant-formula batches by {{HPLC}} and {{GC-MS}} under {{GMP}}.",
                "Method validation and transfer for vitamin assays; author of twelve "
                "{{Standard Operating Procedures|SOPs}}.",
                "Investigate out-of-specification results with {{Root Cause Analysis|root cause analysis}} and "
                "follow {{CAPA}} actions to closure.",
                "Work with the {{!R}}&D team on stability studies for two new product lines.",
            ),
        ),
        RoleSpec(
            title="Laboratory Technician",
            employer="Veldhoven Polymers",
            location="Eindhoven",
            start="2016-09",
            end="2020-02",
            bullets=(
                "Tested polymer compounds for tensile strength and melt flow; identified contaminants by {{FTIR}}.",
                "Kept {{Calibration|calibration}} records for balances, pH meters and viscometers under "
                "{{ISO 17025|ISO/IEC 17025}}.",
                "Introduced {{5S}} in the sample-preparation area.",
            ),
        ),
        RoleSpec(
            title="Junior Laboratory Technician",
            employer="Brabant Water Testing",
            location="Tilburg",
            start="2014-08",
            end="2016-07",
            bullets=(
                "Sampled and analysed drinking water by {{Titration|titration}} and "
                "{{UV-Vis Spectroscopy|UV-Vis spectrophotometry}}.",
                "Recorded results in {{Microsoft Excel|Excel}} and prepared the weekly summary for the client.",
            ),
        ),
    ),
    education=(EducationSpec("BSc Chemistry", "Hogeschool Zuiderpoort", "2010 – 2014"),),
    extras=(
        Extra("courses", ("{{Six Sigma}} Yellow Belt, 2022", "Internal auditor course, 2019"), form="bullets"),
        Extra("languages", ("Dutch (native)", "English (fluent)", "German (basic)"), form="inline"),
    ),
    references_note="Available on request.",
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="block",
        order=("experience", "skills", "education", "courses", "languages", "references"),
        headings=(("experience", "Employment"), ("skills", "Laboratory Skills"), ("courses", "Courses")),
        heading_case="upper",
        heading_mode="bold",
        role="employer_first",
        bullet_mode="list",
        skills="comma",
        education="one_line",
        dates=_TO_DATE,
        footer=_OOSTVELD.marked_name("H. Oostveld") + " – curriculum vitae – page #PAGE#",
    ),
    features=(
        "employer on the first line of each job, title and dates on the second, separated by a tab",
        "ongoing job written 'Mar 2020 to date'",
        "section headings are bold text, not heading styles",
        "no summary; skills partly only in bullets",
        "'R&D' is not the R language",
        "footer part with the abbreviated name",
    ),
)

# --------------------------------------------------------------------------
# r06 - marketing, DOCX, two columns (layout table) with a skills sidebar
# --------------------------------------------------------------------------

_BRENNOCK = Person(
    name="Calista Brennock",
    given="Calista",
    family="Brennock",
    email="calista.brennock@example.com",
    phone="(416) 555-0118",
    location="Toronto, ON",
    links=(
        Link("https://calistabrennock.example.org/portfolio", text="Portfolio", handle="calistabrennock"),
        Link("instagram.com/calista.makes", handle="calista.makes"),
    ),
)

_SINCE = DateStyle(month="Mon YYYY", separator=" - ", ongoing="since {start}")

R06 = ResumeSpec(
    id="r06",
    split="dev",
    fmt="docx",
    domain="marketing",
    person=_BRENNOCK,
    tagline="Marketing Manager",
    summary=(
        "Marketer with nine years across outdoor retail, financial services and the arts. I like small teams, "
        "clear briefs and campaigns that can be measured."
    ),
    skills=(
        SkillGroup(
            "Digital",
            (
                "{{SEO}}",
                "{{Google Analytics}}",
                "{{Google Ads}}",
                "{{Email Marketing|Email marketing}}",
                "{{Mailchimp}}",
            ),
        ),
        SkillGroup(
            "Content",
            ("{{Copywriting}}", "{{WordPress}}", "{{Canva}}", "{{Adobe Photoshop|Photoshop}}"),
        ),
    ),
    roles=(
        RoleSpec(
            title="Marketing Manager",
            employer="Tamarack Outdoor Co.",
            location="Toronto",
            start="2021",
            bullets=(
                "Lead a team of four and a yearly budget of CA$1.1M across paid, owned and retail channels.",
                "Rebuilt the {{Email Marketing|email marketing}} programme in {{HubSpot}} with "
                "{{Marketing Automation|marketing automation}} for abandoned carts; email revenue up 46% in a year.",
                "Run {{A/B Testing|A/B testing}} on landing pages every sprint.",
            ),
        ),
        RoleSpec(
            title="Freelance Content Strategist",
            employer="Self-employed",
            start="2019-03",
            end="2023-06",
            bullets=(
                "{{Content Marketing|Content marketing}} plans and {{Copywriting|copywriting}} for six small "
                "brands in food and travel.",
                "Set up {{WordPress}} sites and {{SEO}} basics for clients without an in-house team.",
            ),
        ),
        RoleSpec(
            title="Digital Marketing Specialist",
            employer="Lakeshore Credit Union",
            location="Mississauga",
            start="2019-07",
            end="2021-02",
            bullets=(
                "Managed {{Google Ads}} and {{Meta Ads}} with a monthly spend of CA$40k; cost per new member "
                "down 22%.",
                "Reported on campaigns in {{Google Analytics}} and presented the monthly results to branch managers.",
            ),
        ),
        RoleSpec(
            title="Marketing Coordinator",
            employer="Lakeshore Credit Union",
            location="Mississauga",
            start="2017",
            end="2019",
            bullets=(
                "Scheduled {{Social Media Marketing|social media marketing}} in {{Hootsuite}} and wrote the "
                "member newsletter in {{Mailchimp}}.",
            ),
        ),
        RoleSpec(
            title="Marketing Intern",
            employer="Pemberton Arts Festival",
            location="Toronto",
            start="2016-05",
            end="2016-08",
            bullets=("Designed posters and social posts in {{Canva}}; staffed the press desk.",),
        ),
    ),
    education=(EducationSpec("BA Communication Studies", "Ridgemont University", "2012 – 2016"),),
    extras=(
        Extra("awards", ("Maple Leaf Marketing Awards – Bronze, retail campaign, 2023",), form="lines"),
        Extra("languages", ("English", "French (working)"), form="lines"),
        Extra("interests", ("Analogue photography, canoe camping, sourdough.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="LETTER",
        font="sans",
        contact="sidebar_full",
        sidebar=("skills", "languages", "awards"),
        sidebar_side="left",
        order=("summary", "experience", "education", "interests"),
        headings=(("summary", "About Me"), ("interests", "Outside Work")),
        heading_case="upper",
        heading_mode="bold",
        role="title_over_meta",
        bullet_mode="text",
        bullet="-",
        skills="lines",
        education="two_lines",
        dates=_SINCE,
        footer=(
            _BRENNOCK.marked_name()
            + " · "
            + _BRENNOCK.marked_phone()
            + " · "
            + _BRENNOCK.marked_email()
        ),
    ),
    features=(
        "two columns built as a borderless table; name, contacts and skills in the left cell",
        "ongoing job written 'since 2021' (year only); another job with years only",
        "five jobs, a freelance one overlapping two others",
        "portfolio address only as a hyperlink target behind the word 'Portfolio'",
        "bullets typed as hyphens, headings are bold text",
        "footer part with name, phone and email",
    ),
)

RESUMES = (R01, R02, R03, R04, R05, R06)
