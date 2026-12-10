import uuid
from datetime import date, datetime
from typing import Any, List, Optional, get_args

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.domain.statuses import EmployeeStatus, JobStatus, ResumeProcessingStatus, UserRole


class Base(DeclarativeBase):
    """Базовий клас для всіх моделей SQLAlchemy"""
    pass


def _one_of(column: str, allowed: Any) -> str:
    """SQL condition that restricts ``column`` to the values of a Literal type."""
    values = ", ".join(f"'{value}'" for value in get_args(allowed))
    return f"{column} IN ({values})"

class Tenant(Base):
    __tablename__ = 'tenants'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Зв'язки
    employees: Mapped[List["Employee"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")


class User(Base):
    """A person of a tenant. Authentication itself is outside this table."""

    __tablename__ = 'users'
    __table_args__ = (
        CheckConstraint(_one_of("role", UserRole), name="ck_users_role"),
        # One account per address, whatever its letter case.
        Index("uq_users_email", text("lower(email)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('tenants.id'), nullable=False, index=True)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Vacancy(Base):
    """The position a candidate is evaluated for; it gives the profile its job context."""

    __tablename__ = 'vacancies'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('tenants.id'), nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Employee(Base):
    __tablename__ = 'employees'
    __table_args__ = (
        CheckConstraint(_one_of("status", EmployeeStatus), name="ck_employees_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('tenants.id'), nullable=False, index=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    hire_date: Mapped[Optional[date]] = mapped_column(Date)
    exit_date: Mapped[Optional[date]] = mapped_column(Date)
    source_dataset: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_id: Mapped[str] = mapped_column(Text, nullable=False)
    job_title: Mapped[Optional[str]] = mapped_column(Text)
    overtime: Mapped[Optional[bool]] = mapped_column()
    monthly_income: Mapped[Optional[float]] = mapped_column(Numeric)
    work_life_balance: Mapped[Optional[int]] = mapped_column()
    tenure_months: Mapped[Optional[int]] = mapped_column()

    # Зв'язки
    tenant: Mapped["Tenant"] = relationship(back_populates="employees")
    resumes: Mapped[List["Resume"]] = relationship(back_populates="employee", cascade="all, delete-orphan")
    feedbacks: Mapped[List["ExitFeedback"]] = relationship(back_populates="employee", cascade="all, delete-orphan")
    predictions: Mapped[List["Prediction"]] = relationship(back_populates="employee", cascade="all, delete-orphan")

    # Зв'язок для випадків, коли цей працівник виступає як історичний збіг (matched_employee)
    matched_in_predictions: Mapped[List["PredictionMatch"]] = relationship(back_populates="matched_employee")


class Resume(Base):
    __tablename__ = 'resumes'
    __table_args__ = (
        CheckConstraint(
            _one_of("processing_status", ResumeProcessingStatus),
            name="ck_resumes_processing_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('employees.id'), nullable=False, index=True)
    parsed_skills: Mapped[Optional[dict]] = mapped_column(JSONB)
    profile_text: Mapped[Optional[str]] = mapped_column(Text)

    # Розмірність 384 відповідає моделі all-MiniLM-L6-v2 з ваших налаштувань
    embedding: Mapped[Optional[Any]] = mapped_column(Vector(384))

    source_uri: Mapped[Optional[str]] = mapped_column(Text)
    parser_version: Mapped[Optional[str]] = mapped_column(Text)
    embedding_model: Mapped[Optional[str]] = mapped_column(Text)
    # Template version of profile_text that the embedding was built from (e.g. profile-text-v2)
    profile_text_version: Mapped[Optional[str]] = mapped_column(Text)

    # An imported historical profile is complete when it is inserted, hence the
    # default; an uploaded resume starts as `pending`.
    processing_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="completed")
    # The uploaded file. The original stays in file storage under `storage_key`
    # and is never returned by the API; its name is not stored at all.
    mime_type: Mapped[Optional[str]] = mapped_column(Text)
    file_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    storage_key: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Зв'язки
    employee: Mapped["Employee"] = relationship(back_populates="resumes")
    predictions: Mapped[List["Prediction"]] = relationship(back_populates="resume")


class ExitFeedback(Base):
    __tablename__ = 'exit_feedbacks'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('employees.id'), nullable=False, index=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(Text)
    details: Mapped[Optional[dict]] = mapped_column(JSONB)
    source_dataset: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_id: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Зв'язки
    employee: Mapped["Employee"] = relationship(back_populates="feedbacks")


class Prediction(Base):
    __tablename__ = 'predictions'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('employees.id'), nullable=False)
    resume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('resumes.id'), nullable=False)
    # NULL only for predictions made before vacancies were stored.
    vacancy_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('vacancies.id'), index=True)
    predicted_tenure: Mapped[Optional[float]] = mapped_column(Numeric(10, 2))
    risk_score: Mapped[Optional[float]] = mapped_column(Numeric(6, 4))
    confidence: Mapped[Optional[float]] = mapped_column(Numeric(6, 4))
    likely_reason: Mapped[Optional[str]] = mapped_column(Text)
    evidence: Mapped[Optional[dict]] = mapped_column(JSONB)
    model_version: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Зв'язки
    employee: Mapped["Employee"] = relationship(back_populates="predictions")
    resume: Mapped["Resume"] = relationship(back_populates="predictions")
    matches: Mapped[List["PredictionMatch"]] = relationship(back_populates="prediction", cascade="all, delete-orphan")


class PredictionMatch(Base):
    __tablename__ = 'prediction_matches'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    prediction_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('predictions.id'), nullable=False)
    matched_employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('employees.id'), nullable=False)
    similarity: Mapped[Optional[float]] = mapped_column(Numeric(6, 4))
    matched_exit_reason: Mapped[Optional[str]] = mapped_column(Text)

    # Зв'язки
    prediction: Mapped["Prediction"] = relationship(back_populates="matches")
    matched_employee: Mapped["Employee"] = relationship(back_populates="matched_in_predictions")


class Job(Base):
    """One unit of background work; the table is also the queue the worker reads."""

    __tablename__ = 'jobs'
    __table_args__ = (
        CheckConstraint(_one_of("status", JobStatus), name="ck_jobs_status"),
        CheckConstraint("attempts >= 0", name="ck_jobs_attempts"),
        # NULL keys never collide, so requests without a key are not limited.
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_jobs_tenant_idempotency_key"),
        Index("ix_jobs_status_available_at", "status", "available_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('tenants.id'), nullable=False, index=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    # Number of times a worker has started the job.
    attempts: Mapped[int] = mapped_column(nullable=False, server_default="0")
    # Machine-readable reason of the last failure; never free text.
    error_code: Mapped[Optional[str]] = mapped_column(Text)
    idempotency_key: Mapped[Optional[str]] = mapped_column(Text)
    resume_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('resumes.id'), index=True)
    vacancy_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('vacancies.id'))
    prediction_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('predictions.id'))
    # Id of the HTTP request that created the job, to join API and worker logs.
    request_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    # A queued job may be taken from this moment (retries are delayed).
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # While processing: the moment after which another worker may take over.
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    resume: Mapped[Optional["Resume"]] = relationship()
    prediction: Mapped[Optional["Prediction"]] = relationship()
