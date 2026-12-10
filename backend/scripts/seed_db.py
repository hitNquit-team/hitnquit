"""Import the supplied HR files into PostgreSQL/pgvector.

The importer is deliberately source-oriented: every row gets a deterministic
source key, so rerunning the command does not create duplicate records.

Profiles (``hr-seed-v2``)
-------------------------
A historical employee is vectorized from the same template as a candidate
(``profile-text-v2``, see ``app/services/profile_text.py``): only what was
known on the day of hiring. What each source column is used for:

IBM HR Employee Attrition Data.csv

* ``JobRole`` -> Position, ``Department`` -> Department. They are the values
  at the time of the export; the files do not keep the role at hiring.
* ``Education`` (1-5: below college, college, bachelor, master, doctor) and
  ``EducationField`` -> Education. "College" is rendered as ``vocational``
  and the field "Other" is left out, because it names no field.
* ``TotalWorkingYears - YearsAtCompany`` -> Experience: the years worked
  before joining. Tenure is used only to subtract it out again.
* ``YearsAtCompany`` -> ``employees.tenure_months`` and ``Attrition`` ->
  ``employees.status``. They are the outcome Model 2 predicts and never enter
  the text.
* ``MonthlyIncome``, ``OverTime``, ``WorkLifeBalance`` -> the ``employees``
  columns, as before, and never the text: the person's own pay, overtime and
  a survey score are not known at hiring.
* Not read at all: ``Age``, ``Gender``, ``MaritalStatus``, ``Over18``,
  ``DistanceFromHome`` (protected characteristics and their proxies);
  ``DailyRate``, ``HourlyRate``, ``MonthlyRate``, ``PercentSalaryHike``,
  ``StockOptionLevel`` (own pay); ``BusinessTravel`` (own working
  conditions); ``EnvironmentSatisfaction``, ``JobSatisfaction``,
  ``RelationshipSatisfaction``, ``JobInvolvement``, ``PerformanceRating``,
  ``TrainingTimesLastYear``, ``YearsInCurrentRole``,
  ``YearsSinceLastPromotion``, ``YearsWithCurrManager`` (recorded after
  hiring); ``JobLevel`` (the grade at the time of the export, which grows
  with tenure); ``NumCompaniesWorked`` (a parsed resume keeps no employers,
  so a candidate has nothing to compare it with); ``EmployeeCount``,
  ``StandardHours`` (constants).

sample_hris_anonymized.csv

* ``Business_Title`` -> Position, ``Department_Category`` -> Department,
  ``Tenure_Years`` -> ``employees.tenure_months``, ``Attrited`` ->
  ``employees.status``.
* Not read: ``Engagement_Score`` (a survey after hiring),
  ``Attrition_Risk_Score`` and ``Risk_Category`` (derived from the outcome).

A row without any hiring-time feature gets no profile and is not imported.

The command converges on that state from anywhere: a new row is inserted, a
row imported by ``hr-seed-v1`` is updated in place (same employee and resume
ids, new text, vector and versions), an up-to-date row is left untouched, so a
second run changes nothing and does not load the embedding model.
``predictions`` and ``prediction_matches`` are never read or written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

import pandas as pd
from sqlalchemy import create_engine, null, select
from sqlalchemy.orm import Session

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Employee, ExitFeedback, Resume, Tenant
from app.schemas.profile import EducationLevel, ParsedEducationV1, ParsedProfileV1
from app.services.embedding_service import EmbeddingService, SentenceTransformerEmbeddingService
from app.services.profile_text import (
    PROFILE_TEXT_VERSION,
    HistoricalHiringRecord,
    build_historical_profile_text,
)

LOGGER = logging.getLogger("seed_db")
PARSER_VERSION = "hr-seed-v2"
NAMESPACE = uuid.UUID("c1a8e7af-7dd2-4c8b-a5e8-92e66c236965")

ALIASES: dict[str, tuple[str, ...]] = {
    "record_id": ("EmployeeNumber", "employee_id", "Employee ID", "Response ID", "id", "ID"),
    "survey_employee_key": (
        "EmployeeNumber", "employee_id", "Employee ID", "Employee Number",
        "employee_number", "HRIS ID", "worker_id", "Worker ID", "person_id",
    ),
    "job_title": ("JobRole", "job_title", "Job Title", "position", "Position", "Business_Title"),
    "department": ("Department", "department", "Department_Category", "department_category"),
    "education_level": ("Education", "education", "education_level", "Education Level"),
    "education_field": ("EducationField", "education_field", "Education Field"),
    "total_working_years": ("TotalWorkingYears", "total_working_years", "Total Working Years"),
    "overtime": ("OverTime", "overtime", "Overtime", "haveOT"),
    "monthly_income": ("MonthlyIncome", "monthly_income", "Monthly Income"),
    "work_life_balance": ("WorkLifeBalance", "work_life_balance", "Work Life Balance", "WLB"),
    "years_at_company": (
        "YearsAtCompany", "years_at_company", "Tenure Years", "tenure_years", "Tenure_Years"
    ),
    "hire_date": ("hire_date", "HireDate", "Start Date", "start_date"),
    "exit_date": ("exit_date", "ExitDate", "Termination Date", "termination_date"),
    "attrition": ("Attrition", "attrition", "employment_status", "status", "Attrited"),
    "exit_reason": ("ExitReason", "exit_reason", "Reason for Leaving", "termination_reason"),
    "survey_date": ("SurveyDate", "survey_date", "Response Date", "response_date"),
}

# The IBM file codes ``Education`` as 1-5; other exports may spell the level out.
_EDUCATION_LEVEL_CODES: dict[int, EducationLevel] = {
    1: "secondary",
    2: "vocational",
    3: "bachelor",
    4: "master",
    5: "doctorate",
}
_EDUCATION_LEVEL_NAMES: dict[str, EducationLevel] = {
    "below college": "secondary",
    "secondary": "secondary",
    "college": "vocational",
    "vocational": "vocational",
    "bachelor": "bachelor",
    "master": "master",
    "doctor": "doctorate",
    "doctorate": "doctorate",
}


@dataclass
class ImportSummary:
    imported: int = 0
    updated: int = 0
    skipped: int = 0
    rejected: int = 0
    skip_reasons: dict[str, int] | None = None
    rejection_reasons: dict[str, int] | None = None
    normalization_reasons: dict[str, int] | None = None

    def __post_init__(self) -> None:
        self.skip_reasons = {}
        self.rejection_reasons = {}
        self.normalization_reasons = {}

    def skipped_for(self, reason: str) -> None:
        self.skipped += 1
        assert self.skip_reasons is not None
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1

    def rejected_for(self, reason: str) -> None:
        self.rejected += 1
        assert self.rejection_reasons is not None
        self.rejection_reasons[reason] = self.rejection_reasons.get(reason, 0) + 1

    def noted(self, reason: str) -> None:
        assert self.normalization_reasons is not None
        self.normalization_reasons[reason] = self.normalization_reasons.get(reason, 0) + 1

    def report(self) -> dict[str, Any]:
        return {
            "imported": self.imported,
            "updated": self.updated,
            "skipped": self.skipped,
            "rejected": self.rejected,
            "skip_reasons": self.skip_reasons,
            "rejection_reasons": self.rejection_reasons,
            "normalization_reasons": self.normalization_reasons,
        }


@dataclass(frozen=True, slots=True)
class SourceEmployee:
    """One employee row after normalization, before it touches the database."""

    dataset: str
    record_id: str
    status: str
    tenure_months: int | None
    job_title: str | None
    overtime: bool | None
    monthly_income: float | None
    work_life_balance: int | None
    hire_date: date | None
    exit_date: date | None
    exit_reason: str | None
    survey_date: date | None
    hiring_record: HistoricalHiringRecord
    profile_text: str


@dataclass(frozen=True, slots=True)
class SourceFile:
    """The employees of one file, plus the keys of rows that have no profile."""

    dataset: str
    employees: tuple[SourceEmployee, ...]
    unprofiled_record_ids: tuple[str, ...]


def _clean(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _column(row: pd.Series, name: str) -> Any:
    for alias in ALIASES[name]:
        if alias in row.index:
            value = _clean(row[alias])
            if value is not None:
                return value
    normalized = {re.sub(r"[^a-z0-9]", "", str(c).lower()): c for c in row.index}
    for alias in ALIASES[name]:
        column = normalized.get(re.sub(r"[^a-z0-9]", "", alias.lower()))
        if column is not None:
            value = _clean(row[column])
            if value is not None:
                return value
    return None


def _text(value: Any) -> str | None:
    value = _clean(value)
    return None if value is None else str(value)


def _label(value: Any) -> str | None:
    """Readable form of a coded HR value: ``Case_Worker`` -> ``Case Worker``."""
    text = _text(value)
    if text is None:
        return None
    text = " ".join(text.replace("_", " ").split()).strip(" ,;")
    return text or None


def _number(value: Any) -> float | None:
    value = _clean(value)
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def _date(value: Any) -> date | None:
    value = _clean(value)
    if value is None:
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def _boolean(value: Any) -> bool | None:
    text = _text(value)
    if text is None:
        return None
    if text.lower() in {"yes", "y", "true"}:
        return True
    if text.lower() in {"no", "n", "false"}:
        return False
    # A flag column with empty cells is read as floats, so 1 arrives as "1.0".
    number = _number(text)
    if number == 1:
        return True
    if number == 0:
        return False
    return None


def _source_id(row: pd.Series) -> str:
    explicit = _column(row, "record_id")
    if explicit is not None:
        return str(explicit)
    stable = "|".join("" if _clean(value) is None else str(_clean(value))
                      for value in row.tolist())
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32]


def _read(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".xlsx":
        sheets = pd.read_excel(path, sheet_name=None)
        normalized_names = {
            re.sub(r"[^a-z0-9]", "", name.lower()): name for name in sheets
        }
        sheet_name = next(
            (
                normalized_names[name]
                for name in ("hrsurveyresponses", "hrsurveyreponses")
                if name in normalized_names
            ),
            None,
        )
        if sheet_name is None:
            raise ValueError("survey_sheet_not_found")
        return sheets[sheet_name]
    return pd.read_csv(path)


def _education_level(value: Any, summary: ImportSummary) -> EducationLevel | None:
    text = _text(value)
    if text is None:
        return None
    number = _number(text)
    if number is not None and number == int(number):
        level = _EDUCATION_LEVEL_CODES.get(int(number))
    else:
        level = _EDUCATION_LEVEL_NAMES.get(text.lower())
    if level is None:
        summary.noted("unknown_education_level")
    return level


def _prior_experience_months(row: pd.Series, summary: ImportSummary) -> int | None:
    """Months worked before joining: total working years minus years at the company."""
    total_years = _number(_column(row, "total_working_years"))
    company_years = _number(_column(row, "years_at_company"))
    if total_years is None or company_years is None:
        return None
    if total_years < company_years:
        summary.noted("inconsistent_experience")
        return None
    return round((total_years - company_years) * 12)


def _hiring_record(row: pd.Series, summary: ImportSummary) -> HistoricalHiringRecord:
    """The hiring-time facts of a row: the only values that reach the profile text."""
    level = _education_level(_column(row, "education_level"), summary)
    field = _label(_column(row, "education_field"))
    if field is not None and field.lower() == "other":
        field = None
    if level is None and field is not None:
        level = "other"
    return HistoricalHiringRecord(
        position=_label(_column(row, "job_title")),
        department=_label(_column(row, "department")),
        prior_experience_months=_prior_experience_months(row, summary),
        education_level=level,
        education_field=field,
    )


def parsed_profile(record: HistoricalHiringRecord) -> dict[str, Any]:
    """The hiring-time facts as a ``parsed-profile-v1`` document for ``resumes.parsed_skills``.

    A historical employee has no resume, so skills and roles are empty; the
    position is in ``employees.job_title``.
    """
    education = (
        []
        if record.education_level is None
        else [ParsedEducationV1(level=record.education_level, field=record.education_field)]
    )
    return ParsedProfileV1(
        parser_version=PARSER_VERSION,
        total_experience_months=record.prior_experience_months,
        education=education,
    ).model_dump(mode="json")


def _employment_status(row: pd.Series, summary: ImportSummary) -> str:
    raw = _clean(_column(row, "attrition"))
    value = _boolean(raw)
    if raw is None:
        summary.noted("missing_attrition")
    elif value is None:
        summary.noted("invalid_attrition")
    return "exited" if value is True else "active" if value is False else "unknown"


def _source_employee(dataset: str, record_id: str, row: pd.Series,
                     summary: ImportSummary) -> SourceEmployee | None:
    record = _hiring_record(row, summary)
    if record == HistoricalHiringRecord():
        return None
    overtime = _boolean(_column(row, "overtime"))
    work_life = _number(_column(row, "work_life_balance"))
    years = _number(_column(row, "years_at_company"))
    return SourceEmployee(
        dataset=dataset,
        record_id=record_id,
        status=_employment_status(row, summary),
        tenure_months=None if years is None else round(years * 12),
        job_title=record.position,
        overtime=overtime,
        monthly_income=_number(_column(row, "monthly_income")),
        work_life_balance=None if work_life is None else int(work_life),
        hire_date=_date(_column(row, "hire_date")),
        exit_date=_date(_column(row, "exit_date")),
        exit_reason=_text(_column(row, "exit_reason")),
        survey_date=_date(_column(row, "survey_date")),
        hiring_record=record,
        profile_text=build_historical_profile_text(record),
    )


def read_source_file(path: Path, summary: ImportSummary) -> SourceFile:
    """Normalize one employee file; the result does not depend on any database."""
    dataset = path.name
    frame = _read(path)
    employees: list[SourceEmployee] = []
    unprofiled: list[str] = []
    seen: set[str] = set()
    for index, (_, row) in enumerate(frame.iterrows()):
        record_id = _source_id(row)
        if all(_clean(value) is None for value in row.tolist()):
            summary.skipped_for("empty_row")
            if record_id not in unprofiled:
                unprofiled.append(record_id)
            continue
        if record_id in seen:
            summary.rejected_for("duplicate_source_id")
            LOGGER.warning("Rejected source row %s/%s: duplicate source id", dataset, index + 1)
            continue
        seen.add(record_id)
        try:
            employee = _source_employee(dataset, record_id, row, summary)
        except (TypeError, ValueError, KeyError) as exc:
            summary.rejected_for("invalid_row")
            LOGGER.warning("Rejected source row %s/%s: %s", dataset, index + 1, type(exc).__name__)
            continue
        if employee is None:
            summary.rejected_for("no_profile_features")
            LOGGER.warning("Rejected source row %s/%s: no profile features", dataset, index + 1)
            unprofiled.append(record_id)
            continue
        employees.append(employee)
    return SourceFile(dataset=dataset, employees=tuple(employees), unprofiled_record_ids=tuple(unprofiled))


def _normalized_key(value: Any) -> str | None:
    value = _clean(value)
    return None if value is None else str(value).strip().lower()


def _find_employee(session: Session, tenant: Tenant, key: Any) -> Employee | None:
    normalized_key = _normalized_key(key)
    if normalized_key is None:
        return None
    employees = session.scalars(
        select(Employee).where(Employee.tenant_id == tenant.id)
    ).all()
    matches = [
        employee for employee in employees
        if _normalized_key(employee.source_record_id) == normalized_key
    ]
    return matches[0] if len(matches) == 1 else None


def _stable_uuid(kind: str, tenant_id: uuid.UUID, dataset: str, record_id: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}|{tenant_id}|{dataset}|{record_id}")


def source_employee_id(tenant_id: uuid.UUID, dataset: str, record_id: str) -> uuid.UUID:
    """The ``employees.id`` this importer gives a source row of a tenant."""
    return _stable_uuid("employee", tenant_id, dataset, record_id)


def _assign(target: Any, values: Mapping[str, Any]) -> bool:
    """Set only the attributes whose value differs; say whether anything changed.

    Writing an equal value would still mark the row as modified, and an
    up-to-date row must stay untouched.
    """
    changed = False
    for name, value in values.items():
        current = getattr(target, name)
        if isinstance(current, Decimal) and value is not None:
            current = float(current)
        if current != value:
            setattr(target, name, value)
            changed = True
    return changed


def _vector_is_stale(resume: Resume | None, profile_text: str, model_id: str) -> bool:
    """A stored vector is reused only if this text, template and model produced it."""
    return (
        resume is None
        or resume.embedding is None
        or resume.profile_text != profile_text
        or resume.profile_text_version != PROFILE_TEXT_VERSION
        or resume.embedding_model != model_id
    )


def _store_feedback(session: Session, tenant: Tenant, employee_id: uuid.UUID,
                    source: SourceEmployee) -> bool:
    if source.exit_reason is None and source.survey_date is None:
        return False
    feedback_id = _stable_uuid("feedback", tenant.id, source.dataset, source.record_id)
    feedback = session.get(ExitFeedback, feedback_id)
    created = feedback is None
    if feedback is None:
        feedback = ExitFeedback(id=feedback_id, employee_id=employee_id)
        session.add(feedback)
    changed = _assign(feedback, {
        "employee_id": employee_id,
        "exit_reason": source.exit_reason,
        "source_dataset": source.dataset,
        "source_record_id": source.record_id,
        "details": {
            "survey_date": source.survey_date.isoformat() if source.survey_date else None,
            "reason_missing": source.exit_reason is None,
        },
    })
    return created or changed


def _store_employees(session: Session, tenant: Tenant, path: Path, source: SourceFile,
                     embedding_service: EmbeddingService, summary: ImportSummary) -> None:
    identities = [
        (
            item,
            source_employee_id(tenant.id, source.dataset, item.record_id),
            _stable_uuid("resume", tenant.id, source.dataset, item.record_id),
        )
        for item in source.employees
    ]
    if not identities:
        return
    employees = {
        employee.id: employee
        for employee in session.scalars(
            select(Employee).where(Employee.id.in_([employee_id for _, employee_id, _ in identities]))
        )
    }
    resumes = {
        resume.id: resume
        for resume in session.scalars(
            select(Resume).where(Resume.id.in_([resume_id for _, _, resume_id in identities]))
        )
    }

    model_id = embedding_service.model_id
    stale = {
        resume_id
        for item, _, resume_id in identities
        if _vector_is_stale(resumes.get(resume_id), item.profile_text, model_id)
    }
    # The model is loaded only if some vector is missing or out of date.
    texts = list(dict.fromkeys(item.profile_text for item, _, resume_id in identities if resume_id in stale))
    vectors = dict(zip(texts, embedding_service.embed(texts), strict=True)) if texts else {}

    for item, employee_id, resume_id in identities:
        employee = employees.get(employee_id)
        resume = resumes.get(resume_id)
        created = employee is None or resume is None
        if employee is None:
            employee = Employee(id=employee_id, tenant_id=tenant.id)
            session.add(employee)
        changed = _assign(employee, {
            "status": item.status,
            "source_dataset": item.dataset,
            "source_record_id": item.record_id,
            "job_title": item.job_title,
            "overtime": item.overtime,
            "monthly_income": item.monthly_income,
            "work_life_balance": item.work_life_balance,
            "tenure_months": item.tenure_months,
            "hire_date": item.hire_date,
            "exit_date": item.exit_date,
        })

        if resume is None:
            resume = Resume(id=resume_id, employee_id=employee_id, source_uri=str(path.resolve()))
            session.add(resume)
        changed |= _assign(resume, {
            "employee_id": employee_id,
            "profile_text": item.profile_text,
            "parsed_skills": parsed_profile(item.hiring_record),
            "parser_version": PARSER_VERSION,
            "profile_text_version": PROFILE_TEXT_VERSION,
            "embedding_model": model_id,
        })
        if resume_id in stale:
            resume.embedding = list(vectors[item.profile_text])
            changed = True
        changed |= _store_feedback(session, tenant, employee_id, item)

        if created:
            summary.imported += 1
        elif changed:
            summary.updated += 1
        else:
            summary.skipped_for("already_imported")


def _retire_unprofiled(session: Session, tenant: Tenant, source: SourceFile,
                       summary: ImportSummary) -> None:
    """Empty the profile of rows that ``hr-seed-v1`` imported but that have no features.

    Such a resume still holds a v1 text with the target in it. The row is kept,
    because predictions may reference it, but it must stop looking like a
    profile: no text, no vector.
    """
    for record_id in source.unprofiled_record_ids:
        resume = session.get(Resume, _stable_uuid("resume", tenant.id, source.dataset, record_id))
        if resume is None:
            continue
        changed = _assign(resume, {
            "profile_text": None,
            "embedding_model": None,
            "profile_text_version": None,
            "parser_version": PARSER_VERSION,
        })
        if resume.parsed_skills is not None:
            # None would be stored as the JSON value null, not as SQL NULL.
            resume.parsed_skills = null()
            changed = True
        if resume.embedding is not None:
            # A loaded vector is an array and cannot be compared with None by `_assign`.
            resume.embedding = None
            changed = True
        if changed:
            summary.updated += 1
            summary.noted("legacy_profile_retired")


def _load_file(session: Session, tenant: Tenant, path: Path, embedding_service: EmbeddingService,
               summary: ImportSummary) -> None:
    dataset = path.name
    if path.suffix.lower() == ".xlsx":
        try:
            frame = _read(path)
        except ValueError as exc:
            summary.rejected_for(str(exc))
            LOGGER.warning("Rejected dataset %s: %s", dataset, exc)
            return
        _load_survey(session, tenant, dataset, frame, summary)
        return

    source = read_source_file(path, summary)
    _store_employees(session, tenant, path, source, embedding_service, summary)
    _retire_unprofiled(session, tenant, source, summary)
    session.commit()


def _load_survey(session: Session, tenant: Tenant, dataset: str,
                 frame: pd.DataFrame, summary: ImportSummary) -> None:
    for index, (_, row) in enumerate(frame.iterrows()):
        response_id = _source_id(row)
        employee_key = _column(row, "survey_employee_key")
        if employee_key is None:
            summary.rejected_for("missing_employee_key")
            LOGGER.warning("Rejected survey row %s/%s: missing employee key", dataset, index + 1)
            continue
        employee = _find_employee(session, tenant, employee_key)
        if employee is None:
            summary.rejected_for("employee_not_found")
            LOGGER.warning("Rejected survey row %s/%s: employee key not found", dataset, index + 1)
            continue
        feedback_id = _stable_uuid("feedback", tenant.id, dataset, response_id)
        if session.get(ExitFeedback, feedback_id) is not None:
            summary.skipped_for("already_imported")
            continue
        reason = _text(_column(row, "exit_reason"))
        survey_date = _date(_column(row, "survey_date"))
        feedback = ExitFeedback(
            id=feedback_id,
            employee_id=employee.id,
            exit_reason=reason,
            source_dataset=dataset,
            source_record_id=response_id,
            details={
                "survey_date": survey_date.isoformat() if survey_date else None,
                "reason_missing": reason is None,
            },
        )
        session.add(feedback)
        summary.imported += 1
    session.commit()


def seed_files(session: Session, tenant: Tenant, paths: list[Path],
               embedding_service: EmbeddingService) -> ImportSummary:
    """Bring the tenant's historical employees in line with the files."""
    summary = ImportSummary()
    for path in paths:
        _load_file(session, tenant, path, embedding_service, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--tenant-name", required=True)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--skip-embeddings", action="store_true")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    if args.skip_embeddings:
        raise SystemExit("--skip-embeddings is not supported: embeddings are required for Model 2")

    paths = [
        args.data_dir / "IBM HR Employee Attrition Data.csv",
        args.data_dir / "sample_hris_anonymized.csv",
        args.data_dir / "HR Employee Survey Responses_Dataset.xlsx",
    ]
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        parser.error("Missing input files: " + ", ".join(missing))

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    database_url = args.database_url.replace(
        "postgresql+asyncpg://", "postgresql+psycopg2://"
    )
    engine = create_engine(database_url)
    with Session(engine) as session:
        tenant = session.scalar(select(Tenant).where(Tenant.name == args.tenant_name))
        if tenant is None:
            tenant = Tenant(name=args.tenant_name)
            session.add(tenant)
            session.flush()
        summary = seed_files(session, tenant, paths, SentenceTransformerEmbeddingService.from_env())
    print(json.dumps(summary.report(), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
