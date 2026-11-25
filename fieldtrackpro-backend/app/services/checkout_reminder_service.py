"""Visit check-out reminders (release 3.4): the server side of "Are you still at the outlet?".

The phone schedules and shows the reminders itself (WorkManager, works offline). The server:
  * lists the employee's open (checked-in, not checked-out) visits so the phone can (re)build its reminders after a
    reinstall, a restart or a check-in that was approved later by an admin, and drop reminders for visits that were
    closed elsewhere;
  * stores every YES/NO answer as an audit row (idempotent on the phone's key) and tells the phone whether the visit
    is still open and when the next reminder is due.
A NO answer does not close the visit by itself: the phone immediately runs the normal check-out (which is allowed
anywhere). That keeps exactly one code path that completes a visit.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.context import get_current_request_id
from app.exceptions.custom import BaseAPIException
from app.models.user import Role, User
from app.models.visit import Visit, VisitStatus
from app.models.visit_presence import VisitPresenceConfirmation
from app.schemas.visit import (
    PresenceConfirmationCreate,
    PresenceConfirmationRead,
    PresenceConfirmationResult,
)

logger = logging.getLogger("fieldtrackpro")

#: Visit states in which the employee is "at the outlet" and reminders must keep running.
OPEN_VISIT_STATES = (VisitStatus.IN_PROGRESS,)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def next_reminder_at(responded_at: datetime, now: datetime, interval_minutes: int) -> datetime:
    """
    Pure: when to ask again after a YES. Normally responded_at + interval; a YES that arrives late (queued offline)
    never yields a time in the past - the next reminder is then one interval from now.
    """
    candidate = _aware(responded_at) + timedelta(minutes=interval_minutes)
    floor = _aware(now) + timedelta(minutes=1)
    return candidate if candidate > floor else _aware(now) + timedelta(minutes=interval_minutes)


def is_visit_open(visit: Visit) -> bool:
    return visit.status in OPEN_VISIT_STATES and visit.check_out_at is None


async def list_open_visits_for_employee(current_user: User, session: AsyncSession) -> list[Visit]:
    """All of MY visits that are checked in and not checked out, whatever day they started (oldest first)."""
    from app.services.employee_service import get_employee_by_user_id

    employee = await get_employee_by_user_id(current_user.id, session)
    rows = await session.execute(
        select(Visit)
        .where(
            Visit.employee_id == employee.id,
            Visit.status.in_(OPEN_VISIT_STATES),
            Visit.check_out_at.is_(None),
        )
        .order_by(Visit.check_in_at.asc().nullslast())
        .limit(200)
    )
    return list(rows.unique().scalars().all())


async def record_presence_confirmation(
    visit_id: uuid.UUID,
    data: PresenceConfirmationCreate,
    current_user: User,
    session: AsyncSession,
) -> PresenceConfirmationResult:
    """Store one YES/NO answer (idempotent) and say whether/when to remind again."""
    from app.services.customer_service import measure_distance_to_customer
    from app.services.visit_service import get_visit_for_user

    if current_user.role != Role.EMPLOYEE:
        raise BaseAPIException(
            status_code=403,
            detail="Only the field employee who owns the visit answers check-out reminders.",
            error_code="PRESENCE_EMPLOYEE_ONLY",
        )
    visit = await get_visit_for_user(visit_id, current_user, session)  # ownership (404 for someone else's visit)
    interval = settings.checkout_reminder_interval_minutes
    now = datetime.now(tz=timezone.utc)

    def result_for(row: VisitPresenceConfirmation) -> PresenceConfirmationResult:
        open_now = is_visit_open(visit)
        remind = open_now and row.response == "YES"
        return PresenceConfirmationResult(
            confirmation=PresenceConfirmationRead.model_validate(row),
            visit_status=visit.status.value,
            reminders_active=open_now,
            next_reminder_at=next_reminder_at(row.responded_at, now, interval) if remind else None,
            reminder_interval_minutes=interval,
        )

    existing = (
        await session.execute(
            select(VisitPresenceConfirmation).where(
                VisitPresenceConfirmation.visit_id == visit.id,
                VisitPresenceConfirmation.idempotency_key == data.idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return result_for(existing)

    distance = None
    if data.latitude is not None and data.longitude is not None and visit.customer is not None \
            and visit.customer.location is not None:
        try:
            distance = await measure_distance_to_customer(visit.customer, data.latitude, data.longitude, session)
        except Exception:  # distance is informative only
            distance = None

    row = VisitPresenceConfirmation(
        visit_id=visit.id,
        user_id=current_user.id,
        response=data.response,
        source=data.source,
        reminder_seq=data.reminder_seq,
        prompted_at=data.prompted_at,
        responded_at=min(_aware(data.responded_at), now + timedelta(minutes=5)),
        visit_status_at_receipt=visit.status.value,
        latitude=data.latitude,
        longitude=data.longitude,
        accuracy_m=data.accuracy_m,
        distance_from_outlet_m=round(distance, 1) if distance is not None else None,
        idempotency_key=data.idempotency_key,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        row = (
            await session.execute(
                select(VisitPresenceConfirmation).where(
                    VisitPresenceConfirmation.visit_id == visit.id,
                    VisitPresenceConfirmation.idempotency_key == data.idempotency_key,
                )
            )
        ).scalar_one()
    await session.refresh(row)
    logger.info(
        "event=visit_presence_answer request_id=%s visit_id=%s response=%s source=%s seq=%s visit_status=%s",
        get_current_request_id(), visit.id, row.response, row.source, row.reminder_seq, visit.status.value,
    )
    return result_for(row)


async def list_presence_confirmations(
    visit_id: uuid.UUID, current_user: User, session: AsyncSession
) -> list[VisitPresenceConfirmation]:
    """Audit trail of answers for one visit (admins: any visit; employees: their own)."""
    from app.services.visit_service import get_visit_for_user

    visit = await get_visit_for_user(visit_id, current_user, session)
    rows = await session.execute(
        select(VisitPresenceConfirmation)
        .where(VisitPresenceConfirmation.visit_id == visit.id)
        .order_by(VisitPresenceConfirmation.responded_at.asc(), VisitPresenceConfirmation.received_at.asc())
    )
    return list(rows.scalars().all())
