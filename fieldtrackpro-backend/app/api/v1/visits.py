"""
Visits router — /api/v1/visits
"""
from __future__ import annotations

from datetime import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps.auth import CurrentUser, require_role
from app.database import get_async_session
from app.exceptions.custom import BaseAPIException
from app.models.user import Role
from app.models.visit import VisitStatus, VisitType
from app.schemas.geo import GeoVerificationLogRead
from app.schemas.visit import (
    PresenceConfirmationCreate,
    PresenceConfirmationRead,
    PresenceConfirmationResult,
    AdHocVisitCreate,
    BulkVisitCreate,
    CheckInRequest,
    CheckOutRequest,
    VisitCreate,
    VisitRead,
    VisitRequiredFormUpdate,
    VisitStatusUpdate,
)
from sqlalchemy import select
from app.models.customer_requirement import CustomerRequirement
from app.schemas.customer_requirement import CustomerRequirementCreate, CustomerRequirementRead
from app.services import customer_requirement_service, visit_service

router = APIRouter(prefix="/visits", tags=["visits"])

DbSession = Annotated[AsyncSession, Depends(get_async_session)]
AdminOnly = Depends(require_role(Role.ADMIN))
AnyAuth = Depends(require_role(Role.ADMIN, Role.EMPLOYEE))


@router.post("", response_model=VisitRead, status_code=201, dependencies=[AdminOnly])
async def create_visit(
    data: VisitCreate,
    current_user: CurrentUser,
    session: DbSession,
):
    """Admin: schedule a new visit."""
    return await visit_service.create_visit(data, current_user.id, session)


@router.post("/ad-hoc", response_model=VisitRead, status_code=201, dependencies=[AnyAuth])
async def create_adhoc_visit(
    data: AdHocVisitCreate,
    current_user: CurrentUser,
    session: DbSession,
):
    """Employee / Admin: Initiate an off-beat / ad-hoc visit with reason."""
    return await visit_service.create_adhoc_visit(data, current_user, session)


@router.get("", response_model=list[VisitRead], dependencies=[AnyAuth])
async def list_visits(
    response: Response,
    current_user: CurrentUser,
    session: DbSession,
    search: str | None = Query(default=None, description="Search by customer name, code, ID, employee name, or visit ID"),
    status: list[VisitStatus] | None = Query(default=None, description="Filter by one or multiple statuses"),
    visit_type: str | None = Query(default=None, description="Filter by PLANNED or AD_HOC (ADHOC accepted as alias)"),
    outside_assignment: bool | None = Query(
        default=None,
        description="ADMIN only: true = ad-hoc visits to outlets outside the employee's assignment; false = the rest",
    ),
    employee_id: uuid.UUID | None = Query(default=None),
    territory_id: uuid.UUID | None = Query(default=None, description="Zone / Territory"),
    area_id: uuid.UUID | None = Query(default=None),
    from_date: datetime | None = Query(default=None, description="Scheduled on or after"),
    to_date: datetime | None = Query(default=None, description="Scheduled on or before"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc|recent|updated_desc|ASC|DESC|RECENT|UPDATED_DESC)$"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, le=200),
):
    """
    List visits with real database-level search, filtering, and deterministic sorting.

    FT-002: results are scoped to the caller. An EMPLOYEE receives only their
    own visits; an ADMIN receives all and may filter by `employee_id`.
    Returns X-Total-Count header for scalable server-side pagination.
    """
    vt: VisitType | None = None
    if visit_type:
        key = visit_type.strip().upper().replace("-", "_")
        if key == "ADHOC":
            key = "AD_HOC"
        try:
            vt = VisitType(key)
        except ValueError:
            raise BaseAPIException(
                status_code=422, detail="visit_type must be PLANNED or AD_HOC", error_code="VALIDATION_ERROR"
            )
    visits, total_count = await visit_service.list_visits(
        session=session,
        current_user=current_user,
        employee_id=employee_id,
        status=status,
        territory_id=territory_id,
        area_id=area_id,
        from_date=from_date,
        to_date=to_date,
        search=search,
        sort_order=sort_order,
        visit_type=vt,
        outside_assignment=outside_assignment,
        skip=skip,
        limit=limit,
    )
    response.headers["X-Total-Count"] = str(total_count)
    return visits


@router.get("/adhoc-review", response_model=list[VisitRead], dependencies=[AdminOnly])
async def adhoc_review(
    response: Response,
    session: DbSession,
    outside_assignment: bool | None = Query(default=None, description="Only outside-assignment (true) / in-scope (false)"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
):
    """
    ADMIN only: ad-hoc visits, newest first, for review. Each item is a VisitRead
    (employee_name, customer_name/outlet code, adhoc_reason, adhoc_notes) plus
    is_adhoc / outside_assignment / review_label. Total in X-Total-Count.
    """
    visits, total = await visit_service.list_adhoc_review(
        session, outside_assignment=outside_assignment, skip=skip, limit=limit
    )
    response.headers["X-Total-Count"] = str(total)
    return visits


@router.get("/me/today", response_model=list[VisitRead])
async def my_today_visits(
    response: Response,
    current_user: CurrentUser,
    session: DbSession,
    search: str | None = Query(default=None, description="Search by customer name, code, etc."),
    status: list[VisitStatus] | None = Query(default=None, description="Filter by status"),
    visit_type: VisitType | None = Query(default=None, description="Filter by PLANNED or AD_HOC"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, le=200),
):
    """Employee: get today's visits assigned to me with real server-side search, filtering and pagination."""
    visits, total_count = await visit_service.get_my_today_visits(
        current_user=current_user,
        session=session,
        status=status,
        search=search,
        visit_type=visit_type,
        skip=skip,
        limit=limit,
    )
    response.headers["X-Total-Count"] = str(total_count)
    return visits


@router.get("/me/open", response_model=list[VisitRead])
async def my_open_visits(
    response: Response,
    current_user: CurrentUser,
    session: DbSession,
):
    """
    Employee (3.4): every visit of mine that is checked in and not yet checked out, from any day. The app uses it
    to (re)build its check-out reminders and to drop reminders for visits closed elsewhere.
    The reminder interval (minutes) is returned in X-Checkout-Reminder-Minutes.
    """
    from app.config import settings
    from app.services import checkout_reminder_service

    visits = await checkout_reminder_service.list_open_visits_for_employee(current_user, session)
    response.headers["X-Total-Count"] = str(len(visits))
    response.headers["X-Checkout-Reminder-Minutes"] = str(settings.checkout_reminder_interval_minutes)
    return visits


@router.get("/{visit_id}", response_model=VisitRead, dependencies=[AnyAuth])
async def get_visit(
    visit_id: uuid.UUID,
    current_user: CurrentUser,
    session: DbSession,
):
    """FT-002: object-level ownership is enforced, not just role membership."""
    visit = await visit_service.get_visit_for_user(visit_id, current_user, session)
    if current_user.has_global_scope:
        await visit_service.annotate_adhoc_review([visit], session)
    return visit


@router.post("/{visit_id}/check-in", response_model=VisitRead)
async def check_in(
    visit_id: uuid.UUID,
    data: CheckInRequest,
    current_user: CurrentUser,
    session: DbSession,
):
    """Employee: geo-verified check-in."""
    return await visit_service.check_in(visit_id, data, current_user, session)


@router.post("/{visit_id}/check-out", response_model=VisitRead)
async def check_out(
    visit_id: uuid.UUID,
    data: CheckOutRequest,
    current_user: CurrentUser,
    session: DbSession,
):
    """Employee: check-out to mark visit COMPLETED."""
    return await visit_service.check_out(visit_id, data, current_user, session)


@router.post("/{visit_id}/presence-confirmations", response_model=PresenceConfirmationResult, status_code=201)
async def answer_presence_confirmation(
    visit_id: uuid.UUID,
    data: PresenceConfirmationCreate,
    current_user: CurrentUser,
    session: DbSession,
):
    """
    Employee (3.4): answer "Are you still at the outlet?". YES keeps the visit open (next reminder time returned);
    NO is recorded and the app then checks out (check-out is allowed anywhere). Idempotent on idempotency_key.
    """
    from app.services import checkout_reminder_service

    return await checkout_reminder_service.record_presence_confirmation(visit_id, data, current_user, session)


@router.get("/{visit_id}/presence-confirmations", response_model=list[PresenceConfirmationRead], dependencies=[AnyAuth])
async def list_presence_confirmations(
    visit_id: uuid.UUID,
    current_user: CurrentUser,
    session: DbSession,
):
    """Audit trail of the YES/NO answers for one visit (admins: any visit; employees: their own)."""
    from app.services import checkout_reminder_service

    return await checkout_reminder_service.list_presence_confirmations(visit_id, current_user, session)


@router.get("/{visit_id}/geo-logs", response_model=list[GeoVerificationLogRead])
async def get_visit_geo_logs(
    visit_id: uuid.UUID,
    current_user: CurrentUser,
    session: DbSession,
):
    """Retrieve immutable geo verification audit logs for a visit."""
    logs = await visit_service.get_visit_geo_logs(visit_id, current_user, session)
    return [GeoVerificationLogRead.from_model(log) for log in logs]


@router.patch("/{visit_id}/status", response_model=VisitRead, dependencies=[AdminOnly])
async def force_status(
    visit_id: uuid.UUID,
    data: VisitStatusUpdate,
    session: DbSession,
):
    """Admin: force override visit status."""
    return await visit_service.admin_force_status(visit_id, data.status, session)


@router.patch("/{visit_id}/required-form", response_model=VisitRead, dependencies=[AdminOnly])
async def set_required_form(
    visit_id: uuid.UUID,
    data: VisitRequiredFormUpdate,
    session: DbSession,
):
    """Admin: assign/change/clear the form template required for this visit."""
    return await visit_service.update_visit_required_form(visit_id, data.required_form_id, session)


@router.post("/bulk", response_model=list[VisitRead], status_code=201, dependencies=[AdminOnly])
async def bulk_create_visits(
    data: BulkVisitCreate,
    current_user: CurrentUser,
    session: DbSession,
) -> list[VisitRead]:
    """Admin: bulk schedule visits for multiple customers."""
    visits = await visit_service.bulk_create_visits(data, current_user.id, session)
    return [VisitRead.model_validate(v) for v in visits]


@router.post("/{visit_id}/requirements", response_model=CustomerRequirementRead, status_code=201, dependencies=[AnyAuth])
async def create_visit_requirement(
    visit_id: uuid.UUID,
    data: CustomerRequirementCreate,
    current_user: CurrentUser,
    session: DbSession,
):
    """
    Record a customer stock/business requirement captured during a visit.
    """
    visit = await visit_service.get_visit_for_user(visit_id, current_user, session)
    data.visit_id = visit_id
    return await customer_requirement_service.create_requirement(
        customer_id=visit.customer_id,
        data=data,
        current_user=current_user,
        session=session,
    )


@router.get("/{visit_id}/requirements", response_model=list[CustomerRequirementRead], dependencies=[AnyAuth])
async def list_visit_requirements(
    visit_id: uuid.UUID,
    current_user: CurrentUser,
    session: DbSession,
):
    """
    List all requirements captured during a specific visit.
    """
    visit = await visit_service.get_visit_for_user(visit_id, current_user, session)
    res = await session.execute(
        select(CustomerRequirement)
        .where(CustomerRequirement.visit_id == visit_id)
        .where(
            CustomerRequirement.created_by == current_user.id
            if not current_user.has_global_scope
            else True
        )
        .order_by(CustomerRequirement.created_at.desc())
    )
    reqs = res.scalars().all()
    return [await customer_requirement_service._enrich_requirement_read(r, session) for r in reqs]

