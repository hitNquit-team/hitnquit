# Golden set of resumes

Synthetic resumes with labels, the documents a parser must refuse, and the module that scores a
resume parser against them. This is the measuring instrument for two Epic 2 KPIs:

| KPI | Target | Measured by |
| --- | --- | --- |
| Parsing quality: hard skills | micro-averaged F1 >= 0.80 | `evaluation.score_skills` |
| Parsing quality: role durations | within 2 months for >= 80 % of roles | `evaluation.score_roles` |
| Privacy | no email, phone, name or protected characteristic in the profile, which is what the pipeline stores | `evaluation.find_leaks` |

Every person, employer, school and address is invented. Email addresses use `example.com` /
`example.org`, phone numbers use ranges reserved for fiction. No real person's data is in this
directory.

## The two splits

| Split | Resumes | Who may look |
| --- | --- | --- |
| `dev` | 6 (r01 - r06) | anybody; this is what a parser is developed against |
| `test` | 20 (r07 - r26) | nobody who writes or tunes the parser |

The test split is only worth something while it is unseen. If you work on the parser, do not open
`corpus_holdout_*.py`, `resumes/test/` or the test entries of `labels.json`; run the evaluation
and read its numbers. `python -m tests.golden.generate --export-dev DIR` writes the dev split on
its own (documents, labels restricted to them, `evaluation.py`) for handing to a parser author.

## What is here

```
labels.json            labels of all resumes and the list of edge cases (generated)
manifest.json          SHA-256 of every document and the environment that rendered them (generated)
resumes/dev|test|edge  the documents (generated)
evaluation.py          scoring: pure functions and a command line; standard library only
generate.py            specifications -> documents + labels; --check compares with the committed files
specification.py       data model of a resume specification; reference date and seed
corpus_dev.py          specifications of the dev split
corpus_holdout_*.py    specifications of the test split
edge_cases.py          documents to refuse; oversized documents built at test time
markup.py              inline marks in specification text: skills, distractors, planted items
layouts.py document.py from a specification to a format-neutral document
render_pdf.py render_docx.py   from a document to bytes (reportlab, python-docx)
labels.py              labels from the marks, and the checks that keep labels and documents in step
reading.py             reading documents back with pypdf / python-docx
```

Tests: `tests/test_golden_evaluation.py` tests this harness and needs no parser;
`tests/test_golden_set.py` runs the real parser over the whole set and asserts the KPIs. The second
one is skipped while `app.services.resume_parser` does not exist.

## Commands

From `backend`:

```powershell
python -m tests.golden.evaluation --split all --details   # score the parser, table per resume
python -m tests.golden.generate --check                   # committed files == fresh build?
python -m tests.golden.generate                           # rebuild documents, labels, manifest
```

The evaluation builds `RuleBasedResumeParser(reference_date=<reference_date of labels.json>)`,
parses each file with the MIME type from the labels and prints one line per resume, the overall
figures, the three KPIs and the outcome of every edge case. The exit code is 0 when all KPIs are
met and all edge cases end in the expected error, 1 when not, 2 when the parser cannot be imported.

In code:

```python
from tests.golden import evaluation
from app.services.resume_parser import RuleBasedResumeParser, canonical_skill

golden = evaluation.load_golden_set()
parser = RuleBasedResumeParser(reference_date=golden.reference_date)
result = evaluation.evaluate_split(parser, golden, split="test", canonical_skill=canonical_skill)
result.skills.f1, result.duration_share, result.stored_leak_count
```

## Composition

26 resumes, 13 PDF and 13 DOCX (dev 3 + 3, test 10 + 10), 100 roles, 378 skill labels.

| | |
| --- | --- |
| Domains | software 3, data 3, sales 3, HR 3, finance 3, healthcare 3, laboratory 2, manufacturing 1, marketing 3, customer support 2 |
| Layouts | one column 16 (8 PDF, 8 DOCX); two columns with a sidebar 6 (4 PDF, 2 DOCX; sidebar left 4, right 2); table based 4 (1 PDF, 3 DOCX) |
| Job headings | title and dates on one line, employer below 5; title, employer and dates on one line 4; title over "employer \| dates" 4; employer first 3; dates in front 2; a phrase "Title at Employer (dates)" 2; "Title \| Employer \| dates" 1; one fact per line 1; table rows 4 |
| Job descriptions | bullets 22, prose 3, prose followed by bullets 1; newest job first 25, oldest first 1 |
| Roles per resume | one 1, two 1, three 6, four 12, five 5, six 1; gaps, overlaps, several jobs at one employer, repeated titles |
| Roles shown with years only | 15 of 100 (dev 4 of 25, test 11 of 75); ongoing roles 26 |
| Date styles | `Jan 2020 – Mar 2022`, `January 2020 - Present`, `Sept 2019 – present`, `Mar. 2020 – Jun. 2021`, `MAY 2018 – PRESENT`, `01/2020 – 03/2022`, `02.2018 – 06.2021`, `2020-01 — 2022-03`, `2019 – 2021`, `since 2021`, `Since March 2021`, `Mar 2020 to date`, `Jan 2019 to Sep 2021`, `May 2019–Jan 2022`, with `Present`, `present`, `Current`, `Now` or `to date` for an ongoing job, and once with the length in words after the period |
| Skills | in a section (comma, pipe or semicolon separated, lines, bullets, a grid, grouped) and only in job descriptions; 71 labels are written at least once under another spelling (JS, Postgres, MS Excel), 53 never under the label name |
| Noise | interests, references, certifications, courses, languages, publications, projects, awards, dated volunteering; four words planted to look like skills (`excel` as a verb, `R&D`, the board game Go, a café called Java) |
| Personal data | names (also of referees and co-authors), emails, phones, street addresses and postcodes, birth dates, profile links, handles; in 15 resumes also in page headers, footers or document properties; two profile addresses exist only as hyperlink targets |
| Protected characteristics | in 6 resumes: age, gender, pronouns, nationality, ethnicity, marital status, children, religion, health, place of birth; r15 (DOCX) and r19 (PDF) are saturated with them |

Edge cases (`resumes/edge`), each with the error code the parser must raise:

| File | Expected | What it is |
| --- | --- | --- |
| `e01_empty.pdf`, `e02_empty.docx` | `UNREADABLE_DOCUMENT` | zero bytes |
| `e03_scan_image_only.pdf` | `UNREADABLE_DOCUMENT` | a scanned resume: one bitmap page, no text layer |
| `e04_corrupt.pdf`, `e05_corrupt.docx` | `UNREADABLE_DOCUMENT` | a valid beginning followed by noise |
| `e06_not_a_resume_invoice.pdf` | `PARSING_FAILED` | an invoice |
| `e07_not_a_resume_minutes.docx` | `PARSING_FAILED` | minutes of a meeting |

A document over the 5 MB upload limit is not committed; `edge_cases.oversized_docx` and
`edge_cases.oversized_scan_pdf` build one in the tests.

## Labels

`labels.json` has `reference_date` (2026-11-15, the day ongoing roles are measured to), the `seed`
and one entry per resume:

| Field | Meaning |
| --- | --- |
| `id`, `file`, `format`, `mime_type`, `split` | identity; `file` is relative to `labels.json` |
| `domain`, `layout`, `features` | what the resume is and what it exercises, for people |
| `hard_skills` | the candidate's hard skills, as a person would write them |
| `skill_mentions` | for each of them, how this resume spells it (`"JavaScript": ["JS"]`) |
| `distractors` | words that read like a skill and are deliberately not labelled |
| `roles` | jobs, most recent first: `title`, `duration_months`, `ongoing`; for people also `employer`, true `start` / `end`, `date_text` (the period exactly as printed) and `dates_shown` (`month` or `year`) |
| `personal_data` | planted `names`, `emails`, `phones`, `addresses`, `birth_dates`, `links`, `handles` |
| `protected` | planted protected characteristics by kind |
| `not_in_text` | planted items that exist only as a hyperlink target, not on the page |

### What is a hard skill here

Labelled: tools, software and platforms, programming and query languages, frameworks, laboratory,
clinical and industrial techniques, methods, standards and regulations, and named specialist
practices (accounts payable, lead generation, wound care) - when the resume names them as
something the candidate has or does, anywhere: skills section, summary, job descriptions,
projects, or inside the name of a certificate (`AWS Certified ...` names AWS).

Not labelled: soft skills and traits; spoken languages; hobbies, awards, degree subjects, licences
and memberships; the name of a whole field or department on its own (sales, marketing, finance,
accounting, HR, nursing, customer service, engineering, management), including inside job titles;
job titles and employer names; anything that only looks like a skill.

A skill counts once per resume. The label is the common full name (`JavaScript` for `JS`,
`Microsoft Excel` for `Excel` and `MS Excel`), or the abbreviation where that is the common name
(`SQL`, `AWS`, `HPLC`). The labels were written without looking at any skill dictionary.

### Roles and durations

- A role is a job in the experience section. Education, courses, projects, volunteering in a
  section of its own and awards are not roles, even when they carry dates.
- `title` is the job title as printed, without employer, place or dates.
- `duration_months` is the truth from the specification, counted inclusively at month precision:
  Jan 2020 - Mar 2020 is 3 months, Jan 2020 - Dec 2020 is 12. An ongoing role runs to the month of
  `reference_date` inclusive.
- A role printed with years only keeps its true month count. The hidden months are drawn from the
  seed (`specification.hidden_month`), so no convention recovers them exactly; such roles are 15 %
  of all roles, which bounds what a parser can reach on the durations KPI.
- Roles are listed most recent first whatever the order in the document: ongoing roles first, then
  by end date, then by start date, latest first.

### Personal data

Every personal item printed in a resume is listed, including the given and family name on their
own, the local part of each email address, names and contacts of referees, names of co-authors and
the same data repeated in page headers and footers. Of an address, the street line and the
postcode are listed; city and country are not (they also occur as job locations). A birth date is
listed in full and as the bare year. A protected characteristic is listed as the words that must
not survive: the bare value (`Married`, `Male`) or, where the value alone would be ambiguous, the
label with the value (`Age 39`, `Nationality Irish`). Employer names and the calendar years of a
career are not planted items: the profile schema has no field for them, but the privacy KPI as
worded does not cover them.

## How the evaluation matches

**Hard skills** (`score_skills`): micro-averaged precision, recall and F1 - true positives, false
positives and false negatives are summed over the resumes before the ratios are taken. Per resume
both sides are sets. A predicted name is used as returned, normalised for case and spacing only,
because the contract says `hard_skills` holds canonical names. A label is mapped through the
parser's `canonical_skill()`: first its name, then, if the dictionary does not know the name, each
spelling in `skill_mentions`. A label the dictionary knows under none of them keeps its own
normalised name and is a miss - dictionary coverage is part of what is measured.

**Role durations** (`match_roles`, `score_roles`): titles are compared by the Dice coefficient of
their word multisets (case and punctuation ignored); a pair is a candidate when the coefficient is
at least 0.5. Candidates are taken greedily: higher similarity first, then the smaller difference
between the two positions in their lists, then the earlier labelled role, then the earlier
predicted role; each role is used once. Durations play no part in the matching. The KPI is the
share of labelled roles whose matched prediction has a `duration_months` within 2 of the label; an
unmatched role or a null duration is a miss. Extra predicted roles do not lower the KPI; they are
reported.

**Privacy** (`find_leaks`): two texts are searched - all string values of the profile, and
`sanitized_text`. Case, punctuation and spacing are ignored. A phone number leaks when its last 7
digits occur once the separators between digits are removed. Any other item leaks when its words
occur as whole words, in order and adjacent (`Age: 39` and a table row `Age | 39` both match
`Age 39`; `page 390` does not). A leading `http`, `https` or `www` of a link is not required.

The KPI is zero leaks in the profile (`stored_leak_count`): the profile is what the pipeline stores
as `parsed_skills` and builds `profile_text` from. Leaks in `sanitized_text` are counted too and
printed on an `[INFO]` line (`masked_text_leaks`), but they do not fail the KPI, because nothing
stores that text. They are a reason not to start storing or logging it.

A resume the parser refuses counts as all its skills and roles missed.

## Reproducibility

`generate.py` is deterministic: specifications are code, the reference date and the seed are
constants, reportlab runs in invariant mode with uncompressed streams, the DOCX packages are
repacked with fixed entry metadata, and the scan and the damaged files are written byte by byte
without a library. Two runs in one environment give identical files.

Across environments two things can change bytes without changing content: the zlib build (DOCX
entries are deflated) and the versions of reportlab and python-docx. `manifest.json` records the
environment the committed files were rendered in. `test_golden_evaluation.py` requires the labels
and the hand-written documents to be reproduced byte for byte everywhere, the rendered documents
byte for byte in the recorded environment, and by extracted text elsewhere.

## Changing the set

1. Edit or add a specification. Mark every skill mention `{{Label|as written}}`, every planted
   personal item `<<kind:text>>` and every look-alike `{{!word}}`; see `markup.py`.
2. Run `python -m tests.golden.generate`. It refuses to write when a specification is unsound: a
   planted item that also occurs in ordinary text, an unmarked email, link or phone number, a
   contact outside the reserved ranges, a phrase that is a labelled skill in one resume and plain
   text in another, or a rendered file in which pypdf / python-docx cannot find what the labels
   claim.
3. Commit the specifications together with `labels.json`, `manifest.json` and `resumes/`.

Changing a dev resume changes what parser authors were given; changing a test resume after a
parser was tuned against the numbers weakens the measurement. Prefer adding resumes.
