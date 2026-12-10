"""Candidate and employee profiles."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedRoute, get_tenant_context
from app.api.v1.jobs import INGESTION_TAG
from app.api.v1.predictions import AUTH_ERROR_RESPONSES
from app.core.errors import NotFoundError
from app.db.models import Employee, Resume
from app.db.session import get_db
from app.schemas.employees import EMPLOYEE_PROFILE_EXAMPLES, EmployeeProfileResponse
from app.schemas.errors import ErrorResponse
from app.services.prediction_service import AuthorizedTenantContext
from app.services.resume_profiles import stored_profile

router = APIRouter(prefix="/employees", tags=[INGESTION_TAG], route_class=AuthenticatedRoute)


def to_employee_profile(employee: Employee, resume: Resume | None) -> EmployeeProfileResponse:
    """Build the public DTO; ``resume`` is the person's latest resume, if any."""
    return EmployeeProfileResponse(
        employee_id=employee.id,
        status=employee.status,
        processing_status=None if resume is None else resume.processing_status,
        profile=None if resume is None else stored_profile(resume),
        parser_version=None if resume is None else resume.parser_version,
        profile_text_version=None if resume is None else resume.profile_text_version,
        # The model is named only once it has produced a vector.
        embedding_model=None if resume is None or resume.embedding is None else resume.embedding_model,
        resume_created_at=None if resume is None else resume.created_at,
    )


@router.get(
    "/{employee_id}",
    response_model=EmployeeProfileResponse,
    summary="Read the normalised profile of a candidate or employee of the caller's tenant",
    response_description="The profile and the processing state of the latest resume.",
    responses={
        200: {"content": {"application/json": {"examples": EMPLOYEE_PROFILE_EXAMPLES}}},
        **AUTH_ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "NOT_FOUND: the person does not exist or belongs to another tenant.",
        },
        422: {
            "model": ErrorResponse,
            "description": "VALIDATION_ERROR: employee_id is not a UUID.",
        },
    },
)
async def get_employee(
    employee_id: uuid.UUID,
    tenant: AuthorizedTenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> EmployeeProfileResponse:
    """Return what the parser extracted from the resume; never the resume itself."""
    employee = await db.scalar(
        select(Employee).where(Employee.id == employee_id, Employee.tenant_id == tenant.tenant_id)
    )
    if employee is None:
        raise NotFoundError("Employee not found for the authorized tenant.")
    resume = await db.scalar(
        select(Resume)
        .where(Resume.employee_id == employee.id)
        .order_by(Resume.created_at.desc(), Resume.id.desc())
        .limit(1)
    )
    return to_employee_profile(employee, resume)
