"""The held-back test split, part 4: laboratory, manufacturing, marketing and customer support (r21 - r26).

Not to be read by anybody who writes a parser; see ``corpus_holdout_a``.
Everything here is invented.
"""
from __future__ import annotations

from .specification import (
    DateStyle,
    EducationSpec,
    Extra,
    LayoutStyle,
    Link,
    Person,
    ResumeSpec,
    RoleSpec,
    SkillGroup,
)

# --------------------------------------------------------------------------
# r21 - laboratory, PDF, one column, prose with bullets, publications
# --------------------------------------------------------------------------

_SOLHEIM = Person(
    name="Ingrid Solheim-Bakke",
    given="Ingrid",
    family="Solheim-Bakke",
    suffix=", PhD",
    email="ingrid.solheim@example.org",
    phone="+46 70 555 01 62",
    location="Uppsala, Sweden",
    links=(Link("orcid.org/0000-0002-1825-0097", handle="0000-0002-1825-0097"),),
)

R21 = ResumeSpec(
    id="r21",
    split="test",
    fmt="pdf",
    domain="laboratory",
    person=_SOLHEIM,
    tagline="Senior Scientist, Bioassay Development",
    skills=(
        SkillGroup(
            "Techniques",
            (
                "{{Cell Culture|cell culture}}",
                "{{Flow Cytometry|flow cytometry}}",
                "{{ELISA}}",
                "{{qPCR}}",
                "{{Western Blot|western blotting}}",
                "{{CRISPR|CRISPR-Cas9}}",
                "{{Confocal Microscopy|confocal microscopy}}",
            ),
        ),
        SkillGroup("Software", ("{{R}}", "{{JMP}}", "{{ImageJ}}", "{{GraphPad Prism}}")),
    ),
    roles=(
        RoleSpec(
            title="Senior Scientist",
            employer="Fyrisdal Biologics AB",
            location="Uppsala",
            start="2022-01",
            prose="Lead a group of four developing cell-based potency assays for antibody therapeutics.",
            bullets=(
                "Developed and validated three assays for use under {{GMP}}: {{ELISA}}, "
                "{{Flow Cytometry|flow cytometry}} and a reporter-gene assay.",
                "Introduced {{Design of Experiments|design of experiments}} for assay optimisation, analysed "
                "in {{JMP}}.",
                "Author of the validation reports submitted with two clinical trial applications.",
            ),
        ),
        RoleSpec(
            title="Scientist",
            employer="Fyrisdal Biologics AB",
            location="Uppsala",
            start="2019-09",
            end="2021-12",
            prose="Bench scientist in the cell-line group.",
            bullets=(
                "Maintained primary and engineered cell lines ({{Cell Culture|cell culture}}, "
                "{{Transfection|transfection}}) and built knock-out lines with {{CRISPR}}.",
                "Quantified expression by {{qPCR}} and {{Western Blot|western blot}}.",
            ),
        ),
        RoleSpec(
            title="Postdoctoral Researcher",
            employer="Ekoln University, Department of Cell Biology",
            location="Uppsala",
            start="2016-03",
            end="2019-08",
            prose=(
                "Studied receptor trafficking with {{Confocal Microscopy|confocal microscopy}}, with image "
                "analysis in {{ImageJ}} and statistics in {{R}}. Supervised two master's students."
            ),
        ),
        RoleSpec(
            title="Doctoral Researcher",
            employer="Nidelva University, Institute of Molecular Medicine",
            location="Trondheim",
            start="2011-08",
            end="2016-01",
            prose=(
                "Thesis on the turnover of membrane proteins, using {{Molecular Cloning|molecular cloning}}, "
                "{{PCR}} and {{Protein Purification|protein purification}}."
            ),
        ),
    ),
    education=(
        EducationSpec("PhD Molecular Medicine", "Nidelva University", "2016"),
        EducationSpec("MSc Biotechnology", "Nidelva University", "2011"),
    ),
    extras=(
        Extra(
            "publications",
            (
                "<<name:Solheim-Bakke I>>, <<name:Wikström P>>, <<name:Okonjo-Harris T>> (2023). A reporter-gene "
                "potency assay for bispecific antibodies. Journal of Bioassay Development 12:88–97.",
                "<<name:Halvorsen K>>, <<name:Solheim-Bakke I>>, <<name:Lindqvist-Aro M>> (2018). Receptor "
                "recycling is rate-limited by sorting at the early endosome. Nordic Journal of Cell Science "
                "31:402–415.",
                "<<name:Solheim-Bakke I>>, <<name:Halvorsen K>> (2015). Turnover of a multi-pass membrane protein "
                "measured by pulse-chase imaging. Membrane Biology Letters 7:19–27.",
            ),
            form="bullets",
        ),
        Extra("awards", ("Young Investigator Travel Grant, Nordic Society for Cell Biology (2017)",), form="lines"),
        Extra("languages", ("Norwegian (native)", "Swedish (fluent)", "English (fluent)"), form="inline"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="block",
        order=("experience", "skills", "education", "publications", "awards", "languages"),
        headings=(
            ("experience", "Research Experience"),
            ("skills", "Methods"),
            ("awards", "Grants and Awards"),
        ),
        heading_case="title",
        role="title_dates_then_employer",
        skills="semicolons",
        education="one_line",
        dates=DateStyle(month="Mon. YYYY", separator=" – "),
    ),
    features=(
        "month names with a full stop: 'Sep. 2019 – Dec. 2021', 'Jan. 2022 – Present'",
        "each job is a sentence of prose followed by bullets, or prose alone",
        "three publications with the names of co-authors, written 'Surname I'",
        "a researcher identifier (ORCID) among the contacts",
        "doctoral and postdoctoral posts are jobs; no summary",
        "skills separated by semicolons; aliases western blotting, CRISPR-Cas9",
    ),
)

# --------------------------------------------------------------------------
# r22 - manufacturing, DOCX, one column, oldest job first, months in capitals
# --------------------------------------------------------------------------

_BRANDT = Person(
    name="Thaddeus Brandt",
    given="Thaddeus",
    family="Brandt",
    email="tbrandt76@example.com",
    phone="(419) 555-0183",
    address=("<<address:1127 Maple Hollow Rd>>", "Findlay, OH <<address:45840>>"),
)

R22 = ResumeSpec(
    id="r22",
    split="test",
    fmt="docx",
    domain="manufacturing",
    person=_BRANDT,
    summary="To bring twenty years on the plant floor and in automotive quality to a plant manager position.",
    skills=(
        SkillGroup(
            "",
            (
                "{{IATF 16949}}",
                "{{ISO 9001}}",
                "{{Statistical Process Control|SPC}}",
                "{{FMEA}}",
                "{{PPAP}}",
                "{{APQP}}",
                "{{GD&T}}",
                "{{Lean Manufacturing|Lean manufacturing}}",
                "{{Six Sigma}} Green Belt (2016)",
                "{{Minitab}}",
                "{{Microsoft Excel|Excel}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Plant Quality Manager",
            employer="Blanchard Valley Stamping",
            location="Findlay, OH",
            start="2018-05",
            bullets=(
                "Responsible for quality at a 280-person metal stamping plant supplying three automakers; "
                "customer complaints down 62% in five years.",
                "Management representative for {{IATF 16949}} and {{ISO 9001}}; led two recertification audits "
                "without a major finding.",
                "Introduced {{Statistical Process Control|SPC}} on fourteen presses, with the charts kept in "
                "{{Minitab}}.",
                "Chair the weekly {{8D Problem Solving|8D}} reviews of open customer issues.",
            ),
        ),
        RoleSpec(
            title="Quality Engineer",
            employer="Blanchard Valley Stamping",
            location="Findlay, OH",
            start="2012-09",
            end="2018-04",
            bullets=(
                "Wrote {{PPAP}} submissions and {{FMEA|PFMEAs}} for eleven new part numbers.",
                "Trained press operators in {{GD&T}} and in reading control plans.",
                "Led {{Root Cause Analysis|root cause analysis}} of customer returns.",
            ),
        ),
        RoleSpec(
            title="Process Technician",
            employer="Tri-County Plastics",
            location="Lima, OH",
            start="2007",
            end="2012",
            bullets=(
                "Set up and adjusted 22 {{Injection Molding|injection molding}} presses; scrap on the "
                "highest-volume part fell from 6% to 2%.",
                "Took part in {{Kaizen|kaizen}} events and {{5S}} audits.",
            ),
        ),
        RoleSpec(
            title="Machine Operator",
            employer="Tri-County Plastics",
            location="Lima, OH",
            start="2003",
            end="2007",
            bullets=("Ran presses on second shift; lead operator for the last two years.",),
        ),
    ),
    education=(
        EducationSpec("BS Industrial Technology (evening program)", "Maumee Valley State University", "2015"),
        EducationSpec(
            "Associate of Applied Science, Manufacturing Technology",
            "Hancock County Technical College",
            "2003",
        ),
    ),
    extras=(
        Extra("interests", ("Coaching Little League, woodworking, restoring an old pickup.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="single",
        page="LETTER",
        font="sans",
        contact="block",
        order=("summary", "experience", "skills", "education", "interests"),
        headings=(
            ("summary", "Objective"),
            ("experience", "Employment Record"),
            ("skills", "Skills and Certifications"),
            ("interests", "Personal"),
        ),
        heading_case="upper",
        heading_mode="style",
        role="title_over_meta",
        role_order="oldest_first",
        bullet_mode="list",
        skills="bullets",
        education="one_line",
        dates=DateStyle(month="MON YYYY", separator=" – ", present="PRESENT"),
        footer=_BRANDT.marked_name() + " - Page #PAGE#",
    ),
    features=(
        "jobs in chronological order, the oldest first",
        "month names in capitals: 'SEP 2012 – APR 2018', 'MAY 2018 – PRESENT'",
        "the two oldest jobs shown with years only",
        "skills as a bulleted list that also names a certificate; aliases SPC, PFMEAs, 8D",
        "street address and ZIP code; footer part with the name; digits in the email address",
    ),
)

# --------------------------------------------------------------------------
# r23 - marketing, PDF, two columns, everything personal in the left sidebar
# --------------------------------------------------------------------------

_FAIRWEATHER = Person(
    name="Odalys Fairweather",
    given="Odalys",
    family="Fairweather",
    email="odalys.fairweather@example.com",
    phone="+1 (646) 555-0119",
    location="Brooklyn, NY",
    links=(
        Link("linkedin.com/in/odalys-fairweather", handle="odalys-fairweather"),
        Link("behance.net/odalysfw", handle="odalysfw"),
    ),
)

R23 = ResumeSpec(
    id="r23",
    split="test",
    fmt="pdf",
    domain="marketing",
    person=_FAIRWEATHER,
    tagline="Social Media Manager",
    summary=(
        "Social media manager with a photographer's eye and nine years of making small brands look bigger than "
        "they are."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Social Media Marketing|Social media marketing}}",
                "{{Content Strategy|Content strategy}}",
                "{{Influencer Marketing|Influencer marketing}}",
                "{{Paid Social|Paid social}}",
                "{{Sprout Social}}",
                "{{Adobe Premiere Pro}}",
                "{{Canva}}",
                "{{Google Analytics}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Social Media Manager",
            employer="Halden & Rye Skincare",
            start="2022-07",
            bullets=(
                "Own organic and paid channels on three platforms; the audience grew from 180k to 610k.",
                "Plan and report in {{Sprout Social}}; weekly numbers to the founders from "
                "{{Google Analytics|GA4}}.",
                "Run a creator programme of forty partners ({{Influencer Marketing|influencer marketing}}) that "
                "brings in a fifth of online revenue.",
                "Manage a yearly {{Paid Social|paid social}} budget of $900k in {{Meta Ads|Meta Ads Manager}}.",
            ),
        ),
        RoleSpec(
            title="Content Producer",
            employer="Fifth Borough Media",
            start="2019-05",
            end="2022-06",
            bullets=(
                "Shot and edited short-form video in {{Adobe Premiere Pro|Premiere Pro}} for six lifestyle brands.",
                "Wrote the {{Content Strategy|content strategy}} and the monthly calendars for each of them.",
                "Designed templates in {{Canva}} and {{Adobe Photoshop|Photoshop}} that let account managers "
                "publish without a designer.",
            ),
        ),
        RoleSpec(
            title="Marketing Assistant",
            employer="Gowanus Print Collective",
            start="2017-06",
            end="2019-04",
            bullets=(
                "Wrote the newsletter in {{Mailchimp}}, updated the {{Squarespace}} site and ran the stall at "
                "art fairs.",
            ),
        ),
    ),
    education=(EducationSpec("BFA Photography", "Hudson School of Visual Arts", "2013 – 2017"),),
    extras=(
        Extra(
            "courses",
            ("{{Google Analytics}} Certification (2023)", "Media buying certificate (2022)"),
            form="lines",
        ),
        Extra("languages", ("English", "Spanish (native)", "Korean (basic)"), form="lines"),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="LETTER",
        font="sans",
        contact="sidebar_full",
        sidebar=("skills", "courses", "languages"),
        sidebar_side="left",
        order=("summary", "experience", "education"),
        headings=(("summary", "About"), ("skills", "Expertise"), ("courses", "Certifications")),
        heading_case="upper",
        role="inline",
        skills="lines",
        education="two_lines",
        dates=DateStyle(month="Mon YYYY", separator=" to ", ongoing="{start} to date"),
    ),
    features=(
        "two columns; name, contacts, skills, certificates and languages in the left sidebar, read first",
        "job heading as a phrase: 'Title at Employer (May 2019 to Jun 2022)'",
        "ongoing job written 'Jul 2022 to date'",
        "two profile links; aliases GA4, Premiere Pro, Photoshop, Meta Ads Manager",
    ),
)

# --------------------------------------------------------------------------
# r24 - marketing, DOCX, one column, six jobs
# --------------------------------------------------------------------------

_HAVERCROFT = Person(
    name="Lucinda Havercroft",
    given="Lucinda",
    family="Havercroft",
    email="lucinda.havercroft@example.org",
    phone="+44 (0)7700 900531",
    location="Edinburgh",
    links=(Link("linkedin.com/in/lucindahavercroft", handle="lucindahavercroft"),),
)

R24 = ResumeSpec(
    id="r24",
    split="test",
    fmt="docx",
    domain="marketing",
    person=_HAVERCROFT,
    summary=(
        "Marketing leader with fourteen years in financial services, drinks and renewable energy. I have built "
        "two in-house teams and I am comfortable in front of a board."
    ),
    skills=(
        SkillGroup(
            "Strategy",
            (
                "{{Marketing Strategy|Marketing strategy}}",
                "{{Brand Management|brand management}}",
                "{{Market Research|market research}}",
            ),
        ),
        SkillGroup(
            "Digital",
            (
                "{{SEO}}",
                "{{PPC}}",
                "{{Google Analytics}}",
                "{{Google Ads}}",
                "{{Email Marketing|email marketing}}",
                "{{HubSpot}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Head of Marketing",
            employer="Forthside Renewables",
            location="Edinburgh",
            start="2023-04",
            bullets=(
                "Lead a team of seven and a budget of £2.3M.",
                "Set the three-year {{Marketing Strategy|marketing strategy}} and repositioned the brand ahead "
                "of the retail launch.",
                "Brought {{SEO}} and {{PPC}} in house, saving £300k a year in agency fees.",
                "Report to the board on demand and brand tracking every quarter.",
            ),
        ),
        RoleSpec(
            title="Senior Marketing Manager",
            employer="Forthside Renewables",
            location="Edinburgh",
            start="2020-09",
            end="2023-03",
            bullets=(
                "Launched the residential solar proposition: {{Market Research|market research}}, pricing, "
                "messaging and the launch campaign.",
                "Introduced {{HubSpot}} for {{Marketing Automation|marketing automation}} and lead scoring.",
            ),
        ),
        RoleSpec(
            title="Marketing Manager",
            employer="Lothian Mutual",
            location="Edinburgh",
            start="2017-02",
            end="2020-08",
            bullets=(
                "Planned and ran integrated campaigns for savings products across television, press and digital.",
                "Managed the creative and media agencies and a £1.5M budget.",
                "Rebuilt the {{Email Marketing|email marketing}} programme; open rates rose from 18% to 31%.",
            ),
        ),
        RoleSpec(
            title="Digital Marketing Executive",
            employer="Lothian Mutual",
            location="Edinburgh",
            start="2014-11",
            end="2017-01",
            bullets=(
                "Ran {{Google Ads}} and {{SEO}} for the mortgage pages.",
                "Set up the {{Google Analytics}} goals and the first {{Google Tag Manager}} container.",
            ),
        ),
        RoleSpec(
            title="Marketing Assistant",
            employer="Pentland Brewing Co.",
            location="Edinburgh",
            start="2013-01",
            end="2014-10",
            bullets=(
                "Events, trade shows and the brewery's {{Social Media Marketing|social media marketing}}.",
            ),
        ),
        RoleSpec(
            title="Events Assistant",
            employer="Canongate Festival Venues",
            location="Edinburgh",
            start="2011",
            end="2012",
            bullets=("Front of house and flyering through two festival seasons.",),
        ),
    ),
    education=(
        EducationSpec("CIM Diploma in Professional Marketing", "Chartered Institute of Marketing", "2016"),
        EducationSpec("MA (Hons) English Language", "University of Lammermuir", "2008 – 2012"),
    ),
    extras=(
        Extra("awards", ("Scottish Marketing Star Awards – energy campaign of the year (2022)",), form="lines"),
        Extra("interests", ("Hill walking, amateur dramatics, a badly behaved spaniel.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="serif",
        contact="centered",
        order=("summary", "experience", "skills", "education", "awards", "interests"),
        headings=(("summary", "Profile"), ("experience", "Work Experience")),
        heading_case="title",
        heading_mode="style",
        role="title_line",
        bullet_mode="list",
        skills="comma",
        education="split",
        dates=DateStyle(month="Month YYYY", separator=" – "),
        footer=_HAVERCROFT.marked_name() + " | " + _HAVERCROFT.marked_email(),
    ),
    features=(
        "six jobs, two pairs of them at one employer; the oldest shown with years only",
        "long month names with an en dash: 'September 2020 – March 2023', 'April 2023 – Present'",
        "title, employer and place on one line, period after a tab",
        "mobile number written '+44 (0)7700 ...'; footer part with name and email",
    ),
)

# --------------------------------------------------------------------------
# r25 - customer support, PDF, one long job
# --------------------------------------------------------------------------

_PILLAI = Person(
    name="J. Ravindra Pillai",
    given="Ravindra",
    family="Pillai",
    email="ravi.pillai@example.com",
    phone="+65 6555 0142",
    location="Singapore",
)

R25 = ResumeSpec(
    id="r25",
    split="test",
    fmt="pdf",
    domain="support",
    person=_PILLAI,
    summary=(
        "Support team lead with eleven years at one company, where I started on the phones. Calm with angry "
        "customers and stubborn about fixing the cause of a complaint, not just the complaint."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Zendesk}}",
                "{{Freshdesk}}",
                "{{Jira}}",
                "{{Workforce Management|Workforce management}}",
                "{{Microsoft Excel|MS Excel}}",
                "{{Power BI}}",
                "{{SQL}} (basic)",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Customer Support Team Lead",
            employer="Merlion Parcel Services Pte Ltd",
            location="Singapore",
            start="2015-03",
            bullets=(
                "Lead fourteen agents answering 1,100 contacts a day by phone, email and chat.",
                "Administer {{Zendesk}}: macros, triggers, routing and the help-centre articles.",
                "Raised customer satisfaction from 81% to 93% and first-contact resolution from 62% to 78%.",
                "Plan the rosters with the {{Workforce Management|workforce management}} team and build the "
                "weekly service report in {{Microsoft Excel|Excel}} and {{Power BI}}.",
                "Write {{SQL}} queries against the ticket database when a question does not fit a report.",
                "Log product defects in {{Jira}} and follow them up with the engineers.",
                "Joined as a support agent, became a senior agent after two years and team lead after four.",
                "Trained forty new hires and wrote the induction handbook.",
            ),
        ),
    ),
    education=(EducationSpec("Diploma in Business Administration", "Kallang Polytechnic", "2012 – 2015"),),
    extras=(
        Extra(
            "courses",
            ("{{ITIL}} 4 Foundation (2022)", "Leading a service desk, three-day course (2019)"),
            form="bullets",
        ),
        Extra("languages", ("English", "Tamil", "Malay (conversational)"), form="inline"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="one_line",
        contact_separator="  |  ",
        order=("summary", "experience", "skills", "education", "courses", "languages"),
        headings=(("experience", "Employment"), ("skills", "Tools"), ("courses", "Courses and Certificates")),
        heading_case="title",
        role="title_dates_then_employer",
        skills="comma",
        education="one_line",
        dates=DateStyle(month="Mon YYYY", separator=" – ", present="Current"),
    ),
    features=(
        "a single job of more than eleven years; promotions are told in a bullet, not as separate jobs",
        "ongoing job written 'Mar 2015 – Current'",
        "name with an initial in front; name and contacts on one line",
        "skills list with a remark in brackets: 'SQL (basic)'",
    ),
)

# --------------------------------------------------------------------------
# r26 - customer support, DOCX, labelled contact lines, a gap, hobbies
# --------------------------------------------------------------------------

_MWANGI = Person(
    name="Tallulah Mwangi",
    given="Tallulah",
    family="Mwangi",
    email="tallulah_mwangi@example.org",
    phone="604-555-0127",
    address=("<<address:305-1180 Alder Crescent>>, Vancouver, BC <<address:V9Q 2D4>>",),
)

R26 = ResumeSpec(
    id="r26",
    split="test",
    fmt="docx",
    domain="support",
    person=_MWANGI,
    summary=(
        "Friendly, precise support specialist with eight years of helping people by phone, chat and email, and "
        "before that across a coffee counter. Back at work since early 2023 after a break to care for a parent."
    ),
    skills=(
        SkillGroup(
            "",
            (
                "{{Zendesk}}",
                "{{Shopify}}",
                "{{Salesforce}}",
                "{{Microsoft Office}}",
                "{{Google Workspace}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Customer Experience Specialist",
            employer="Saltspring Outdoor Gear",
            location="Vancouver, BC",
            start="2023-01",
            bullets=(
                "Answer about seventy customers a day by email, chat and phone in {{Zendesk}}.",
                "Handle orders, returns and warranty claims in {{Shopify}}.",
                "Wrote sixty help-centre articles that cut 'where is my order' contacts by a quarter.",
                "Tag and summarise product feedback for the merchandising team every Monday.",
            ),
        ),
        RoleSpec(
            title="Technical Support Representative",
            employer="Cascadia Broadband",
            location="Burnaby, BC",
            start="2018-06",
            end="2021-08",
            bullets=(
                "Diagnosed home-internet faults by phone and remote session; resolved 83% without a "
                "technician visit.",
                "Logged every contact in {{Salesforce}} and kept the average handling time under seven minutes.",
                "Mentored new hires in their first month on the phones.",
            ),
        ),
        RoleSpec(
            title="Barista",
            employer="{{!Java}} Junction Café",
            location="Vancouver, BC",
            start="2016-09",
            end="2018-05",
            bullets=(
                "Opened the shop five days a week, trained four new baristas and remembered the regulars' orders.",
            ),
        ),
    ),
    education=(EducationSpec("Diploma in Business", "Fraser Ridge College", "2014 – 2016"),),
    extras=(
        Extra("languages", ("English (native)", "Swahili (conversational)", "French (intermediate)"), form="inline"),
        Extra("interests", ("Trail running, pottery, raising puppies for a guide-dog charity.",), form="lines"),
    ),
    style=LayoutStyle(
        kind="single",
        page="LETTER",
        font="sans",
        contact="labeled",
        contact_labels=("Address", "Tel", "Email"),
        order=("summary", "experience", "skills", "education", "languages", "interests"),
        headings=(("experience", "Work History"), ("interests", "Hobbies")),
        heading_case="upper",
        heading_mode="bold",
        role="dates_first",
        bullet="*",
        bullet_mode="text",
        skills="comma",
        education="dates_first",
        dates=DateStyle(month="Mon YYYY", separator=" – "),
    ),
    features=(
        "period in front of each job: 'Jun 2018 – Aug 2021: Title, Employer, Place'",
        "a gap of sixteen months between two jobs, explained in the summary",
        "labelled contact lines (Address, Tel, Email) with a street address and a postcode",
        "an employer whose name contains the word Java",
        "bullets typed as asterisks, headings are bold text; underscore in the email address",
        "a short skills list",
    ),
)

RESUMES = (R21, R22, R23, R24, R25, R26)
