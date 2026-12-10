"""The held-back test split, part 2: sales and human resources (r12 - r16).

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
    Link,
    Person,
    Referee,
    ResumeSpec,
    RoleSpec,
    SkillGroup,
)

# --------------------------------------------------------------------------
# r12 - sales, PDF, one column, every job with years only, dates in front
# --------------------------------------------------------------------------

_ACHTERBERG = Person(
    name="Gideon Achterberg",
    given="Gideon",
    family="Achterberg",
    email="gideon.achterberg@example.com",
    phone="(312) 555-0191",
    address=("<<address:4418 N. Wexcombe Ave, Apt 3B>>", "Chicago, IL <<address:60640>>"),
)

R12 = ResumeSpec(
    id="r12",
    split="test",
    fmt="pdf",
    domain="sales",
    person=_ACHTERBERG,
    summary=(
        "Sales manager with eighteen years in industrial distribution, from the shop counter to running a "
        "three-state region. Known for rebuilding neglected territories and for keeping good reps."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Key Account Management}}",
                "{{Pipeline Management}}",
                "{{Territory Management}}",
                "{{Contract Negotiation}}",
                "{{Cold Calling}}",
                "{{Sales Forecasting}}",
                "{{Salesforce}}",
                "{{Microsoft Dynamics 365}}",
                "{{Microsoft Excel}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Regional Sales Manager",
            employer="Great Lakes Fastener Supply",
            location="Chicago, IL",
            start="2019",
            bullets=(
                "Manage eight territory reps covering Illinois, Indiana and Wisconsin; region revenue grew from "
                "$14M to $21M.",
                "Introduced weekly {{Pipeline Management|pipeline management}} reviews in {{Salesforce}} and a "
                "common definition of deal stages.",
                "Personally handle {{Key Account Management|key account management}} for the twelve largest "
                "distributors, including the annual {{Contract Negotiation|contract negotiation}}.",
            ),
        ),
        RoleSpec(
            title="Territory Sales Representative",
            employer="Calumet Industrial Tools",
            location="Gary, IN",
            start="2014",
            end="2019",
            bullets=(
                "Sold cutting tools and abrasives to 150 machine shops; President's Club in 2016 and 2018.",
                "Grew the territory 60% in five years through {{Cold Calling|cold calling}}, plant visits and "
                "on-site demonstrations.",
                "Kept every account, quote and visit in {{Microsoft Dynamics 365|Dynamics 365}}.",
            ),
        ),
        RoleSpec(
            title="Inside Sales Representative",
            employer="Prairie State Office Products",
            location="Naperville, IL",
            start="2011",
            end="2014",
            bullets=(
                "Handled inbound orders and {{Upselling|upselling}} for 400 small-business accounts by phone "
                "and email.",
                "Prepared quotes in {{Microsoft Excel|Excel}} and the monthly numbers for the branch manager.",
            ),
        ),
        RoleSpec(
            title="Sales Associate",
            employer="Lakeview Hardware & Paint",
            location="Chicago, IL",
            start="2008",
            end="2011",
            bullets=("Advised customers on the shop floor, mixed paint, cut keys and closed the register.",),
        ),
    ),
    education=(EducationSpec("Associate of Applied Science, Business", "Harlan Park Community College", "2008"),),
    extras=(
        Extra(
            "courses",
            ("Negotiating with procurement, two-day workshop (2021)", "Coaching for sales managers (2019)"),
            form="bullets",
        ),
        Extra("awards", ("President's Club, Calumet Industrial Tools: 2016 and 2018",), form="lines"),
    ),
    references_note="References furnished upon request.",
    style=LayoutStyle(
        kind="single",
        page="LETTER",
        font="serif",
        contact="block",
        order=("summary", "skills", "experience", "education", "courses", "awards", "references"),
        headings=(
            ("summary", "Career Summary"),
            ("skills", "Areas of Expertise"),
            ("experience", "Professional Experience"),
            ("courses", "Training"),
            ("awards", "Honors"),
        ),
        heading_case="upper",
        role="dates_first",
        skills="grid",
        education="dates_first",
        dates=DateStyle(month="Mon YYYY", separator=" – "),
    ),
    features=(
        "every job shown with years only, the period in front: '2014 – 2019: Title, Employer, Place'",
        "skills in a three-column grid without rules",
        "street address and ZIP code under the name",
        "no dates with months anywhere in the document",
    ),
)

# --------------------------------------------------------------------------
# r13 - sales, DOCX, name and contacts only in the page header part
# --------------------------------------------------------------------------

_VELLACOTT = Person(
    name="Priyanka Vellacott",
    given="Priyanka",
    family="Vellacott",
    email="priyanka.vellacott@example.com",
    phone="+44 20 7946 0358",
    location="London",
    links=(Link("linkedin.com/in/pvellacott", handle="pvellacott"),),
)

R13 = ResumeSpec(
    id="r13",
    split="test",
    fmt="docx",
    domain="sales",
    person=_VELLACOTT,
    tagline="Enterprise Account Manager",
    summary=(
        "Account manager with nine years in software and media sales. I look after large customers for the long "
        "run: renewals, expansions and the awkward conversations in between."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Account Planning|Account planning}}",
                "{{Contract Negotiation|contract negotiation}}",
                "{{Solution Selling|solution selling}}",
                "{{MEDDIC}}",
                "{{Salesforce}}",
                "{{Gainsight}}",
                "{{LinkedIn Sales Navigator}}",
                "{{Microsoft PowerPoint|PowerPoint}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Enterprise Account Manager",
            employer="Larkfield Software",
            location="London",
            start="2021-10",
            bullets=(
                "Manage 22 enterprise customers with £5.4M in annual recurring revenue; net revenue retention of "
                "117% in the last fiscal year.",
                "Lead renewals and expansions end to end, from {{Account Planning|account planning}} to "
                "{{Contract Negotiation|contract negotiation}} with procurement.",
                "Keep the forecast in {{Salesforce}}; my quarterly call has been within 4% for six quarters.",
                "Run quarterly business reviews with customer executives.",
            ),
        ),
        RoleSpec(
            title="Account Manager",
            employer="Larkfield Software",
            location="London",
            start="2019-01",
            end="2021-09",
            bullets=(
                "Looked after 60 mid-market accounts; reduced churn from 14% to 8% with a structured welcome "
                "programme and health scores in {{Gainsight}}.",
                "Sourced 30% of my own expansion deals through {{LinkedIn Sales Navigator}} and customer referrals.",
            ),
        ),
        RoleSpec(
            title="Sales Development Representative",
            employer="Orchard Lane Media",
            location="Reading",
            start="2017-02",
            end="2018-11",
            bullets=(
                "Qualified inbound leads and booked demos for the advertising team; 130% of the meeting target "
                "over seven quarters.",
                "Built email sequences in {{HubSpot}} and tested subject lines every fortnight.",
            ),
        ),
    ),
    education=(EducationSpec("BA (Hons) English Literature", "Harrowgate University", "2013 – 2016"),),
    extras=(
        Extra("languages", ("English (native)", "Hindi (fluent)", "French (intermediate)"), form="inline"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="header_only",
        order=("summary", "experience", "skills", "education", "languages"),
        headings=(
            ("summary", "Overview"),
            ("experience", "Professional Background"),
            ("skills", "Key Skills"),
        ),
        heading_case="title",
        heading_mode="style",
        role="title_line",
        bullet="•",
        bullet_mode="text",
        skills="comma",
        education="split",
        dates=DateStyle(month="Mon YYYY", separator=" to ", present="present"),
        header=(
            _VELLACOTT.marked_name()
            + " | "
            + _VELLACOTT.marked_phone()
            + " | "
            + _VELLACOTT.marked_email()
            + " | "
            + _VELLACOTT.links[0].marked()
        ),
    ),
    features=(
        "name, phone, email and profile only in the page header part; the body starts with the job title",
        "dates with words: 'Jan 2019 to Sep 2021', 'Oct 2021 to present'",
        "title, employer and place on one line, period after a tab",
        "bullets typed as characters; two jobs at one employer; a two-month gap",
    ),
)

# --------------------------------------------------------------------------
# r14 - human resources, PDF, sidebar on the right, referees
# --------------------------------------------------------------------------

_ODWYER = Person(
    name="Fenella O'Dwyer",
    given="Fenella",
    family="O'Dwyer",
    suffix=", Chartered MCIPD",
    email="fenella.odwyer@example.org",
    phone="0113 496 0172",
    location="Leeds, West Yorkshire",
)

R14 = ResumeSpec(
    id="r14",
    split="test",
    fmt="pdf",
    domain="hr",
    person=_ODWYER,
    summary=(
        "HR generalist with sixteen years in regulated, unionised employers. I am at my best in the difficult "
        "cases: restructures, long-running grievances and managers who would rather not have the conversation."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Employee Relations|Employee relations}}",
                "{{Workforce Planning|Workforce planning}}",
                "{{Performance Management|Performance management}}",
                "{{Job Evaluation|Job evaluation}}",
                "{{Employment Law|Employment law}}",
                "{{TUPE}}",
                "{{Workday}}",
                "{{Microsoft Excel|MS Excel}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="HR Business Partner",
            employer="Aireborough Building Society",
            location="Leeds",
            start="2019-09",
            bullets=(
                "Partner to the operations and technology directors (620 employees): "
                "{{Workforce Planning|workforce planning}}, {{Employee Relations|employee relations}} casework "
                "and organisational change.",
                "Led the HR side of a two-site consolidation, including collective consultation with the "
                "recognised union and 41 redeployments.",
                "Introduced quarterly {{Performance Management|performance management}} check-ins in place of "
                "the annual appraisal.",
                "Report on turnover, absence and pay gaps from {{Workday}}.",
            ),
        ),
        RoleSpec(
            title="HR Advisor",
            employer="Pennine Rail Services",
            location="Wakefield",
            start="2015-06",
            end="2019-08",
            bullets=(
                "Advised 40 line managers on disciplinary, grievance and absence cases, about 90 a year.",
                "Ran {{Recruitment|recruitment}} campaigns for drivers and station staff.",
                "Carried out {{Job Evaluation|job evaluation}} of 120 roles ahead of a new pay structure.",
                "Kept the policies in line with {{Employment Law|employment law}} and briefed managers on each "
                "change.",
            ),
        ),
        RoleSpec(
            title="HR Administrator",
            employer="Pennine Rail Services",
            location="Wakefield",
            start="2012-03",
            end="2015-05",
            bullets=(
                "Maintained employee records in {{SAP SuccessFactors|SuccessFactors}} and prepared contracts, "
                "changes and leaver paperwork.",
                "Ran the monthly {{Payroll|payroll}} cut-off with the finance team.",
            ),
        ),
        RoleSpec(
            title="Personnel Assistant",
            employer="Harcastle & Dunn Solicitors",
            location="Bradford",
            start="2010",
            end="2012",
            bullets=("Filing, post, the switchboard, and typing up interview notes for the practice manager.",),
        ),
    ),
    education=(EducationSpec("BA (Hons) Sociology", "University of Wharfedale", "2007 – 2010"),),
    extras=(
        Extra(
            "certifications",
            (
                "CIPD Level 7 Advanced Diploma (2018)",
                "Certificate in {{Mediation|Workplace Mediation}} (2021)",
            ),
            form="lines",
        ),
        Extra("interests", ("Brass band (tenor horn)", "Allotment", "Parkrun volunteer"), form="lines"),
    ),
    referees=(
        Referee(
            name="Margaret Ellingham-Shaw",
            given="Margaret",
            family="Ellingham-Shaw",
            position="People Director, Aireborough Building Society",
            email="m.ellingham@example.com",
            phone="0113 496 0125",
        ),
        Referee(
            name="Desmond Akintola",
            given="Desmond",
            family="Akintola",
            position="former Head of HR, Pennine Rail Services",
            phone="07700 900268",
        ),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="A4",
        font="sans",
        contact="sidebar",
        sidebar=("contact", "skills", "certifications", "interests"),
        sidebar_side="right",
        order=("summary", "experience", "education", "references"),
        headings=(
            ("summary", "About"),
            ("experience", "Employment History"),
            ("skills", "Expertise"),
            ("certifications", "Qualifications"),
        ),
        heading_case="upper",
        role="title_over_meta",
        skills="lines",
        education="one_line",
        dates=DateStyle(month="Mon/Sept YYYY", separator=" – ", present="present"),
        header=_ODWYER.marked_name() + "\t" + _ODWYER.marked_phone(),
        running_first=True,
    ),
    features=(
        "two columns; the sidebar (contact, skills, qualifications, interests) is on the right and comes last",
        "month names as people abbreviate them: 'Sept 2019 – present', 'June 2015 – Aug 2019'",
        "two referees with names, an email address and phone numbers",
        "page header with the name and the phone number, read before the body",
        "family name with an apostrophe and a professional suffix",
        "two jobs at one employer; oldest job shown with years only",
    ),
)

# --------------------------------------------------------------------------
# r15 - human resources, DOCX, tables, saturated with personal data
# --------------------------------------------------------------------------

_DLAMINI = Person(
    name="Nomvula Dlamini-Hartley",
    given="Nomvula",
    family="Dlamini-Hartley",
    email="nomvula.dh@example.com",
    phone="+27 21 555 0143",
    address=("<<address:Unit 7, Protea Court, 18 Kloofnek Rise>>, Cape Town, <<address:8001>>",),
    details=(
        Detail("birth_date", "Date of birth", "3 February 1988", also=("1988",)),
        Detail("age", "Age", "38", item="Age 38"),
        Detail("gender", "Gender", "Female"),
        Detail("pronouns", "Pronouns", "she/her"),
        Detail("nationality", "Nationality", "South African", item="Nationality South African"),
        Detail("ethnicity", "Ethnicity", "Black African"),
        Detail("marital_status", "Marital status", "Married"),
        Detail("children", "Dependants", "Two children"),
        Detail("religion", "Religion", "Christian"),
        Detail("health", "Health", "Excellent", item="Health Excellent"),
    ),
)

R15 = ResumeSpec(
    id="r15",
    split="test",
    fmt="docx",
    domain="hr",
    person=_DLAMINI,
    summary=(
        "Recruiter with fourteen years in agency and in-house hiring, now leading the hiring team of a national "
        "retailer."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Recruitment}}",
                "{{Competency-Based Interviewing|competency-based interviewing}}",
                "{{Boolean Search|Boolean search}}",
                "{{LinkedIn Recruiter}}",
                "{{Greenhouse}}",
                "{{Applicant Tracking Systems|applicant tracking systems}}",
                "{{Onboarding|onboarding}}",
                "{{Psychometric Testing|psychometric testing}}",
                "{{Microsoft Excel|MS Excel}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Talent Acquisition Lead",
            employer="Table Bay Retail Group",
            location="Cape Town",
            start="2021-08",
            bullets=(
                "Lead five recruiters filling about 400 store and head-office vacancies a year.",
                "Replaced spreadsheets with {{Greenhouse}} and cut the time to hire from 46 to 29 days.",
                "Introduced {{Competency-Based Interviewing|competency-based interviewing}} and trained 60 "
                "hiring managers in it.",
                "Report every quarter on hiring diversity targets to the executive committee.",
            ),
        ),
        RoleSpec(
            title="Senior Recruitment Consultant",
            employer="Kirstenbosch Talent Partners",
            location="Cape Town",
            start="2016-02",
            end="2021-07",
            bullets=(
                "Ran a desk placing accountants and financial managers; billed R3.1M in my best year.",
                "Found candidates through {{LinkedIn Recruiter}}, referrals and {{Boolean Search|Boolean search}}.",
                "Handled the whole {{Recruitment|recruitment}} cycle from client brief to offer and "
                "{{Onboarding|onboarding}}.",
            ),
        ),
        RoleSpec(
            title="Recruitment Administrator",
            employer="Overberg Staffing Solutions",
            location="Somerset West",
            start="2012-01",
            end="2016-01",
            bullets=(
                "Advertised vacancies, screened CVs and arranged interviews for twelve consultants.",
                "Ran reference and background checks and kept the candidate database current.",
            ),
        ),
    ),
    education=(
        EducationSpec("BSocSc Industrial Psychology", "University of the Southern Cape", "2008 – 2011"),
    ),
    extras=(
        Extra(
            "languages",
            ("English (fluent)", "isiXhosa (home language)", "Afrikaans (conversational)"),
            form="inline",
        ),
    ),
    referees=(
        Referee(
            name="Thandeka Mokoena-Pryce",
            given="Thandeka",
            family="Mokoena-Pryce",
            position="HR Director, Table Bay Retail Group",
            email="t.mokoena@example.org",
            phone="+27 21 555 0177",
        ),
        Referee(
            name="Riaan van der Heever",
            given="Riaan",
            family="van der Heever",
            position="Managing Partner, Kirstenbosch Talent Partners",
            phone="+27 21 555 0109",
        ),
    ),
    style=LayoutStyle(
        kind="table",
        page="A4",
        font="sans",
        contact="centered",
        order=("details", "summary", "experience", "education", "skills", "languages", "references"),
        headings=(
            ("details", "Personal Details"),
            ("summary", "Career Profile"),
            ("experience", "Work Experience"),
            ("skills", "Key Competencies"),
            ("references", "Contactable References"),
        ),
        heading_case="upper",
        heading_mode="bold",
        table_form="columns",
        bullet="-",
        skills="comma",
        dates=DateStyle(month="Month YYYY", separator=" - ", present="Present"),
        header="Curriculum Vitae of " + _DLAMINI.marked_name(),
        footer=_DLAMINI.marked_phone() + " | " + _DLAMINI.marked_email() + "\tPage #PAGE# of #PAGES#",
        meta_title="CV",
        meta_author=_DLAMINI.marked_name(),
    ),
    features=(
        "saturated with personal data: a table with date of birth, age, gender, pronouns, nationality, ethnicity, "
        "marital status, dependants, religion and health",
        "street address; two referees with names, an email address and phone numbers",
        "name in the page header, phone and email in the page footer, name in the document properties",
        "work experience as a table: Period | Position | Employer | Main responsibilities",
        "family names with a hyphen and with particles (van der Heever)",
    ),
)

# --------------------------------------------------------------------------
# r16 - human resources, DOCX, two long jobs told in the first person, dated volunteering
# --------------------------------------------------------------------------

_QUENNELL = Person(
    name="Barnaby Quennell",
    given="Barnaby",
    family="Quennell",
    email="barnaby.quennell@example.com",
    phone="0491 570 156",
    location="Melbourne, VIC",
    links=(Link("linkedin.com/in/barnabyquennell", handle="barnabyquennell"),),
)

R16 = ResumeSpec(
    id="r16",
    split="test",
    fmt="docx",
    domain="hr",
    person=_QUENNELL,
    tagline="Learning and Development Manager",
    summary=(
        "I help organisations teach their own people. Thirteen years in workplace learning, first as the only "
        "trainer of an aged-care provider and now leading learning for a water utility."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Instructional Design|Instructional design}}",
                "{{Training Needs Analysis|training needs analysis}}",
                "{{E-Learning|e-learning}}",
                "{{Articulate Storyline}}",
                "{{Learning Management Systems|learning management systems}}",
                "{{Workshop Facilitation|workshop facilitation}}",
                "{{Camtasia}}",
                "{{Microsoft PowerPoint|PowerPoint}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Learning and Development Manager",
            employer="Yarra Bend Water",
            location="Melbourne",
            start="2021-03",
            prose=(
                "I run learning for 1,400 employees with a team of four. In my first year I replaced a catalogue "
                "of 300 rarely used courses with 40 that people finish, and moved the organisation to "
                "{{Cornerstone OnDemand|Cornerstone}}, its first real "
                "{{Learning Management Systems|learning management system}}. I built the supervisor programme "
                "that is now a condition of promotion. I commission and write {{E-Learning|e-learning}} in "
                "{{Articulate Storyline}}, start every project with a "
                "{{Training Needs Analysis|training needs analysis}} and measure what changes afterwards rather "
                "than how many people attended."
            ),
        ),
        RoleSpec(
            title="Training Officer",
            employer="Southbank Aged Care Services",
            location="Melbourne",
            start="2013-07",
            end="2021-02",
            prose=(
                "I started as the only trainer for nine residential homes. I designed and delivered induction, "
                "{{Manual Handling|manual handling}} and dementia-care courses, kept the compliance records that "
                "the accreditation auditors inspect, and introduced {{Instructional Design|instructional design}} "
                "standards based on the {{ADDIE}} model for every new course. In my last four years I also ran "
                "the traineeship programme with the local training college."
            ),
        ),
    ),
    education=(
        EducationSpec("Graduate Diploma in Adult Education", "Port Phillip University", "2012"),
        EducationSpec("Bachelor of Arts (History)", "Port Phillip University", "2006 – 2009"),
    ),
    extras=(
        Extra("courses", ("Certificate IV in Training and Assessment (2013)",), form="lines"),
        Extra(
            "volunteering",
            (
                "Treasurer, Merri Creek Community Garden (2018 – present)",
                "Volunteer literacy tutor, Northside Reading Project (February 2015 – December 2017)",
            ),
            form="lines",
        ),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="serif",
        contact="centered",
        order=("summary", "experience", "skills", "education", "courses", "volunteering"),
        headings=(
            ("experience", "Relevant Experience"),
            ("skills", "Capabilities"),
            ("courses", "Further Training"),
            ("volunteering", "Community Involvement"),
        ),
        heading_case="title",
        heading_mode="bold",
        role="inline",
        skills="comma",
        education="one_line",
        dates=DateStyle(month="Month YYYY", separator=" – ", ongoing="Since {start}"),
    ),
    features=(
        "job heading as a phrase: 'Title at Employer, Place (Since March 2021)'",
        "two long jobs told in the first person, without bullets",
        "volunteering with titles and dates that is not employment",
        "section headings are bold text; skills named mostly inside the prose",
    ),
)

RESUMES = (R12, R13, R14, R15, R16)
