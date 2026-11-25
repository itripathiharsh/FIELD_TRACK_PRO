"""Operational monitoring and alerts (release 3.4).

Runs inside the API process every ``monitoring_interval_minutes`` (APScheduler, see app/jobs/scheduler.py) and on
demand from GET /api/v1/monitoring/status?refresh=true. Each check returns a :class:`CheckResult`; the runner turns
it into at most ONE unresolved :class:`SystemAlert` per alert key:

* condition appears        -> new OPEN alert + one in-app notification to every active ADMIN / SUPER_ADMIN
* condition persists       -> the same row is updated (last_seen_at, occurrences, message); no new notification,
                              except once when it escalates WARNING -> CRITICAL
* condition clears         -> the alert is RESOLVED (no notification)
* an admin acknowledges it -> no further notifications while it lasts (it still resolves by itself)

Checks: database, API 5xx rate, backend availability (external health-check state file), Tally agent heartbeat and
sync failures, nightly backup status, disk usage, repeated photo-upload failures, stale visits and stale workdays.

What this does NOT do: it cannot notify anyone while the API process or the whole server is down (nothing inside
can run). deploy/ovh-vps/scripts/healthcheck.sh records such outages so they are reported once the API is back;
paging a phone during an outage needs an external uptime monitor (see deploy/ovh-vps/MONITORING.md). Phone push
(FCM) is attempted by the existing notification service only if Firebase credentials are configured.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core import request_metrics
from app.models.system_alert import AlertSeverity, AlertStatus, SystemAlert

logger = logging.getLogger("fieldtrackpro")

OK = "OK"
WARNING = AlertSeverity.WARNING.value
CRITICAL = AlertSeverity.CRITICAL.value
UNKNOWN = "UNKNOWN"          # not configured / no data: shown on the status page, never an alert
_SEVERITY_RANK = {OK: 0, UNKNOWN: 0, WARNING: 1, CRITICAL: 2}


@dataclass
class CheckResult:
    key: str                  # alert dedup key
    category: str             # component shown on the dashboard
    status: str               # OK | WARNING | CRITICAL | UNKNOWN
    title: str
    message: str
    action: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def is_alert(self) -> bool:
        return self.status in (WARNING, CRITICAL)


# Last run, for the status page (process-local; the alerts themselves are persisted).
_last_results: list[CheckResult] = []
_last_run_at: datetime | None = None
_db_down_since: datetime | None = None


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _fmt_age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{seconds // 60} min"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def _read_state_file(name: str) -> dict | None:
    """JSON written by a deploy script into monitoring_state_dir; None when missing or unreadable."""
    try:
        path = Path(settings.monitoring_state_dir) / name
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _parse_ts(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        return _aware(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except Exception:
        return None


# ---------------------------------------------------------------------------------------------------------------
# Pure threshold helpers (unit tested)
# ---------------------------------------------------------------------------------------------------------------

def level_for_count(count: int, warning: int, critical: int) -> str:
    if count >= critical:
        return CRITICAL
    if count >= warning:
        return WARNING
    return OK


def level_for_percent(percent: float, warning: float, critical: float) -> str:
    if percent >= critical:
        return CRITICAL
    if percent >= warning:
        return WARNING
    return OK


def level_for_age(age_s: float | None, warning_s: float, critical_s: float) -> str:
    if age_s is None:
        return CRITICAL
    if age_s >= critical_s:
        return CRITICAL
    if age_s >= warning_s:
        return WARNING
    return OK


# ---------------------------------------------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------------------------------------------

def check_api_errors(now_ts: float | None = None) -> CheckResult:
    window = 15 * 60
    events = request_metrics.events_since("5xx", window, now_ts)
    level = level_for_count(len(events), settings.monitoring_api_5xx_warning_count, settings.monitoring_api_5xx_critical_count)
    by_path: dict[str, int] = {}
    for e in events:
        by_path[e.label] = by_path.get(e.label, 0) + 1
    top = sorted(by_path.items(), key=lambda kv: -kv[1])[:5]
    return CheckResult(
        key="api_5xx",
        category="backend",
        status=level,
        title="API server errors" if level != OK else "API errors normal",
        message=(
            f"{len(events)} server error(s) (HTTP 5xx) in the last 15 minutes"
            + (": " + ", ".join(f"{p} x{n}" for p, n in top) if top else ".")
        ),
        action="Check the backend log: journalctl -u fieldtrack-backend --since '-20 min' | grep -E 'status=5|unhandled'",
        details={"count_15m": len(events), "by_endpoint": dict(top)},
    )


def check_upload_failures(now_ts: float | None = None) -> CheckResult:
    window = 60 * 60
    events = request_metrics.events_since("upload_failure", window, now_ts)
    level = level_for_count(
        len(events), settings.monitoring_upload_failure_warning_count, settings.monitoring_upload_failure_critical_count
    )
    by_status: dict[str, int] = {}
    by_user: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for e in events:
        by_status[str(e.status)] = by_status.get(str(e.status), 0) + 1
        by_kind[e.label] = by_kind.get(e.label, 0) + 1
        if e.user_id:
            by_user[e.user_id] = by_user.get(e.user_id, 0) + 1
    repeat_users = {u: n for u, n in by_user.items() if n >= 3}
    return CheckResult(
        key="photo_upload_failures",
        category="uploads",
        status=level,
        title="Repeated photo upload failures" if level != OK else "Photo uploads normal",
        message=(
            f"{len(events)} failed upload attempt(s) in the last hour"
            + (f" (HTTP {', '.join(f'{k} x{v}' for k, v in sorted(by_status.items()))})" if by_status else "")
            + (f"; {len(repeat_users)} user(s) failed 3+ times" if repeat_users else "")
            + "."
        ),
        action=(
            "Phones keep failed photos and retry automatically. If this persists, check mobile network coverage of "
            "the affected employees and the backend log for outlet-proofs (timeouts show as 400/408/5xx)."
        ),
        details={"count_60m": len(events), "by_status": by_status, "by_kind": by_kind, "repeat_user_ids": repeat_users},
    )


def check_disk() -> list[CheckResult]:
    paths = {"/": "/"}
    media = settings.media_storage_path
    if media and os.path.isdir(media):
        paths["media"] = media
    results: list[CheckResult] = []
    seen_devices: set = set()
    for label, path in paths.items():
        try:
            dev = os.stat(path).st_dev
            if dev in seen_devices:
                continue
            seen_devices.add(dev)
            usage = shutil.disk_usage(path)
        except Exception as exc:
            results.append(CheckResult(f"disk_{label}", "disk", UNKNOWN, "Disk usage unknown", f"{path}: {exc}"))
            continue
        pct = usage.used / usage.total * 100 if usage.total else 0.0
        level = level_for_percent(pct, settings.monitoring_disk_warning_percent, settings.monitoring_disk_critical_percent)
        free_gb = usage.free / 1024 ** 3
        results.append(
            CheckResult(
                key=f"disk_{'root' if label == '/' else label}",
                category="disk",
                status=level,
                title=f"Disk {pct:.0f}% full ({path})" if level != OK else f"Disk usage {pct:.0f}% ({path})",
                message=f"{pct:.1f}% used, {free_gb:.1f} GB free of {usage.total / 1024 ** 3:.1f} GB on {path}.",
                action=(
                    "Free space: old backups in /var/backups/fieldtrack (retention BACKUP_KEEP_DAYS), journal "
                    "(journalctl --vacuum-size=200M), docker images of other projects; or enlarge the disk."
                ),
                details={"path": path, "used_percent": round(pct, 1), "free_gb": round(free_gb, 2)},
            )
        )
    return results


def check_backup(now: datetime | None = None) -> CheckResult:
    now = now or _now()
    state = _read_state_file("backup-status.json")
    last_ok: datetime | None = None
    status_word = None
    error = None
    source = None
    if state:
        source = "backup-status.json"
        status_word = str(state.get("status") or "").upper() or None
        last_ok = _parse_ts(state.get("last_success_at"))
        error = state.get("error")
    # Fallback: newest dump file in the backup directory (readable only if permissions allow).
    if last_ok is None:
        try:
            dumps = sorted(Path(settings.monitoring_backup_dir).glob("db-*.dump"), key=lambda p: p.stat().st_mtime)
            if dumps:
                last_ok = datetime.fromtimestamp(dumps[-1].stat().st_mtime, tz=timezone.utc)
                source = source or "backup directory"
        except Exception:
            pass
    if state is None and last_ok is None:
        return CheckResult(
            "backup", "backup", UNKNOWN, "Backup status unknown",
            "No backup status file and no readable backup directory. Install the 3.4 backup.sh (writes "
            f"{settings.monitoring_state_dir}/backup-status.json).",
            details={"configured": False},
        )
    age_s = (now - last_ok).total_seconds() if last_ok else None
    max_age_s = settings.monitoring_backup_max_age_hours * 3600
    if status_word == "FAILED":
        level = CRITICAL
        msg = f"The last nightly backup FAILED{': ' + str(error)[:200] if error else ''}."
        if last_ok:
            msg += f" Last successful backup {_fmt_age(age_s)} ago."
    elif age_s is None or age_s > max_age_s:
        level = CRITICAL
        msg = (
            "No successful backup on record." if age_s is None
            else f"No successful backup for {_fmt_age(age_s)} (expected every night)."
        )
    else:
        level = OK
        msg = f"Last successful backup {_fmt_age(age_s)} ago."
    return CheckResult(
        key="backup",
        category="backup",
        status=level,
        title="Nightly backup problem" if level != OK else "Nightly backup OK",
        message=msg,
        action="Check: systemctl status fieldtrack-backup.service; journalctl -u fieldtrack-backup --since yesterday",
        details={
            "last_success_at": last_ok.isoformat() if last_ok else None,
            "status": status_word,
            "source": source,
            "db_bytes": (state or {}).get("db_bytes"),
            "media_bytes": (state or {}).get("media_bytes"),
            # Off-site copy is out of scope (cancelled); reported for information only, never alerted.
            "offsite": (state or {}).get("offsite"),
        },
    )


def check_backend_availability(now: datetime | None = None) -> CheckResult:
    """Reads the state file of the external health check (systemd timer) - covers outages of this very process."""
    now = now or _now()
    state = _read_state_file("healthcheck.json")
    if state is None:
        return CheckResult(
            "backend_outage", "backend", UNKNOWN, "External health check not installed",
            "Outages of the API process itself are only detected by deploy/ovh-vps/scripts/healthcheck.sh "
            "(fieldtrack-healthcheck.timer).",
            details={"configured": False},
        )
    last_run = _parse_ts(state.get("last_run_at"))
    outage_started = _parse_ts(state.get("outage_started_at"))
    last_outage_end = _parse_ts(state.get("last_outage_ended_at"))
    last_outage_s = state.get("last_outage_seconds")
    details = {
        "last_run_at": last_run.isoformat() if last_run else None,
        "consecutive_failures": state.get("consecutive_failures"),
        "last_outage_ended_at": last_outage_end.isoformat() if last_outage_end else None,
        "last_outage_seconds": last_outage_s,
    }
    if last_run is None or (now - last_run).total_seconds() > 15 * 60:
        return CheckResult(
            "healthcheck_stale", "backend", WARNING, "External health check stopped",
            f"The health-check timer has not run for {_fmt_age((now - last_run).total_seconds()) if last_run else 'ever'};"
            " API outages would go unnoticed.",
            action="systemctl status fieldtrack-healthcheck.timer; systemctl enable --now fieldtrack-healthcheck.timer",
            details=details,
        )
    if outage_started is not None:
        # The API answers us, yet the external probe still fails: the public path (Caddy/TLS/DNS) is broken.
        return CheckResult(
            "backend_outage", "backend", CRITICAL, "API unreachable from outside",
            f"The external health check has failed since {outage_started:%d %b %H:%M} UTC "
            f"({state.get('consecutive_failures')} checks).",
            action="Check Caddy: systemctl status caddy; journalctl -u caddy --since '-30 min'",
            details=details,
        )
    if last_outage_end is not None and (now - last_outage_end).total_seconds() <= 6 * 3600 and (last_outage_s or 0) >= 60:
        return CheckResult(
            "backend_outage_recent", "backend", WARNING, "API was down recently",
            f"The API was unreachable for {_fmt_age(float(last_outage_s))}, recovered at {last_outage_end:%d %b %H:%M} UTC.",
            action="Find the cause: journalctl -u fieldtrack-backend --since '-6 h' | grep -iE 'error|killed|exit'",
            details=details,
        )
    return CheckResult("backend_outage", "backend", OK, "API reachable", "External health check passing.", details=details)


async def check_database(session: AsyncSession) -> CheckResult:
    started = time.perf_counter()
    try:
        await session.execute(text("SELECT 1"))
        ms = (time.perf_counter() - started) * 1000
        level = WARNING if ms > 2000 else OK
        return CheckResult(
            "database", "database", level,
            "Database slow" if level != OK else "Database reachable",
            f"SELECT 1 answered in {ms:.0f} ms.", details={"latency_ms": round(ms, 1)},
        )
    except Exception as exc:
        return CheckResult(
            "database", "database", CRITICAL, "Database unreachable", f"{type(exc).__name__}: {str(exc)[:200]}",
            action="systemctl status postgresql; journalctl -u postgresql --since '-30 min'",
        )


async def check_tally_agent(session: AsyncSession, now: datetime | None = None) -> list[CheckResult]:
    from app.models.sync_agent import SyncAgent
    from app.models.tally_audit import TallyAuditLog

    now = now or _now()
    agents = (await session.execute(select(SyncAgent).where(SyncAgent.is_active.is_(True)))).scalars().all()
    if not agents:
        return [CheckResult("tally_agent_heartbeat", "tally", UNKNOWN, "No Tally agent registered",
                            "No active sync agent exists.", details={"configured": False})]
    results: list[CheckResult] = []
    warn_s = settings.monitoring_agent_heartbeat_warning_minutes * 60
    crit_s = settings.monitoring_agent_heartbeat_critical_minutes * 60
    # One heartbeat alert for all agents (the client has one); worst agent decides.
    worst = OK
    lines = []
    agent_details = []
    sync_failure_lines = []
    for a in agents:
        hb = _aware(a.last_heartbeat_at)
        age = (now - hb).total_seconds() if hb else None
        level = level_for_age(age, warn_s, crit_s)
        worst = max(worst, level, key=lambda s: _SEVERITY_RANK[s])
        lines.append(f"{a.name}: last heartbeat {('never' if age is None else _fmt_age(age) + ' ago')}")
        health = a.health if isinstance(a.health, dict) else {}
        cycle = str(health.get("last_cycle_status") or "").upper()
        quarantine = (health.get("quarantine") or {}).get("unresolved") if isinstance(health.get("quarantine"), dict) else None
        if cycle in ("FAILED", "ERROR"):
            sync_failure_lines.append(f"{a.name}: last sync cycle {cycle}"
                                      + (f" ({str(health.get('last_error'))[:120]})" if health.get("last_error") else ""))
        if quarantine:
            sync_failure_lines.append(f"{a.name}: {quarantine} record(s) in quarantine")
        agent_details.append({
            "name": a.name, "last_heartbeat_at": hb.isoformat() if hb else None,
            "tally_status": a.tally_status, "last_cycle_status": cycle or None, "quarantine": quarantine,
            "agent_version": a.agent_version,
        })
    results.append(CheckResult(
        key="tally_agent_heartbeat",
        category="tally",
        status=worst,
        title="Tally agent not reporting" if worst != OK else "Tally agent heartbeat OK",
        message="; ".join(lines) + ".",
        action=(
            "On the client VM: check the TSplus session is logged in, TallyPrime is open with the company loaded, "
            "and the FieldTrack Tally Agent service is running. Data in FieldTrack stops updating meanwhile."
        ),
        details={"agents": agent_details},
    ))

    since = now - timedelta(hours=1)
    failed = (
        await session.execute(
            select(func.count(TallyAuditLog.id)).where(
                TallyAuditLog.created_at >= since, TallyAuditLog.status.in_(["FAILED", "PARTIAL"])
            )
        )
    ).scalar_one()
    if failed:
        sync_failure_lines.append(f"{failed} failed/partial Tally sync operation(s) in the last hour")
    level = OK
    if sync_failure_lines:
        level = CRITICAL if failed >= 20 else WARNING
    results.append(CheckResult(
        key="tally_sync_failures",
        category="tally",
        status=level,
        title="Tally sync failures" if level != OK else "Tally sync OK",
        message="; ".join(sync_failure_lines) + "." if sync_failure_lines else "No failed sync operations in the last hour.",
        action="Open Tally > Audit log in the admin dashboard and filter by Failed; usually Tally was closed on the VM.",
        details={"failed_last_hour": failed},
    ))
    return results


async def check_stale_visits(session: AsyncSession, now: datetime | None = None) -> list[CheckResult]:
    from app.models.employee import Employee
    from app.models.employee_work_session import EmployeeWorkSession, WorkSessionStatus
    from app.models.visit import Visit, VisitStatus

    now = now or _now()
    cutoff = now - timedelta(hours=settings.monitoring_stale_visit_hours)
    rows = (
        await session.execute(
            select(Employee.full_name, func.count(Visit.id), func.min(Visit.check_in_at))
            .join(Employee, Employee.id == Visit.employee_id)
            .where(
                Visit.status == VisitStatus.IN_PROGRESS,
                Visit.check_out_at.is_(None),
                Visit.check_in_at.is_not(None),
                Visit.check_in_at < cutoff,
            )
            .group_by(Employee.full_name)
            .order_by(func.count(Visit.id).desc())
        )
    ).all()
    total = sum(r[1] for r in rows)
    oldest = min((_aware(r[2]) for r in rows if r[2]), default=None)
    top = [{"employee": r[0], "open_visits": r[1]} for r in rows[:10]]
    visits = CheckResult(
        key="stale_visits",
        category="visits",
        status=WARNING if total else OK,
        title=f"{total} visit(s) checked in for over {settings.monitoring_stale_visit_hours:g} h" if total else "No stale visits",
        message=(
            (
                f"{total} visit(s) still checked in after {settings.monitoring_stale_visit_hours:g} hours"
                f" (oldest since {oldest:%d %b %H:%M} UTC). Most: "
                + ", ".join(f"{t['employee']} ({t['open_visits']})" for t in top[:5]) + "."
            ) if total else "Every checked-in visit is younger than the threshold."
        ),
        action=(
            "Ask these employees to open the app: it reminds them every 20 minutes and lets them check out from "
            "anywhere. An admin can also set the visit status from the visit page."
        ),
        details={"count": total, "by_employee": top, "threshold_hours": settings.monitoring_stale_visit_hours},
    )
    today_ist = (now + timedelta(hours=5, minutes=30)).date()
    open_days = (
        await session.execute(
            select(func.count(EmployeeWorkSession.id)).where(
                EmployeeWorkSession.status == WorkSessionStatus.STARTED,
                EmployeeWorkSession.work_date < today_ist,
            )
        )
    ).scalar_one()
    workdays = CheckResult(
        key="stale_workdays",
        category="visits",
        status=WARNING if open_days else OK,
        title=f"{open_days} workday(s) from earlier days still open" if open_days else "No stale workdays",
        message=(
            f"{open_days} workday(s) were started on an earlier day and never ended."
            if open_days else "Every started workday is from today."
        ),
        action="Ask the employees to end their day in the app (Dashboard > End Day).",
        details={"count": open_days},
    )
    return [visits, workdays]


# ---------------------------------------------------------------------------------------------------------------
# Alert persistence (dedup) and notifications
# ---------------------------------------------------------------------------------------------------------------

async def _notify_admins(session: AsyncSession, alert: SystemAlert) -> int:
    from app.models.notification import NotificationType
    from app.models.user import ADMIN_ROLES, User
    from app.services.notification_service import notification_service

    admins = (
        await session.execute(select(User.id).where(User.role.in_(ADMIN_ROLES), User.is_active.is_(True)))
    ).scalars().all()
    sent = 0
    for uid in admins:
        try:
            await notification_service.create_notification(
                user_id=uid,
                notification_type=NotificationType.SYSTEM_ALERT,
                title=f"[{alert.severity}] {alert.title}"[:200],
                message=alert.message + (f"\nWhat to do: {alert.action}" if alert.action else ""),
                session=session,
            )
            sent += 1
        except Exception:
            logger.exception("event=monitoring_notify_failed alert_key=%s", alert.alert_key)
    return sent


async def apply_result(session: AsyncSession, result: CheckResult, now: datetime | None = None) -> SystemAlert | None:
    """Create / update / resolve the single unresolved alert for result.key. Returns the alert row, if any."""
    now = now or _now()
    current = (
        await session.execute(
            select(SystemAlert).where(SystemAlert.alert_key == result.key, SystemAlert.status != AlertStatus.RESOLVED.value)
        )
    ).scalar_one_or_none()

    if not result.is_alert:
        if current is not None and result.status != UNKNOWN:
            current.status = AlertStatus.RESOLVED.value
            current.resolved_at = now
            current.last_seen_at = now
            await session.commit()
            logger.info("event=monitoring_alert_resolved alert_key=%s", result.key)
        return current

    notify = False
    if current is None:
        current = SystemAlert(
            alert_key=result.key,
            category=result.category,
            severity=result.status,
            status=AlertStatus.OPEN.value,
            title=result.title[:200],
            message=result.message,
            action=result.action,
            details=result.details or None,
            occurrences=1,
            first_seen_at=now,
            last_seen_at=now,
            notified_severity=result.status,
        )
        session.add(current)
        try:
            await session.commit()
        except IntegrityError:  # another runner opened it first (partial unique index): update that one
            await session.rollback()
            return await apply_result(session, result, now)
        notify = True
        logger.warning("event=monitoring_alert_opened alert_key=%s severity=%s", result.key, result.status)
    else:
        escalated = _SEVERITY_RANK[result.status] > _SEVERITY_RANK.get(current.notified_severity or WARNING, 1)
        current.severity = result.status
        current.title = result.title[:200]
        current.message = result.message
        current.action = result.action
        current.details = result.details or None
        current.occurrences = (current.occurrences or 1) + 1
        current.last_seen_at = now
        if escalated:
            current.notified_severity = result.status
            current.status = AlertStatus.OPEN.value  # an escalation re-opens an acknowledged alert
            notify = True
            logger.warning("event=monitoring_alert_escalated alert_key=%s severity=%s", result.key, result.status)
        await session.commit()
    if notify:
        await _notify_admins(session, current)
    return current


async def run_checks(session: AsyncSession) -> list[CheckResult]:
    """Evaluate every check (no persistence)."""
    results: list[CheckResult] = []
    db = await check_database(session)
    results.append(db)
    results.append(check_api_errors())
    results.append(check_upload_failures())
    results.append(check_backend_availability())
    results.append(check_backup())
    results.extend(check_disk())
    if db.status != CRITICAL:
        for fn in (check_tally_agent, check_stale_visits):
            try:
                results.extend(await fn(session))
            except Exception as exc:
                await session.rollback()
                logger.exception("event=monitoring_check_failed check=%s", fn.__name__)
                results.append(CheckResult(f"monitor_{fn.__name__}", "monitoring", UNKNOWN,
                                           f"{fn.__name__} could not run", f"{type(exc).__name__}: {str(exc)[:200]}"))
    return results


# The two outage alerts share the "backend" component; only one of them is present per run, so the other must be
# resolved explicitly when it is absent.
_EXCLUSIVE_KEYS = {"backend_outage", "backend_outage_recent", "healthcheck_stale"}
_EVENT_KEYS = {"database_outage_recent"}


async def run_monitoring_cycle(session: AsyncSession) -> list[CheckResult]:
    """One full cycle: evaluate, persist alerts with dedup, notify. Never raises."""
    global _last_results, _last_run_at, _db_down_since
    now = _now()
    try:
        results = await run_checks(session)
    except Exception:
        logger.exception("event=monitoring_cycle_failed")
        return _last_results
    db = next((r for r in results if r.key == "database"), None)
    if db is not None and db.status == CRITICAL:
        # Cannot write alerts into an unreachable database: remember and report once it is back.
        _db_down_since = _db_down_since or now
        logger.critical("event=monitoring_database_unreachable since=%s", _db_down_since.isoformat())
        _last_results, _last_run_at = results, now
        return results
    if _db_down_since is not None:
        outage = (now - _db_down_since).total_seconds()
        results.append(CheckResult(
            "database_outage_recent", "database", WARNING, "Database was unreachable",
            f"The API could not reach PostgreSQL for about {_fmt_age(outage)} (since {_db_down_since:%d %b %H:%M} UTC).",
            action="journalctl -u postgresql --since '-2 h'",
        ))
        _db_down_since = None
    present = {r.key for r in results}
    for key in _EXCLUSIVE_KEYS - present:
        results.append(CheckResult(key, "backend", OK, "", ""))
    # One-off "it happened" alerts resolve by themselves 6 h after they were last seen.
    for key in _EVENT_KEYS - present:
        try:
            row = (await session.execute(select(SystemAlert).where(
                SystemAlert.alert_key == key, SystemAlert.status != AlertStatus.RESOLVED.value))).scalar_one_or_none()
            if row is not None and _aware(row.last_seen_at) < now - timedelta(hours=6):
                row.status, row.resolved_at = AlertStatus.RESOLVED.value, now
                await session.commit()
        except Exception:
            await session.rollback()
    for r in results:
        try:
            await apply_result(session, r, now)
        except Exception:
            await session.rollback()
            logger.exception("event=monitoring_apply_failed alert_key=%s", r.key)
    _last_results = [r for r in results if r.title]
    _last_run_at = now
    return _last_results


def last_run() -> tuple[datetime | None, list[CheckResult]]:
    return _last_run_at, list(_last_results)


def reset_for_tests() -> None:
    global _last_results, _last_run_at, _db_down_since
    _last_results, _last_run_at, _db_down_since = [], None, None
