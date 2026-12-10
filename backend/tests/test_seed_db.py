from __future__ import annotations

import math
import os
import uuid
from collections.abc import Iterator, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import Employee, ExitFeedback, Prediction, PredictionMatch, Resume, Tenant
from app.schemas.profile import ParsedProfileV1
from app.services.embedding_service import HashingEmbeddingService
from app.services.profile_text import (
    PROFILE_TEXT_VERSION,
    HistoricalHiringRecord,
    VacancyContext,
    build_candidate_profile_text,
)
from scripts import seed_db
from scripts.seed_db import ImportSummary, parsed_profile, read_source_file, seed_files

IBM_FILE = "IBM HR Employee Attrition Data.csv"
HRIS_FILE = "sample_hris_anonymized.csv"

# One row with the columns of the IBM file. Every value that must stay out of
# the profile text is a value that occurs nowhere else in the row.
IBM_ROW: dict[str, Any] = {
    "Age": 59,
    "Attrition": "Yes",
    "BusinessTravel": "Travel_Frequently",
    "DailyRate": 1102,
    "Department": "Sales",
    "DistanceFromHome": 27,
    "Education": 2,
    "EducationField": "Life Sciences",
    "EmployeeCount": 1,
    "EmployeeNumber": 7001,
    "EnvironmentSatisfaction": 3,
    "Gender": "Female",
    "HourlyRate": 94,
    "JobInvolvement": 3,
    "JobLevel": 5,
    "JobRole": "Sales Executive",
    "JobSatisfaction": 4,
    "MaritalStatus": "Single",
    "MonthlyIncome": 5993,
    "MonthlyRate": 19479,
    "NumCompaniesWorked": 8,
    "Over18": "Y",
    "OverTime": "Yes",
    "PercentSalaryHike": 11,
    "PerformanceRating": 3,
    "RelationshipSatisfaction": 1,
    "StandardHours": 80,
    "StockOptionLevel": 0,
    "TotalWorkingYears": 10,
    "TrainingTimesLastYear": 6,
    "WorkLifeBalance": 1,
    "YearsAtCompany": 6,
    "YearsInCurrentRole": 4,
    "YearsSinceLastPromotion": 0,
    "YearsWithCurrManager": 5,
}
IBM_TEXT = "Position: Sales Executive\nDepartment: Sales\nExperience: 4 years\nEducation: vocational, Life Sciences"

# The columns that feed the profile text; a change in any other column must not change it.
IBM_PROFILE_COLUMNS = {
    "JobRole",
    "Department",
    "Education",
    "EducationField",
    "TotalWorkingYears",
    "YearsAtCompany",
    "EmployeeNumber",
}

HRIS_ROW: dict[str, Any] = {
    "Employee_ID": "EMP_001",
    "Department_Category": "Frontline_Program,",
    "Business_Title": "Case_Worker",
    "Tenure_Years": 1.2,
    "Engagement_Score": 0.55,
    "Attrition_Risk_Score": 0.82,
    "Risk_Category": "High Risk",
    "Attrited": 1.0,
}


def _write_csv(directory: Path, name: str, rows: Sequence[dict[str, Any]]) -> Path:
    path = directory / name
    pd.DataFrame(list(rows)).to_csv(path, index=False)
    return path


def _read_rows(tmp_path: Path, rows: Sequence[dict[str, Any]], name: str = IBM_FILE):
    summary = ImportSummary()
    return read_source_file(_write_csv(tmp_path, name, rows), summary), summary


def test_ibm_row_becomes_a_profile_of_hiring_time_features_only(tmp_path: Path) -> None:
    source, summary = _read_rows(tmp_path, [IBM_ROW])

    (employee,) = source.employees
    assert employee.profile_text == IBM_TEXT
    assert employee.hiring_record == HistoricalHiringRecord(
        position="Sales Executive",
        department="Sales",
        prior_experience_months=48,
        education_level="vocational",
        education_field="Life Sciences",
    )
    # The outcome and the person's own conditions go to the employee columns only.
    assert (employee.status, employee.tenure_months) == ("exited", 72)
    assert (employee.overtime, employee.monthly_income, employee.work_life_balance) == (True, 5993.0, 1)
    assert employee.record_id == "7001"
    assert summary.report()["rejected"] == 0


@pytest.mark.parametrize("column", sorted(set(IBM_ROW) - IBM_PROFILE_COLUMNS))
def test_ibm_column_outside_the_template_cannot_change_the_text(tmp_path: Path, column: str) -> None:
    value = IBM_ROW[column]
    changed = dict(IBM_ROW)
    changed[column] = value + 1 if isinstance(value, int) else {"Yes": "No", "Y": "N"}.get(value, "Changed")

    source, _ = _read_rows(tmp_path, [changed])

    assert source.employees[0].profile_text == IBM_TEXT


def test_tenure_does_not_reach_the_text(tmp_path: Path) -> None:
    longer = dict(IBM_ROW, YearsAtCompany=30, TotalWorkingYears=34)

    source, _ = _read_rows(tmp_path, [IBM_ROW, dict(longer, EmployeeNumber=7002)])

    first, second = source.employees
    assert (first.tenure_months, second.tenure_months) == (72, 360)
    assert first.profile_text == second.profile_text == IBM_TEXT


def test_hris_row_uses_title_and_department_and_reads_the_numeric_exit_flag(tmp_path: Path) -> None:
    stayed = dict(HRIS_ROW, Employee_ID="EMP_002", Business_Title="Manager", Attrited=0.0, Tenure_Years=3.5)

    source, summary = _read_rows(tmp_path, [HRIS_ROW, stayed], name=HRIS_FILE)

    left, active = source.employees
    assert left.profile_text == "Position: Case Worker\nDepartment: Frontline Program"
    assert (left.status, left.tenure_months, left.job_title) == ("exited", 14, "Case Worker")
    assert active.profile_text == "Position: Manager\nDepartment: Frontline Program"
    assert (active.status, active.tenure_months) == ("active", 42)
    assert summary.report()["normalization_reasons"] == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Yes", True), ("no", False), ("TRUE", True), (1.0, True), (0.0, False), ("1", True), (0, False),
     (2, None), ("maybe", None), (None, None), (float("nan"), None)],
)
def test_exit_flag_values(value: Any, expected: bool | None) -> None:
    assert seed_db._boolean(value) is expected


def test_blank_rows_are_skipped_and_reported(tmp_path: Path) -> None:
    blank = {column: None for column in HRIS_ROW}

    source, summary = _read_rows(tmp_path, [HRIS_ROW, blank, blank, blank], name=HRIS_FILE)

    assert len(source.employees) == 1
    assert len(source.unprofiled_record_ids) == 1
    assert summary.report()["skipped"] == 3
    assert summary.report()["skip_reasons"] == {"empty_row": 3}


def test_row_without_hiring_time_features_is_rejected(tmp_path: Path) -> None:
    featureless = {"EmployeeNumber": 7003, "Attrition": "Yes", "YearsAtCompany": 2, "MonthlyIncome": 4000}

    source, summary = _read_rows(tmp_path, [IBM_ROW, featureless])

    assert [employee.record_id for employee in source.employees] == ["7001"]
    assert source.unprofiled_record_ids == ("7003",)
    assert summary.report()["rejection_reasons"] == {"no_profile_features": 1}


def test_repeated_source_id_is_rejected(tmp_path: Path) -> None:
    source, summary = _read_rows(tmp_path, [IBM_ROW, dict(IBM_ROW, JobRole="Manager")])

    assert [employee.job_title for employee in source.employees] == ["Sales Executive"]
    assert summary.report()["rejection_reasons"] == {"duplicate_source_id": 1}


@pytest.mark.parametrize(
    ("changes", "expected_line", "expected_note"),
    [
        ({"Education": 1}, "Education: secondary, Life Sciences", None),
        ({"Education": 3}, "Education: bachelor, Life Sciences", None),
        ({"Education": 4}, "Education: master, Life Sciences", None),
        ({"Education": 5}, "Education: doctorate, Life Sciences", None),
        ({"Education": "Master"}, "Education: master, Life Sciences", None),
        ({"EducationField": "Other"}, "Education: vocational", None),
        ({"EducationField": "Technical_Degree"}, "Education: vocational, Technical Degree", None),
        ({"Education": None}, "Education: Life Sciences", None),
        ({"Education": 9}, "Education: Life Sciences", "unknown_education_level"),
        ({"Education": None, "EducationField": None}, None, None),
    ],
)
def test_education_mapping(tmp_path: Path, changes, expected_line, expected_note) -> None:
    source, summary = _read_rows(tmp_path, [dict(IBM_ROW, **changes)])

    lines = [line for line in source.employees[0].profile_text.splitlines() if line.startswith("Education")]
    assert lines == ([] if expected_line is None else [expected_line])
    assert summary.report()["normalization_reasons"] == ({} if expected_note is None else {expected_note: 1})


@pytest.mark.parametrize(
    ("total_years", "company_years", "expected_line", "expected_note"),
    [
        (10, 6, "Experience: 4 years", None),
        (6, 6, "Experience: less than 1 year", None),
        (7, 6, "Experience: 1 year", None),
        (None, 6, None, None),
        (5, 6, None, "inconsistent_experience"),
    ],
)
def test_experience_is_the_time_worked_before_joining(
    tmp_path: Path, total_years, company_years, expected_line, expected_note
) -> None:
    row = dict(IBM_ROW, TotalWorkingYears=total_years, YearsAtCompany=company_years)

    source, summary = _read_rows(tmp_path, [row])

    lines = [line for line in source.employees[0].profile_text.splitlines() if line.startswith("Experience")]
    assert lines == ([] if expected_line is None else [expected_line])
    assert summary.report()["normalization_reasons"] == ({} if expected_note is None else {expected_note: 1})


def test_stored_profile_is_a_parsed_profile_v1_that_renders_to_the_same_text(tmp_path: Path) -> None:
    source, _ = _read_rows(tmp_path, [IBM_ROW])
    employee = source.employees[0]

    stored = parsed_profile(employee.hiring_record)
    profile = ParsedProfileV1.model_validate(stored)

    assert stored["schema_version"] == "parsed-profile-v1"
    assert stored["parser_version"] == "hr-seed-v2"
    assert (profile.hard_skills, profile.soft_skills, profile.roles, profile.headline) == ([], [], [], None)
    # Feature-space alignment: a candidate with the same facts, considered for
    # the same position, gets exactly the text of the historical employee.
    vacancy = VacancyContext(title="Sales Executive", department="Sales", description="Overtime is paid.")
    assert build_candidate_profile_text(profile, vacancy) == employee.profile_text


# --- PostgreSQL -----------------------------------------------------------


class RecordingEmbeddingService:
    """The test embedding service, remembering what it was asked to embed."""

    def __init__(self, model_id: str = "test/hashing-bag-of-words@1") -> None:
        self._inner = HashingEmbeddingService(model_id=model_id)
        self.calls: list[list[str]] = []

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def dimension(self) -> int:
        return self._inner.dimension

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return self._inner.embed(texts)


@pytest.fixture
def seed_session() -> Iterator[Session]:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_engine(make_url(database_url).set(drivername="postgresql+psycopg2"))
    try:
        connection = engine.connect()
    except (OSError, SQLAlchemyError) as exc:
        engine.dispose()
        pytest.skip(f"test database is unavailable: {exc}")

    # The seed commits; inside this outer transaction a commit only releases a savepoint.
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture
def tenant(seed_session: Session) -> Tenant:
    tenant = Tenant(name=f"seed-test-{uuid.uuid4()}")
    seed_session.add(tenant)
    seed_session.flush()
    return tenant


@pytest.fixture
def source_files(tmp_path: Path) -> list[Path]:
    blank = {column: None for column in HRIS_ROW}
    return [
        _write_csv(
            tmp_path,
            IBM_FILE,
            [
                IBM_ROW,
                dict(IBM_ROW, EmployeeNumber=7002, Attrition="No", JobRole="Research Scientist",
                     Department="Research & Development", YearsAtCompany=1, TotalWorkingYears=1),
                # The same hiring-time facts as the first row, another outcome.
                dict(IBM_ROW, EmployeeNumber=7003, YearsAtCompany=0, TotalWorkingYears=4, MonthlyIncome=2090),
            ],
        ),
        _write_csv(
            tmp_path,
            HRIS_FILE,
            [HRIS_ROW, dict(HRIS_ROW, Employee_ID="EMP_002", Business_Title="Manager", Attrited=0.0), blank, blank],
        ),
    ]


def _physical_rows(session: Session, table: str, tenant: Tenant) -> dict[str, tuple[str, str]]:
    """Row identity -> (physical location, content).

    PostgreSQL writes a new row version on every UPDATE, even one that sets
    equal values, so an unchanged ``ctid`` proves the row was not written.
    """
    session.flush()
    scope = {
        "employees": "t.tenant_id = :tenant",
        "resumes": "t.employee_id IN (SELECT id FROM employees WHERE tenant_id = :tenant)",
        "exit_feedbacks": "t.employee_id IN (SELECT id FROM employees WHERE tenant_id = :tenant)",
        "predictions": "t.employee_id IN (SELECT id FROM employees WHERE tenant_id = :tenant)",
        "prediction_matches": (
            "t.prediction_id IN (SELECT p.id FROM predictions p JOIN employees e ON e.id = p.employee_id "
            "WHERE e.tenant_id = :tenant)"
        ),
    }[table]
    rows = session.execute(
        text(f"SELECT t.id::text, t.ctid::text, t::text FROM {table} t WHERE {scope}"),
        {"tenant": tenant.id},
    )
    return {row[0]: (row[1], row[2]) for row in rows}


def _resumes(session: Session, tenant: Tenant) -> dict[str, tuple[Employee, Resume]]:
    rows = session.execute(
        select(Employee, Resume)
        .join(Resume, Resume.employee_id == Employee.id)
        .where(Employee.tenant_id == tenant.id)
        .execution_options(populate_existing=True)
    )
    return {employee.source_record_id: (employee, resume) for employee, resume in rows}


def test_seed_imports_profiles_with_versions_and_vectors(seed_session, tenant, source_files) -> None:
    service = RecordingEmbeddingService()

    summary = seed_files(seed_session, tenant, source_files, service)

    assert summary.report() == {
        "imported": 5,
        "updated": 0,
        "skipped": 2,
        "rejected": 0,
        "skip_reasons": {"empty_row": 2},
        "rejection_reasons": {},
        "normalization_reasons": {},
    }
    stored = _resumes(seed_session, tenant)
    assert sorted(stored) == ["7001", "7002", "7003", "EMP_001", "EMP_002"]
    for employee, resume in stored.values():
        assert resume.parser_version == "hr-seed-v2"
        assert resume.profile_text_version == PROFILE_TEXT_VERSION
        assert resume.embedding_model == service.model_id
        assert len(resume.embedding) == 384
        assert math.isclose(math.sqrt(sum(float(value) ** 2 for value in resume.embedding)), 1.0, abs_tol=1e-6)
        assert ParsedProfileV1.model_validate(resume.parsed_skills).parser_version == "hr-seed-v2"
        assert resume.profile_text.startswith(f"Position: {employee.job_title}\n")

    employee, resume = stored["7001"]
    assert resume.profile_text == IBM_TEXT
    assert (employee.status, employee.tenure_months, employee.job_title) == ("exited", 72, "Sales Executive")
    assert (employee.overtime, employee.monthly_income, employee.work_life_balance) == (True, Decimal("5993.00"), 1)
    assert stored["EMP_001"][0].status == "exited"
    assert stored["EMP_002"][0].status == "active"
    # Two people with the same hiring-time facts share one text and one vector, embedded once.
    assert stored["7003"][1].profile_text == IBM_TEXT
    assert list(stored["7003"][1].embedding) == list(resume.embedding)
    assert sorted(len(call) for call in service.calls) == [2, 2]
    assert seed_session.scalar(
        select(ExitFeedback.id).join(Employee).where(Employee.tenant_id == tenant.id)
    ) is None


def test_second_run_writes_nothing_and_does_not_embed(seed_session, tenant, source_files) -> None:
    seed_files(seed_session, tenant, source_files, RecordingEmbeddingService())
    employees = _physical_rows(seed_session, "employees", tenant)
    resumes = _physical_rows(seed_session, "resumes", tenant)
    service = RecordingEmbeddingService()

    summary = seed_files(seed_session, tenant, source_files, service)

    assert summary.report() == {
        "imported": 0,
        "updated": 0,
        "skipped": 7,
        "rejected": 0,
        "skip_reasons": {"already_imported": 5, "empty_row": 2},
        "rejection_reasons": {},
        "normalization_reasons": {},
    }
    assert service.calls == []
    assert _physical_rows(seed_session, "employees", tenant) == employees
    assert _physical_rows(seed_session, "resumes", tenant) == resumes
    assert len(employees) == len(resumes) == 5


def _seed_as_v1(session: Session, tenant: Tenant, source_files: list[Path]) -> None:
    """Store the rows the way ``hr-seed-v1`` did: the target in the text, no template version."""
    vector = HashingEmbeddingService().embed(["legacy"])[0]
    for path in source_files:
        source = read_source_file(path, ImportSummary())
        for item in source.employees:
            employee_id = seed_db._stable_uuid("employee", tenant.id, source.dataset, item.record_id)
            session.add(
                Employee(
                    id=employee_id,
                    tenant_id=tenant.id,
                    status="unknown",
                    source_dataset=source.dataset,
                    source_record_id=item.record_id,
                    job_title="legacy title",
                    tenure_months=item.tenure_months,
                )
            )
            session.add(
                Resume(
                    id=seed_db._stable_uuid("resume", tenant.id, source.dataset, item.record_id),
                    employee_id=employee_id,
                    parsed_skills={"job_title": "legacy title", "tenure_months": item.tenure_months},
                    profile_text=(
                        f"Job title: legacy title; Tenure: {item.tenure_months} months; Overtime: yes; "
                        "Monthly income: 5993.0; Work-life balance: 1"
                    ),
                    embedding=vector,
                    source_uri="legacy",
                    parser_version="hr-seed-v1",
                    embedding_model="legacy-model@1",
                )
            )
        for record_id in source.unprofiled_record_ids:
            # hr-seed-v1 collapsed all blank rows into one employee with a profile.
            employee_id = seed_db._stable_uuid("employee", tenant.id, source.dataset, record_id)
            session.add(Employee(id=employee_id, tenant_id=tenant.id, status="unknown",
                                 source_dataset=source.dataset, source_record_id=record_id))
            session.add(
                Resume(
                    id=seed_db._stable_uuid("resume", tenant.id, source.dataset, record_id),
                    employee_id=employee_id,
                    parsed_skills={"job_title": None},
                    profile_text="Job title: unknown; Tenure: unknown months; Overtime: unknown",
                    embedding=vector,
                    parser_version="hr-seed-v1",
                    embedding_model="legacy-model@1",
                )
            )
    session.flush()


def test_run_over_v1_data_updates_resumes_in_place_and_leaves_predictions_alone(
    seed_session, tenant, source_files
) -> None:
    _seed_as_v1(seed_session, tenant, source_files)
    before = _resumes(seed_session, tenant)
    resume_ids = {record: resume.id for record, (_, resume) in before.items()}
    employee_ids = {record: employee.id for record, (employee, _) in before.items()}
    assert len(before) == 6

    candidate, candidate_resume = before["7002"]
    prediction = Prediction(
        id=uuid.uuid4(),
        employee_id=candidate.id,
        resume_id=candidate_resume.id,
        predicted_tenure=Decimal("19.50"),
        risk_score=Decimal("0.4167"),
        confidence=Decimal("0.3333"),
        likely_reason="relocation",
        evidence={"schema_version": "prediction-evidence-v1", "status": "completed", "neighbors": []},
        model_version="weighted-neighbors-v1",
    )
    seed_session.add(prediction)
    seed_session.flush()
    seed_session.add(
        PredictionMatch(
            id=uuid.uuid4(),
            prediction_id=prediction.id,
            matched_employee_id=before["7001"][0].id,
            similarity=Decimal("0.9000"),
            matched_exit_reason="relocation",
        )
    )
    predictions = _physical_rows(seed_session, "predictions", tenant)
    matches = _physical_rows(seed_session, "prediction_matches", tenant)
    assert (len(predictions), len(matches)) == (1, 1)
    service = RecordingEmbeddingService()

    summary = seed_files(seed_session, tenant, source_files, service)

    assert summary.report() == {
        "imported": 0,
        "updated": 6,
        "skipped": 2,
        "rejected": 0,
        "skip_reasons": {"empty_row": 2},
        "rejection_reasons": {},
        "normalization_reasons": {"legacy_profile_retired": 1},
    }
    after = _resumes(seed_session, tenant)
    assert {record: resume.id for record, (_, resume) in after.items()} == resume_ids
    assert {record: employee.id for record, (employee, _) in after.items()} == employee_ids
    retired = [record for record, (_, resume) in after.items() if resume.profile_text is None]
    assert len(retired) == 1
    assert seed_session.execute(
        text(
            "SELECT count(*) FROM resumes WHERE id = :id AND parsed_skills IS NULL AND embedding IS NULL "
            "AND profile_text IS NULL"
        ),
        {"id": after[retired[0]][1].id},
    ).scalar_one() == 1
    for record, (employee, resume) in after.items():
        assert resume.parser_version == "hr-seed-v2"
        if record in retired:
            # The blank-row profile of v1 keeps its row, but is no longer a profile.
            assert (resume.embedding, resume.embedding_model, resume.profile_text_version) == (None, None, None)
            assert resume.parsed_skills is None
            continue
        assert resume.profile_text_version == PROFILE_TEXT_VERSION
        assert resume.embedding_model == service.model_id
        assert "Tenure" not in resume.profile_text and "income" not in resume.profile_text
        assert resume.source_uri == "legacy"
        assert employee.job_title != "legacy title"
        assert employee.status in {"exited", "active"}
    assert after["7001"][1].profile_text == IBM_TEXT

    assert _physical_rows(seed_session, "predictions", tenant) == predictions
    assert _physical_rows(seed_session, "prediction_matches", tenant) == matches

    again = seed_files(seed_session, tenant, source_files, RecordingEmbeddingService())
    assert (again.imported, again.updated) == (0, 0)


def test_only_a_changed_profile_is_embedded_again(seed_session, tenant, source_files, tmp_path) -> None:
    seed_files(seed_session, tenant, source_files, RecordingEmbeddingService())
    resumes = _physical_rows(seed_session, "resumes", tenant)
    rows = pd.read_csv(source_files[0])
    rows.loc[rows["EmployeeNumber"] == 7002, "JobRole"] = "Research Director"
    rows.to_csv(source_files[0], index=False)
    service = RecordingEmbeddingService()

    summary = seed_files(seed_session, tenant, source_files, service)

    assert (summary.imported, summary.updated) == (0, 1)
    assert service.calls == [
        ["Position: Research Director\nDepartment: Research & Development\nExperience: less than 1 year\n"
         "Education: vocational, Life Sciences"]
    ]
    changed = {
        key for key, value in _physical_rows(seed_session, "resumes", tenant).items() if resumes[key] != value
    }
    assert changed == {str(_resumes(seed_session, tenant)["7002"][1].id)}


def test_another_embedding_model_replaces_every_vector(seed_session, tenant, source_files) -> None:
    seed_files(seed_session, tenant, source_files, RecordingEmbeddingService())
    other = RecordingEmbeddingService(model_id="test/another-model@2")

    summary = seed_files(seed_session, tenant, source_files, other)

    assert (summary.imported, summary.updated) == (0, 5)
    assert {resume.embedding_model for _, resume in _resumes(seed_session, tenant).values()} == {
        "test/another-model@2"
    }
    assert sorted(len(call) for call in other.calls) == [2, 2]


def test_tenants_do_not_share_rows(seed_session, tenant, source_files) -> None:
    other_tenant = Tenant(name=f"seed-test-{uuid.uuid4()}")
    seed_session.add(other_tenant)
    seed_session.flush()
    seed_files(seed_session, tenant, source_files, RecordingEmbeddingService())
    rows = _physical_rows(seed_session, "resumes", tenant)

    summary = seed_files(seed_session, other_tenant, source_files, RecordingEmbeddingService())

    assert summary.imported == 5
    assert _physical_rows(seed_session, "resumes", tenant) == rows
    assert not set(rows) & set(_physical_rows(seed_session, "resumes", other_tenant))
