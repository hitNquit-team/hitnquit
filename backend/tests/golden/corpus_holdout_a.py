"""The held-back test split, part 1: software and data (r07 - r11).

Nobody who writes a parser may read these specifications or the files made
from them: the test split measures what a parser does with resumes it was
not built against. Everything here is invented.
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
    ResumeSpec,
    RoleSpec,
    SkillGroup,
)

# --------------------------------------------------------------------------
# r07 - software, PDF, profile-export look: sidebar, one fact per line, durations in words
# --------------------------------------------------------------------------

_CASTELLANE = Person(
    name="Ruairi Castellane",
    given="Ruairi",
    family="Castellane",
    email="ruairi.castellane@example.com",
    phone="+1 415 555 0137",
    location="San Francisco Bay Area",
    links=(Link("www.linkedin.com/in/ruairi-castellane", handle="ruairi-castellane"),),
)

R07 = ResumeSpec(
    id="r07",
    split="test",
    fmt="pdf",
    domain="software",
    person=_CASTELLANE,
    tagline="Staff Site Reliability Engineer at Tessellate Cloud",
    summary=(
        "Site reliability engineer who has spent thirteen years keeping other people's software running: first on "
        "a hosting help desk, then as a systems administrator, now leading reliability for a robotics cloud. "
        "I care about boring deployments, honest incident reviews and alerts that mean something."
    ),
    skills=(SkillGroup("", ("{{Kubernetes}}", "{{Terraform}}", "{{Python}}")),),
    roles=(
        RoleSpec(
            title="Staff Site Reliability Engineer",
            employer="Tessellate Cloud",
            location="San Francisco, California, United States",
            start="2023-02",
            prose=(
                "Technical lead of the reliability group of eleven. Set the service-level objectives for the "
                "fleet-telemetry platform and built the error-budget reporting on {{Prometheus}} and {{Grafana}}. "
                "Led the move of 140 services from self-managed clusters to managed {{Kubernetes}} on {{AWS}} "
                "without customer-facing downtime. Every environment is described in {{Terraform}} and rolled "
                "out through {{Argo CD}}; nobody edits production by hand any more."
            ),
        ),
        RoleSpec(
            title="Senior Site Reliability Engineer",
            employer="Tessellate Cloud",
            location="San Francisco, California, United States",
            start="2020-06",
            end="2023-01",
            prose=(
                "Ran the on-call rotation and the incident review process. Wrote the deployment tooling in "
                "{{Python}} and {{Go}}, replaced hand-edited manifests with {{Helm}} charts and cut the median "
                "deploy from 40 minutes to 6. Tuned replication and backups of the three largest {{PostgreSQL}} "
                "databases and rehearsed their recovery every quarter."
            ),
        ),
        RoleSpec(
            title="DevOps Engineer",
            employer="Brightwater Analytics",
            location="Oakland, California, United States",
            start="2017-09",
            end="2020-05",
            prose=(
                "Built the {{CI/CD}} pipelines in {{GitLab CI}} for forty repositories. Containerised the "
                "reporting stack with {{Docker}} and automated server configuration with {{Ansible}}. Introduced "
                "centralised logging on the {{ELK Stack|ELK stack}} and taught the analysts to search it "
                "themselves."
            ),
        ),
        RoleSpec(
            title="Systems Administrator",
            employer="Corvid Games",
            location="Sacramento, California, United States",
            start="2015-03",
            end="2017-08",
            prose=(
                "Looked after 200 {{Linux}} servers and the office network. Wrote {{Bash}} scripts for patching "
                "and backups, ran {{Nginx}} and {{MySQL}} for the player-account services and moved monitoring "
                "from {{Nagios}} to {{Prometheus}}."
            ),
        ),
        RoleSpec(
            title="Technical Support Engineer",
            employer="Halvard Hosting",
            location="Sacramento, California, United States",
            start="2013-06",
            end="2015-02",
            prose=(
                "Second-line support for shared and dedicated hosting customers by phone and ticket. Wrote the "
                "internal guide to diagnosing {{DNS}} and mail-delivery problems that new starters still read."
            ),
        ),
    ),
    education=(
        EducationSpec("Bachelor of Science - BS, Information Systems", "University of Coldwater", "2009 - 2013"),
    ),
    extras=(
        Extra("languages", ("English (Native or Bilingual)", "Spanish (Limited Working)"), form="lines"),
        Extra(
            "certifications",
            (
                "Certified {{Kubernetes}} Administrator (CKA)",
                "HashiCorp Certified: {{Terraform}} Associate",
                "{{AWS}} Certified SysOps Administrator",
            ),
            form="lines",
        ),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="LETTER",
        font="sans",
        contact="sidebar",
        sidebar=("contact", "skills", "languages", "certifications"),
        sidebar_side="left",
        order=("summary", "experience", "education"),
        headings=(("skills", "Top Skills"),),
        heading_case="title",
        role="stacked",
        skills="lines",
        education="school_first",
        dates=DateStyle(month="Month YYYY", separator=" - ", with_duration=True),
        footer="Page #PAGE# of #PAGES#",
        running_first=False,
    ),
    features=(
        "looks like a profile export: sidebar with contact, top skills, languages and certifications",
        "employer, title, period and place each on a line of its own",
        "period followed by its length in words: 'June 2020 - January 2023 (2 years 8 months)'",
        "two jobs under one employer heading that also states the total time there",
        "only three skills in the skills list; the rest only in the job descriptions",
        "two pages; the sidebar is on the first only",
    ),
)

# --------------------------------------------------------------------------
# r08 - software, DOCX, one column, 'Title | Employer | dates', real hyperlinks
# --------------------------------------------------------------------------

_TARROWBY = Person(
    name="Imogen Tarrowby",
    given="Imogen",
    family="Tarrowby",
    email="imogen.tarrowby@example.org",
    phone="07700 900412",
    location="Bristol, UK",
    links=(Link("github.com/itarrowby", handle="itarrowby"),),
)

R08 = ResumeSpec(
    id="r08",
    split="test",
    fmt="docx",
    domain="software",
    person=_TARROWBY,
    tagline="Front-End Developer",
    summary=(
        "Front-end developer with eight years of experience building fast, usable web applications in {{React}} "
        "and {{TypeScript}}. Former print designer, so I notice when the spacing is off."
    ),
    skills=(
        SkillGroup("Languages", ("{{TypeScript}}", "{{JavaScript}}", "{{HTML|HTML5}}", "{{CSS|CSS3}}")),
        SkillGroup("Frameworks", ("{{React}}", "{{Next.js}}", "{{Vue.js|Vue}}", "{{Node.js|Node}}")),
        SkillGroup("Testing", ("{{Jest}}", "{{Cypress}}", "{{Playwright}}")),
        SkillGroup("Tools", ("{{Git}}", "{{Webpack}}", "{{Figma}}", "{{Storybook}}")),
    ),
    roles=(
        RoleSpec(
            title="Senior Front-End Developer",
            employer="Quillfeather Books",
            location="Bristol",
            start="2022-01",
            bullets=(
                "Lead the front end of the online shop: {{React}} and {{Next.js}} with {{TypeScript}}, "
                "server-side rendering and a shared component library documented in {{Storybook}}.",
                "Made the checkout meet {{WCAG}} 2.1 AA and added automated checks to every pull request.",
                "Cut the loading time of product pages from 4.1 s to 1.6 s.",
                "Write the end-to-end tests in {{Playwright}} and mentor two junior developers.",
            ),
        ),
        RoleSpec(
            title="Front-End Developer",
            employer="Mapleton Travel",
            location="Bath",
            start="2019-03",
            end="2021-12",
            bullets=(
                "Rebuilt the booking flow as a single-page application in {{Vue.js}} talking to a {{GraphQL}} API.",
                "Introduced unit tests with {{Jest}} and browser tests with {{Cypress}}; the suite now runs on "
                "every commit.",
                "Worked from {{Figma}} designs and kept a living style guide written in {{Sass}}.",
            ),
        ),
        RoleSpec(
            title="Web Developer",
            employer="Kettle & Crane Digital",
            location="Cardiff",
            start="2017-06",
            end="2019-02",
            bullets=(
                "Built marketing sites and two {{WordPress}} themes for agency clients using {{JavaScript}}, "
                "{{HTML}} and {{CSS}}.",
                "Wrote a small {{Node.js}} service that resized and cached images for all client sites.",
                "Moved the agency's projects from hand-copied uploads to {{Git}} with automated deployments.",
            ),
        ),
        RoleSpec(
            title="Junior Graphic Designer",
            employer="Saltmarsh Press",
            location="Bristol",
            start="2015-09",
            end="2017-05",
            bullets=(
                "Typeset book interiors and covers in {{Adobe InDesign|InDesign}} and prepared artwork in "
                "{{Adobe Illustrator|Illustrator}}.",
                "Taught myself {{JavaScript|JS}} in the evenings and built the press's first online catalogue.",
            ),
        ),
    ),
    education=(EducationSpec("BA (Hons) Graphic Communication", "Severnside College of Art", "2012 – 2015"),),
    extras=(
        Extra(
            "interests",
            ("Bouldering, letterpress printing, {{!Go}} (the board game, 3 kyu) and a very slow sourdough starter.",),
            form="lines",
        ),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="sans",
        contact="one_line",
        order=("summary", "skills", "experience", "education", "interests"),
        headings=(("summary", "Profile"), ("skills", "Tech Stack")),
        heading_case="title",
        heading_mode="style",
        role="pipes",
        bullet_mode="list",
        skills="pipes",
        education="one_line",
        dates=DateStyle(month="Mon YYYY", present="Now"),
        hyperlinks=True,
    ),
    features=(
        "job heading on one line: 'Title | Employer, Place | Jan 2022 – Now'",
        "name and all contacts on one line; email and profile are real hyperlinks",
        "skills separated by pipes; aliases HTML5, CSS3, Vue, Node, JS, InDesign, Illustrator",
        "'Go' among the interests is the board game",
        "a career change: the oldest job is in another profession",
    ),
)

# --------------------------------------------------------------------------
# r09 - data, PDF, serif, ISO dates, publications with co-authors
# --------------------------------------------------------------------------

_ADEYINKA = Person(
    name="Oluwaseun Adeyinka-Roth",
    given="Oluwaseun",
    family="Adeyinka-Roth",
    suffix=", PhD",
    email="o.adeyinka.roth@example.com",
    phone="+49 30 23125 617",
    location="Berlin, Germany",
    links=(Link("github.com/oadeyinka", handle="oadeyinka"),),
)

R09 = ResumeSpec(
    id="r09",
    split="test",
    fmt="pdf",
    domain="data",
    person=_ADEYINKA,
    summary=(
        "Data scientist with a doctorate in computational statistics and eight years of applied work on demand "
        "and pricing models. I like problems where the uncertainty matters as much as the point estimate."
    ),
    skills=(
        SkillGroup("Languages", ("{{Python}}", "{{R}}", "{{SQL}}")),
        SkillGroup("Libraries", ("{{pandas}}", "{{NumPy}}", "{{scikit-learn}}", "{{PyTorch}}", "{{XGBoost}}")),
        SkillGroup(
            "Data platforms",
            ("{{Apache Spark|Spark}}", "{{Apache Airflow|Airflow}}", "{{Snowflake}}", "{{dbt}}"),
        ),
        SkillGroup(
            "Methods",
            (
                "{{Time Series Analysis|time-series analysis}}",
                "{{Bayesian Statistics|Bayesian statistics}}",
                "{{A/B Testing|A/B testing}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior Data Scientist",
            employer="Fennick Mobility GmbH",
            location="Berlin",
            start="2021-04",
            bullets=(
                "Own the demand models behind fleet rebalancing in 14 cities: gradient-boosted trees in "
                "{{XGBoost}} and hierarchical models, retrained nightly through {{Apache Airflow|Airflow}}.",
                "Designed the experiment framework for pricing, sequential {{A/B Testing|A/B testing}} with "
                "guardrail metrics, now used by four product teams.",
                "Cut the cost of the feature jobs by 35% by moving them from {{pandas}} to {{PySpark}} on "
                "{{Databricks}}.",
                "Mentor three data scientists and review for the internal modelling guild.",
            ),
        ),
        RoleSpec(
            title="Data Scientist",
            employer="Lindenhof Retail Group",
            location="Hamburg",
            start="2018-10",
            end="2021-03",
            bullets=(
                "Built the weekly {{Demand Forecasting|demand forecasting}} models for 2,300 stores in {{Python}} "
                "with {{scikit-learn}}; the error fell from 24% to 17%.",
                "Moved the analytics warehouse to {{Snowflake}} and rewrote the transformations in {{dbt}}.",
                "Presented the findings to the merchandising directors in {{Tableau}} dashboards.",
            ),
        ),
        RoleSpec(
            title="Research Assistant",
            employer="Elbmarsch Institute of Applied Statistics",
            location="Hamburg",
            start="2014-10",
            end="2018-09",
            bullets=(
                "Doctoral research in {{Bayesian Statistics|Bayesian statistics}}: hierarchical models for sparse "
                "count data, with simulation studies in {{R}} and {{Stan}}.",
                "Taught the tutorial of the master's course in {{Machine Learning|machine learning}} for three "
                "years.",
                "Wrote the thesis and four papers in {{LaTeX}}.",
            ),
        ),
    ),
    education=(
        EducationSpec("PhD Statistics", "University of Elbmarsch", "2018"),
        EducationSpec("MSc Mathematics", "University of Elbmarsch", "2014"),
        EducationSpec("BSc Mathematics", "Lagos Lakeside University", "2012"),
    ),
    extras=(
        Extra(
            "publications",
            (
                "<<name:Adeyinka-Roth, O.>>, <<name:Feldkamp, J.>> and <<name:Marchetti, L.>> (2022). Hierarchical "
                "demand models for shared mobility. Journal of Urban Mobility Analytics 18, 211–229.",
                "<<name:Marchetti, L.>> and <<name:Adeyinka-Roth, O.>> (2020). Sparse count data in retail: a "
                "comparison of shrinkage priors. Proceedings of the Nordic Workshop on Statistical Computing, "
                "45–58.",
            ),
            form="lines",
        ),
        Extra("languages", ("Yoruba (native)", "English (fluent)", "German (C1)"), form="inline"),
    ),
    style=LayoutStyle(
        kind="single",
        page="A4",
        font="serif",
        contact="centered",
        contact_separator=" · ",
        order=("summary", "experience", "skills", "education", "publications", "languages"),
        headings=(
            ("experience", "Industry and Research Experience"),
            ("skills", "Technical Skills"),
            ("publications", "Selected Publications"),
        ),
        heading_case="title",
        role="employer_first",
        skills="grouped_lines",
        education="split",
        dates=DateStyle(month="YYYY-MM", separator=" – ", present="present"),
        meta_title="CV " + _ADEYINKA.marked_name(),
        meta_author=_ADEYINKA.marked_name(),
    ),
    features=(
        "employer on the first line of each job, title and ISO dates (2021-04 – present) on the second",
        "publications with the names of co-authors, written 'Surname, I.'",
        "hyphenated family name with an academic suffix",
        "skills grouped under sub-headings; aliases Spark and Airflow",
        "name in the document properties",
    ),
)

# --------------------------------------------------------------------------
# r10 - data, DOCX, two columns with the sidebar on the right
# --------------------------------------------------------------------------

_HALLORAN = Person(
    name="Yusuf Halloran",
    given="Yusuf",
    family="Halloran",
    email="yusuf.halloran@example.com",
    phone="020 913 0165",
    location="Cork, Ireland",
    links=(Link("linkedin.com/in/yusufhalloran", handle="yusufhalloran"),),
)

R10 = ResumeSpec(
    id="r10",
    split="test",
    fmt="docx",
    domain="data",
    person=_HALLORAN,
    tagline="Business Intelligence Analyst",
    summary=(
        "Analyst with ten years of turning operational data into decisions for insurers and retailers. Strongest "
        "where a question needs both a careful query and a clear chart."
    ),
    skills=(
        SkillGroup("Analytics", ("{{SQL}}", "{{Power BI}}", "{{Tableau}}", "{{DAX}}", "{{Microsoft Excel|Excel}}")),
        SkillGroup(
            "Data",
            (
                "{{Microsoft SQL Server|SQL Server}}",
                "{{SSIS}}",
                "{{ETL}}",
                "{{Data Modeling|Data modelling}}",
                "{{Python}}",
            ),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior BI Analyst",
            employer="Clonmore Mutual Insurance",
            location="Cork",
            start="2022-02",
            bullets=(
                "Lead analyst for claims: own the {{Power BI}} model and the twelve reports the claims directors "
                "use each week.",
                "Rewrote the slowest {{DAX}} measures and the views beneath them in "
                "{{Microsoft SQL Server|SQL Server}}; the refresh went from 50 minutes to 7.",
                "Built a fraud-referral score in {{Python}} with the investigations unit; referrals up 30% with "
                "the same headcount.",
                "Run the monthly {{Data Visualization|data visualisation}} clinic for forty report authors.",
            ),
        ),
        RoleSpec(
            title="BI Analyst",
            employer="Clonmore Mutual Insurance",
            location="Cork",
            start="2019-05",
            end="2022-01",
            bullets=(
                "Built the nightly {{ETL}} packages in {{SSIS}} that feed the claims warehouse.",
                "Introduced a {{Data Modeling|data modelling}} standard (star schemas, conformed dimensions) for "
                "new subject areas.",
                "Trained underwriters to explore their own portfolios in {{Tableau}}.",
            ),
        ),
        RoleSpec(
            title="Data Analyst",
            employer="Suirside Retail Ltd",
            location="Waterford",
            start="2016-08",
            end="2019-04",
            bullets=(
                "Weekly trading reports for 60 stores in {{Microsoft Excel|Excel}} with "
                "{{Pivot Tables|pivot tables}} and {{VBA}}.",
                "Wrote the {{SQL}} behind the loyalty-card analysis that reshaped the promotions calendar.",
            ),
        ),
        RoleSpec(
            title="Reporting Assistant",
            employer="Deise Credit Union",
            location="Waterford",
            start="2014",
            end="2016",
            bullets=("Prepared the monthly member statistics and the regulator's quarterly return.",),
        ),
    ),
    education=(EducationSpec("BSc Business Information Systems", "Blackwater Institute of Technology", "2010 – 2014"),),
    extras=(
        Extra(
            "certifications",
            (
                "Microsoft Certified: {{Power BI}} Data Analyst Associate (2023)",
                "{{Tableau}} Desktop Specialist (2020)",
            ),
            form="lines",
        ),
        Extra("languages", ("English", "Turkish", "Irish (school level)"), form="lines"),
    ),
    style=LayoutStyle(
        kind="sidebar",
        page="A4",
        font="sans",
        contact="sidebar",
        sidebar=("contact", "skills", "certifications", "languages"),
        sidebar_side="right",
        order=("summary", "experience", "education"),
        headings=(("experience", "Career History"), ("skills", "Skills & Tools")),
        heading_case="upper",
        heading_mode="style",
        role="title_dates_then_employer",
        bullet_mode="list",
        skills="bullets",
        education="two_lines",
        dates=DateStyle(month="Mon YYYY", separator="–"),
    ),
    features=(
        "two columns built as a borderless table; the sidebar (contact, skills) is the right cell, after the jobs",
        "dates without spaces around the dash: 'May 2019–Jan 2022'",
        "skills as bulleted lists under sub-headings; alias SQL Server",
        "two jobs at one employer; oldest job shown with years only",
        "British spelling (data modelling, data visualisation)",
    ),
)

# --------------------------------------------------------------------------
# r11 - data, PDF, table based (period | description), personal data table
# --------------------------------------------------------------------------

_VOSKUIJLEN = Person(
    name="Pieter Voskuijlen",
    given="Pieter",
    family="Voskuijlen",
    email="pieter.voskuijlen@example.org",
    phone="+31 20 555 0164",
    address=("<<address:Zeeburgerkade 212-B>>, <<address:1019 HK>> Amsterdam, Netherlands",),
    details=(
        Detail("birth_date", "Date of birth", "07/11/1990", also=("1990",)),
        Detail("nationality", "Nationality", "Dutch", item="Nationality Dutch"),
        Detail("gender", "Sex", "Male"),
    ),
)

R11 = ResumeSpec(
    id="r11",
    split="test",
    fmt="pdf",
    domain="data",
    person=_VOSKUIJLEN,
    tagline="Data Engineer",
    skills=(
        SkillGroup("Programming", ("{{Python}}", "{{Scala}}", "{{SQL}}", "{{Java}}")),
        SkillGroup(
            "Platforms",
            ("{{Apache Kafka}}", "{{Apache Spark}}", "{{Azure}}", "{{Databricks}}", "{{BigQuery}}"),
        ),
    ),
    roles=(
        RoleSpec(
            title="Senior Data Engineer",
            employer="Zuidas Payments B.V.",
            location="Amsterdam",
            start="2022-09",
            bullets=(
                "Build and run the streaming jobs for card transactions with {{Apache Kafka|Kafka}}, "
                "{{Apache Flink|Flink}} and {{Scala}}.",
                "Operate the lakehouse on {{Azure}} with {{Databricks}} and {{Delta Lake}}.",
                "On call for the data platform one week in six.",
            ),
        ),
        RoleSpec(
            title="Data Engineer",
            employer="Polderlicht Energy",
            location="Utrecht",
            start="2019-11",
            end="2022-08",
            bullets=(
                "Wrote batch jobs in {{PySpark}} and scheduled them with {{Apache Airflow|Airflow}}.",
                "Modelled smart-meter readings in {{BigQuery}} and wrote the tests in {{dbt}}.",
                "Packaged the jobs with {{Docker}} and deployed them through {{Jenkins}}.",
            ),
        ),
        RoleSpec(
            title="ETL Developer",
            employer="Waalhaven Logistics",
            location="Rotterdam",
            start="2016-02",
            end="2019-10",
            bullets=(
                "Developed {{ETL}} flows in {{Informatica PowerCenter|Informatica}} from the warehouse-management "
                "system into an {{Oracle Database|Oracle}} data warehouse.",
                "Wrote and tuned {{PL/SQL}} procedures for the nightly load.",
            ),
        ),
        RoleSpec(
            title="Trainee Database Administrator",
            employer="IJmond Regional Hospital",
            location="Haarlem",
            start="2014-09",
            end="2016-01",
            bullets=(
                "Monitored backups and applied patches to {{Microsoft SQL Server|SQL Server}} and "
                "{{Oracle Database|Oracle}} instances.",
                "Wrote {{PowerShell}} scripts for the nightly checks.",
            ),
        ),
    ),
    education=(
        EducationSpec("BSc Computer Science", "Kennemerland University of Applied Sciences", "09/2010 – 07/2014"),
    ),
    extras=(
        Extra("languages", ("Dutch (mother tongue)", "English (C1)", "German (B2)"), form="inline"),
        Extra("certifications", ("Microsoft Certified: {{Azure}} Data Engineer Associate (2023)",), form="lines"),
    ),
    style=LayoutStyle(
        kind="table",
        page="A4",
        font="sans",
        contact="details_table",
        contact_labels=("Address", "Telephone", "E-mail"),
        order=("experience", "education", "skills", "languages", "certifications"),
        headings=(
            ("experience", "Work experience"),
            ("education", "Education and training"),
            ("skills", "Digital skills"),
            ("languages", "Language skills"),
        ),
        heading_case="upper",
        table_form="europass",
        bullet="-",
        skills="comma",
        dates=DateStyle(month="MM/YYYY", separator=" – ", present="Current"),
        footer="Curriculum vitae of " + _VOSKUIJLEN.marked_name() + "\tPage #PAGE# / #PAGES#",
        running_first=False,
    ),
    features=(
        "tables in a PDF: personal data, then one row per job (period | title, employer, duties)",
        "numeric dates with 'Current' for the ongoing job: '09/2022 – Current'",
        "date of birth, nationality and sex in the personal data table",
        "no summary; duties as lines starting with a hyphen inside the table cell",
        "aliases Kafka, Flink, Airflow, Informatica, Oracle, SQL Server",
        "footer with the name on every page, read after the body",
    ),
)

RESUMES = (R07, R08, R09, R10, R11)
