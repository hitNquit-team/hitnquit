# HR dataset import

Run this after the database migration:

```powershell
cd D:\Hit&Quit\hitnquit\backend
python -m alembic upgrade head
python -m scripts.seed_db --data-dir D:\data\hr --tenant-name "Example organisation"
```

`--data-dir` must contain these exact files:

- `IBM HR Employee Attrition Data.csv`
- `sample_hris_anonymized.csv`
- `HR Employee Survey Responses_Dataset.xlsx`

Only the `HR Survey Reponses` or `HR Survey Responses` worksheet is imported;
the workbook's `Data Dictionary` and other worksheets are ignored. Survey
rows are feedback-only and must contain an employee key (`EmployeeNumber`,
`employee_id`, `Employee ID`, or another documented HRIS key) matching an
employee already imported from IBM HR or HRIS. `Response ID` identifies the
feedback response and is never treated as an employee key. Rows without a
matching employee are rejected and counted. The source-to-database mapping is
implemented in `scripts/seed_db.py` and accepts the IBM names
(`JobRole`, `OverTime`, `MonthlyIncome`, `WorkLifeBalance`, `YearsAtCompany`,
`Attrition`) plus snake-case and common HRIS alternatives.

Normalization rules:

- `YearsAtCompany` is converted to `tenure_months` (`years * 12`, rounded).
- `MonthlyIncome` is stored as source currency per month; no currency conversion
  is assumed.
- `OverTime` becomes a nullable boolean and `WorkLifeBalance` a nullable
  integer.
- Empty or invalid values remain `NULL`. No exit reason is inferred;
  `exit_reason` remains `NULL` when the source has none.
- The embedding text follows the `profile-text-v2` template, the same one a
  parsed resume goes through (`app/services/profile_text.py`): `Position`,
  `Department`, `Experience` (whole years before hiring) and `Education`. A
  feature the source does not have is left out. Only what is known when a
  person is hired goes into the text: tenure, attrition, pay, overtime, survey
  scores and personal attributes never do. The column-by-column decisions are
  in the docstring of `scripts/seed_db.py`.
- Embeddings use `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions,
  normalized). Every vector is stored with `parser_version` (`hr-seed-v2`),
  `profile_text_version` and `embedding_model`; Model 2 compares a candidate
  only with history that has the same template and model.

Each row receives a deterministic key from `(tenant, file name, source ID)`.
If a source has no ID, a SHA-256 hash of the row is used. A second run reports
those rows as `skipped` and does not create duplicates. The final JSON summary
contains the counts `imported`, `updated`, `skipped` and `rejected` plus
non-sensitive `skip_reasons`, `rejection_reasons`, and `normalization_reasons`
(including `already_imported`, `empty_row`, `missing_employee_key`,
`employee_not_found`, `duplicate_source_id`, `no_profile_features`,
`unknown_education_level`, `inconsistent_experience` and
`legacy_profile_retired`); rejected rows are logged with dataset and row
number, never with row contents.

Rows are compared with what is stored before anything is written. A second run
therefore changes nothing and does not load the embedding model. A database
seeded by the earlier `hr-seed-v1` import is updated in place, with the same
ids: run the migration and the seed once (about two minutes on a CPU). Until
then its vectors have no template version and match no new candidate.

`python scripts/evaluate_model2_offline.py --data-dir <dir>` measures Model 2
on the same files without a database (leave-one-out); the results are in
[`docs/model2/OFFLINE_EVALUATION.md`](../../docs/model2/OFFLINE_EVALUATION.md).

The embedding model and its revision are configured through
`EMBEDDING_MODEL_PATH` and `EMBEDDING_MODEL_REVISION`. The default revision is
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`; the configured model must produce
384-dimensional normalized vectors, and both its name and revision are stored
in `resumes.embedding_model`.

# Issue a development access token

Every `/api/v1/*` request needs `Authorization: Bearer <token>`. The tenant of
a request is the `tenant_id` claim of the token; it is never sent in the body
or the query. Until SSO exists, tokens are signed locally with
`AUTH_JWT_SECRET` (environment or `backend/.env`), which must have the value
the API was started with:

```powershell
python -m scripts.dev_token --tenant-id <tenant uuid>
python -m scripts.dev_token --tenant-id <tenant uuid> --role viewer --ttl-minutes 15
```

Roles: `admin` and `hr_manager` (default) may create data; `analyst` and
`viewer` only read. The token is valid for 60 minutes unless `--ttl-minutes`
(1 to 1440) says otherwise. Anyone who knows the key can issue a token for any
tenant, so keep the key out of the repository and out of shared channels.

# Run the Epic 2 demo

`demo_epic2.py` drives a running stack (API, worker and a database with the
seeded history, see `docs/ingestion/RUNBOOK.md`) the way a client would. It
uploads three synthetic resumes from `tests/golden/resumes/dev`, waits for
each job and shows the stored profile and the prediction with its neighbours.
It then checks a repeated upload with the same `Idempotency-Key`, an
organisation without history (`insufficient_data`) and the access rules: `404`
for another organisation's records, `401` without a token, `403` for a
read-only role.

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://postgres:<password>@localhost:5432/app_db"
$env:AUTH_JWT_SECRET = "<the value the API was started with>"
python -m scripts.demo_epic2 --report ../docs/EPIC2_DEMO.md
```

Organisations and vacancies have no API yet, so the script writes two
vacancies and one empty organisation straight to the database, with fixed ids:
a rerun reuses them. Every run uploads the three resumes again, so it adds
three candidates and their predictions. The exit code is 0 only when every
check passed. `--history-tenant` names the organisation the seed filled
(default: `SEED_TENANT_NAME`), `--api-url` the API (default:
`http://localhost:8000`).

# Open the demo page

`demo_ui.py` serves a small web page for a presentation on
<http://localhost:8080>: choose a vacancy and a resume, see the profile, the
prediction and the tenure of the people it was calculated from. It needs the
same running and seeded stack as `demo_epic2.py`; settings that are not in the
environment are read from `infra/docker/.env`.

```powershell
python -m scripts.demo_ui
```

The page has no sign-in and acts as an HR manager of the demo organisation, so
the server listens on 127.0.0.1 only. It signs the access tokens itself; the
key never reaches the browser.

The tab "Звільнення" is an exit form (`demo_exits.py`): pick a current
employee, the main reason, optionally a second one and what could have kept
the person. The employee becomes `exited` and counts in the very next
prediction. Only the main reason and the tenure influence it. Answers are
codes, never free text; an exit entered here can be undone on the same tab.

The datasets hold no exit reasons. `python -m scripts.demo_exit_reasons` adds
invented ones to a local database, `--remove` deletes them; the page says that
they are invented. Never measure Model 2 on a database that contains them.

# Run a test prediction

Start PostgreSQL and the API stack from the repository root:

```powershell
docker compose -f infra/docker/docker-compose.yml up -d db web
```

Install the backend dependencies and run the script from the `backend`
directory:

```powershell
cd D:\Hit&Quit\hitnquit\backend
python -m pip install -r requirements.txt
python -m scripts.run_test_prediction `
  --database-url "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db"
```

The script creates a demo tenant, a candidate, historical employees, resumes,
and exit feedback. It then creates and prints one persisted prediction.
Rerunning the script is safe because its demo records use stable UUIDs.

The tenant name can be changed:

```powershell
python -m scripts.run_test_prediction `
  --database-url "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db" `
  --tenant-name "my-test-tenant"
```

Instead of passing `--database-url`, set `DATABASE_URL` in your shell:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db"
python -m scripts.run_test_prediction
```
