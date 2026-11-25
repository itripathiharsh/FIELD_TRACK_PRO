"""Monitoring & alerts API (release 3.4). ADMIN / SUPER_ADMIN only."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps.auth import CurrentUser, require_role
from app.database import get_async_session
from app.exceptions.custom import BaseAPIException
from app.models.system_alert import AlertStatus, SystemAlert
from app.models.user import Role
from app.services import monitoring_service

router = APIRouter(prefix="/monitoring", tags=["monitoring"])
DbSession = Annotated[AsyncSession, Depends(get_async_session)]
AdminOnly = Depends(require_role(Role.ADMIN))


class SystemAlertRead(BaseModel):
    id: uuid.UUID
    alert_key: str
    category: str
    severity: str
    status: str
    title: str
    message: str
    action: str | None = None
    details: dict[str, Any] | None = None
    occurrences: int
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None = None
    acknowledged_at: datetime | None = None
    acknowledged_by: uuid.UUID | None = None
    model_config = {"from_attributes": True}


class CheckRead(BaseModel):
    key: str
    category: str
    status: str
    title: str
    message: str
    action: str | None = None
    details: dict[str, Any] = {}


class MonitoringStatus(BaseModel):
    checked_at: datetime | None
    overall: str  # OK | WARNING | CRITICAL
    open_critical: int
    open_warning: int
    checks: list[CheckRead]
    push_notifications: str  # what phone push can do right now (honest status)


def _push_status() -> str:
    from app.config import settings

    cred = getattr(settings, "firebase_credentials_path", None) or getattr(settings, "fcm_credentials_path", None) \
        or getattr(settings, "google_application_credentials", None)
    if not cred:
        return "NOT_CONFIGURED: no Firebase credentials on the server; alerts are in-app only."
    return "CONFIGURED: Firebase credentials present; delivery depends on registered devices."


@router.get("/status", response_model=MonitoringStatus, dependencies=[AdminOnly])
async def monitoring_status(session: DbSession, refresh: bool = Query(default=False)):
    """Latest result of every check (runs a fresh cycle when asked or when the last one is older than 10 minutes)."""
    last_at, results = monitoring_service.last_run()
    stale = last_at is None or (datetime.now(tz=timezone.utc) - last_at).total_seconds() > 600
    if refresh or stale:
        results = await monitoring_service.run_monitoring_cycle(session)
        last_at, _ = monitoring_service.last_run()
    counts = (
        await session.execute(
            select(
                func.count(case((SystemAlert.severity == "CRITICAL", 1))),
                func.count(case((SystemAlert.severity == "WARNING", 1))),
            ).where(SystemAlert.status != AlertStatus.RESOLVED.value)
        )
    ).one()
    overall = "CRITICAL" if counts[0] else ("WARNING" if counts[1] else "OK")
    return MonitoringStatus(
        checked_at=last_at,
        overall=overall,
        open_critical=counts[0],
        open_warning=counts[1],
        checks=[CheckRead(**{k: getattr(r, k) for k in CheckRead.model_fields}) for r in results],
        push_notifications=_push_status(),
    )


@router.get("/alerts", response_model=list[SystemAlertRead], dependencies=[AdminOnly])
async def list_alerts(
    response: Response,
    session: DbSession,
    status: str = Query(default="active", pattern="^(active|resolved|all)$"),
    limit: int = Query(default=100, ge=1, le=500),
):
    """active = OPEN + ACKNOWLEDGED (critical first, newest first); resolved; or all."""
    stmt = select(SystemAlert)
    if status == "active":
        stmt = stmt.where(SystemAlert.status != AlertStatus.RESOLVED.value)
    elif status == "resolved":
        stmt = stmt.where(SystemAlert.status == AlertStatus.RESOLVED.value)
    stmt = stmt.order_by(
        case((SystemAlert.status == AlertStatus.RESOLVED.value, 1), else_=0),
        case((SystemAlert.severity == "CRITICAL", 0), else_=1),
        SystemAlert.last_seen_at.desc(),
    ).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/alerts/{alert_id}/acknowledge", response_model=SystemAlertRead, dependencies=[AdminOnly])
async def acknowledge_alert(alert_id: uuid.UUID, current_user: CurrentUser, session: DbSession):
    """Mark an active alert as seen: no further notifications for it; it still resolves on its own."""
    alert = await session.get(SystemAlert, alert_id)
    if alert is None:
        raise BaseAPIException(status_code=404, detail="Alert not found", error_code="ALERT_NOT_FOUND")
    if alert.status == AlertStatus.OPEN.value:
        alert.status = AlertStatus.ACKNOWLEDGED.value
        alert.acknowledged_at = datetime.now(tz=timezone.utc)
        alert.acknowledged_by = current_user.id
        await session.commit()
        await session.refresh(alert)
    return alert
