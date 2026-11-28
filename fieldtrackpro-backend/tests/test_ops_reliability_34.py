"""
Release 3.4: check-out anywhere (GPS recorded and labelled, never blocking), check-out reminders (YES/NO audit,
open-visit list), late outlet-photo uploads from the retry queue, request metrics, and monitoring alerts with
deduplication / escalation / resolution / acknowledgement.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from app.config import settings
from app.core import request_metrics
from app.database import AsyncSessionLocal
from app.models.geo_verification_log import GeoVerificationLog, GeoVerificationType
from app.models.notification import Notification, NotificationType
from app.models.outlet_proof import OutletProof
from app.models.system_alert import SystemAlert
from app.models.user import Role
from app.models.visit import Visit, VisitStatus
from app.models.visit_presence import VisitPresenceConfirmation
from app.services import monitoring_service as mon
from app.services.checkout_reminder_service import next_reminder_at
from app.services.visit_service import classify_checkout_gps
from tests.conftest import requires_db
from tests.test_outlet_proofs import (  # noqa: F401  (fixtures)
    LAT, LON, client, ecode, env, hdr, iso_now, make_customer, make_image, upload,
)

M = 1 / 111_195.0  # degrees of latitude per metre


def now_iso(delta_s: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_s)).isoformat()


def fix(metres: float, acc: float, age_s: float = 1.0, mock: bool = False, key: str | None = None) -> dict:
    body = {"latitude": LAT + metres * M, "longitude": LON, "accuracy_m": acc, "is_mock_location": mock,
            "captured_at": now_iso(-age_s)}
    if key:
        body["idempotency_key"] = key
    return body


@pytest_asyncio.fixture
async def cleanup(env):
    yield
    async with AsyncSessionLocal() as s:
        if env["customers"]:
            vids = select(Visit.id).where(Visit.customer_id.in_(env["customers"]))
            await s.execute(delete(VisitPresenceConfirmation).where(VisitPresenceConfirmation.visit_id.in_(vids)))
            await s.execute(delete(Visit).where(Visit.customer_id.in_(env["customers"])))
            await s.commit()


async def checked_in_visit(client, env, user="ua", located=True):
    cid = await make_customer(env, located=located)
    emp = hdr(env[user].id)
    v = await client.post("/api/v1/visits/ad-hoc", headers=emp, json={"customer_id": str(cid), "adhoc_reason": "Cheque Bounce"})
    assert v.status_code == 201, v.text
    vid = v.json()["id"]
    if located:
        r = await client.post(f"/api/v1/visits/{vid}/check-in", headers=emp, json=fix(5, 10))
        assert r.status_code == 200, r.text
    return cid, vid, emp


async def visit_row(vid) -> Visit:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(Visit).where(Visit.id == uuid.UUID(vid)))).scalar_one()


async def checkout_logs(vid) -> list[GeoVerificationLog]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(GeoVerificationLog).where(
            GeoVerificationLog.visit_id == uuid.UUID(vid),
            GeoVerificationLog.verification_type == GeoVerificationType.CHECK_OUT,
        ))).scalars().all())


# ---------------------------------------------------------------------------------------------------------------
# Pure helpers (no DB)
# ---------------------------------------------------------------------------------------------------------------

def test_classify_checkout_gps_order():
    kw = dict(poor_accuracy_m=100.0, radius_m=75.0)
    assert classify_checkout_gps(has_fix=False, is_mock=False, accuracy_m=None, distance_m=None, **kw) == "GPS_UNAVAILABLE"
    assert classify_checkout_gps(has_fix=True, is_mock=True, accuracy_m=5, distance_m=10, **kw) == "MOCK_LOCATION"
    assert classify_checkout_gps(has_fix=True, is_mock=False, accuracy_m=150, distance_m=10, **kw) == "POOR_ACCURACY"
    assert classify_checkout_gps(has_fix=True, is_mock=False, accuracy_m=None, distance_m=10, **kw) == "POOR_ACCURACY"
    assert classify_checkout_gps(has_fix=True, is_mock=False, accuracy_m=10, distance_m=500, **kw) == "OUTSIDE_RADIUS"
    assert classify_checkout_gps(has_fix=True, is_mock=False, accuracy_m=10, distance_m=74, **kw) == "OK"
    assert classify_checkout_gps(has_fix=True, is_mock=False, accuracy_m=10, distance_m=None,
                                 poor_accuracy_m=100.0, radius_m=None) == "NO_OUTLET_LOCATION"


def test_next_reminder_at_never_in_the_past():
    now = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
    assert next_reminder_at(now - timedelta(minutes=5), now, 20) == now + timedelta(minutes=15)
    # A YES that arrives an hour late (offline queue) -> one interval from now, not in the past.
    assert next_reminder_at(now - timedelta(hours=1), now, 20) == now + timedelta(minutes=20)


def test_thresholds():
    assert mon.level_for_count(4, 5, 25) == "OK"
    assert mon.level_for_count(5, 5, 25) == "WARNING"
    assert mon.level_for_count(25, 5, 25) == "CRITICAL"
    assert mon.level_for_percent(79.9, 80, 90) == "OK" and mon.level_for_percent(85, 80, 90) == "WARNING"
    assert mon.level_for_percent(90, 80, 90) == "CRITICAL"
    assert mon.level_for_age(None, 60, 120) == "CRITICAL"
    assert mon.level_for_age(30, 60, 120) == "OK" and mon.level_for_age(61, 60, 120) == "WARNING"


def test_upload_labels_and_failure_rule():
    lbl = request_metrics.upload_label
    assert lbl("POST", "/api/v1/customers/outlet-proofs") == "outlet_proof"
    assert lbl("GET", "/api/v1/customers/outlet-proofs") is None
    assert lbl("POST", f"/api/v1/visits/{uuid.uuid4()}/media") == "visit_media"
    assert lbl("POST", f"/api/v1/payments/{uuid.uuid4()}/proof") == "payment_proof"
    assert lbl("POST", f"/api/v1/visits/{uuid.uuid4()}/signatures") == "signature"
    assert lbl("POST", "/api/v1/visits/x/check-out") is None
    assert not request_metrics.is_upload_failure(401) and request_metrics.is_upload_failure(400)
    assert request_metrics.is_upload_failure(503) and not request_metrics.is_upload_failure(201)


def test_upload_failure_and_5xx_checks_from_metrics():
    request_metrics.reset_for_tests()
    for _ in range(4):
        request_metrics.record("POST", "/api/v1/customers/outlet-proofs", 400, 60000, "u1")
    assert mon.check_upload_failures().status == "OK"
    request_metrics.record("POST", "/api/v1/customers/outlet-proofs", 503, 100, "u1")
    r = mon.check_upload_failures()
    assert r.status == "WARNING" and r.details["repeat_user_ids"] == {"u1": 5}
    assert r.details["by_status"] == {"400": 4, "503": 1}
    # the 503 also counts as a server error
    assert mon.check_api_errors().details["count_15m"] == 1
    # events older than the window do not count
    assert mon.check_upload_failures(now_ts=time.time() + 3601).status == "OK"
    request_metrics.reset_for_tests()


def test_backup_check_states(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "monitoring_state_dir", str(tmp_path))
    monkeypatch.setattr(settings, "monitoring_backup_dir", str(tmp_path / "nope"))
    assert mon.check_backup().status == "UNKNOWN"
    now = datetime.now(timezone.utc)
    f = tmp_path / "backup-status.json"
    f.write_text(json.dumps({"status": "OK", "last_success_at": (now - timedelta(hours=3)).isoformat(), "db_bytes": 1}))
    assert mon.check_backup().status == "OK"
    f.write_text(json.dumps({"status": "OK", "last_success_at": (now - timedelta(hours=40)).isoformat()}))
    r = mon.check_backup()
    assert r.status == "CRITICAL" and "No successful backup for" in r.details["technical"]
    assert "No data backup has completed for" in r.message and "systemctl" not in (r.message + r.action)
    f.write_text(json.dumps({"status": "FAILED", "error": "pg_dump: connection refused",
                             "last_success_at": (now - timedelta(hours=26)).isoformat()}))
    r = mon.check_backup()
    assert r.status == "CRITICAL" and "FAILED" in r.details["technical"] and "pg_dump" in r.details["technical"]
    assert r.message.startswith("Last night's data backup did not complete")


def test_healthcheck_state_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "monitoring_state_dir", str(tmp_path))
    assert mon.check_backend_availability().status == "UNKNOWN"
    now = datetime.now(timezone.utc)
    f = tmp_path / "healthcheck.json"
    f.write_text(json.dumps({"last_run_at": now.isoformat(), "consecutive_failures": 0}))
    assert mon.check_backend_availability().status == "OK"
    f.write_text(json.dumps({"last_run_at": now.isoformat(), "consecutive_failures": 0,
                             "last_outage_ended_at": (now - timedelta(minutes=10)).isoformat(), "last_outage_seconds": 420}))
    r = mon.check_backend_availability()
    assert r.key == "backend_outage_recent" and r.status == "WARNING" and "7 min" in r.message
    f.write_text(json.dumps({"last_run_at": (now - timedelta(minutes=30)).isoformat()}))
    assert mon.check_backend_availability().key == "healthcheck_stale"
    f.write_text(json.dumps({"last_run_at": now.isoformat(), "consecutive_failures": 4,
                             "outage_started_at": (now - timedelta(minutes=4)).isoformat()}))
    assert mon.check_backend_availability().status == "CRITICAL"


def test_disk_check_runs():
    res = mon.check_disk()
    assert res and all(r.category == "disk" for r in res)
    assert res[0].details["used_percent"] >= 0


# ---------------------------------------------------------------------------------------------------------------
# Check-out anywhere
# ---------------------------------------------------------------------------------------------------------------



@pytest.mark.asyncio
@requires_db
async def test_checkout_outside_geofence_is_accepted_and_labelled(env, client, cleanup):
    cid, vid, emp = await checked_in_visit(client, env)
    r = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp,
                          json=fix(2500, 12) | {"idempotency_key": "co-far-1", "source": "REMINDER_NO"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "COMPLETED"
    assert body["check_out_gps_status"] == "OUTSIDE_RADIUS"
    assert 2400 < body["check_out_distance_m"] < 2600
    assert body["check_out_accuracy_m"] == 12 and body["check_out_source"] == "REMINDER_NO"
    logs = await checkout_logs(vid)
    assert len(logs) == 1 and logs[0].is_valid and logs[0].failure_reason == "CHECKOUT_OUTSIDE_RADIUS"
    assert float(logs[0].accuracy_m) == 12


@pytest.mark.asyncio
@requires_db
async def test_checkout_without_gps_and_with_poor_gps(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    r = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json={"captured_at": now_iso(), "idempotency_key": "co-nogps"})
    assert r.status_code == 200, r.text
    assert r.json()["check_out_gps_status"] == "GPS_UNAVAILABLE" and r.json()["check_out_distance_m"] is None
    logs = await checkout_logs(vid)
    assert len(logs) == 1 and logs[0].device_location is None

    _, vid2, emp2 = await checked_in_visit(client, env)
    r2 = await client.post(f"/api/v1/visits/{vid2}/check-out", headers=emp2, json=fix(10, 350))
    assert r2.status_code == 200 and r2.json()["check_out_gps_status"] == "POOR_ACCURACY"

    _, vid3, emp3 = await checked_in_visit(client, env)
    r3 = await client.post(f"/api/v1/visits/{vid3}/check-out", headers=emp3, json=fix(10, 8, mock=True))
    assert r3.status_code == 200 and r3.json()["check_out_gps_status"] == "MOCK_LOCATION"

    _, vid4, emp4 = await checked_in_visit(client, env)
    r4 = await client.post(f"/api/v1/visits/{vid4}/check-out", headers=emp4, json=fix(20, 8))
    assert r4.status_code == 200 and r4.json()["check_out_gps_status"] == "OK"


@pytest.mark.asyncio
@requires_db
async def test_checkout_is_idempotent_and_never_duplicates(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    body = fix(900, 15) | {"idempotency_key": "co-idem-1"}
    first = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json=body)
    assert first.status_code == 200, first.text
    # same key replayed (lost response) and an offline-queue copy with a different key: both 200, same visit
    again = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json=body)
    queued = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp,
                               json=fix(10, 5) | {"idempotency_key": "co-idem-2", "source": "OFFLINE_SYNC"})
    assert again.status_code == 200 and queued.status_code == 200
    assert again.json()["check_out_at"] == first.json()["check_out_at"] == queued.json()["check_out_at"]
    assert queued.json()["check_out_gps_status"] == "OUTSIDE_RADIUS"  # the first check-out wins, unchanged
    assert len(await checkout_logs(vid)) == 1


@pytest.mark.asyncio
@requires_db
async def test_concurrent_checkouts_complete_once(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    rs = await asyncio.gather(*[
        client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json=fix(30, 10) | {"idempotency_key": f"race-{i}"})
        for i in range(4)
    ])
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert len(await checkout_logs(vid)) == 1
    assert (await visit_row(vid)).status == VisitStatus.COMPLETED


@pytest.mark.asyncio
@requires_db
async def test_checkout_requires_checkin_and_ownership(env, client, cleanup):
    cid = await make_customer(env, located=True)
    emp = hdr(env["ua"].id)
    v = await client.post("/api/v1/visits/ad-hoc", headers=emp, json={"customer_id": str(cid), "adhoc_reason": "Cheque Bounce"})
    vid = v.json()["id"]
    r = await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json=fix(5, 5))
    assert r.status_code == 400 and ecode(r) == "CHECKIN_REQUIRED"
    _, vid2, _ = await checked_in_visit(client, env)
    other = await client.post(f"/api/v1/visits/{vid2}/check-out", headers=hdr(env["uc"].id), json=fix(5, 5))
    assert other.status_code in (403, 404)
    assert (await visit_row(vid2)).status == VisitStatus.IN_PROGRESS


@pytest.mark.asyncio
@requires_db
async def test_checkin_geofence_is_unchanged(env, client, cleanup):
    cid = await make_customer(env, located=True)
    emp = hdr(env["ua"].id)
    v = await client.post("/api/v1/visits/ad-hoc", headers=emp, json={"customer_id": str(cid), "adhoc_reason": "Cheque Bounce"})
    r = await client.post(f"/api/v1/visits/{v.json()['id']}/check-in", headers=emp, json=fix(300, 10))
    assert r.status_code == 422 and ecode(r) == "GEO_VERIFICATION_FAILED"


# ---------------------------------------------------------------------------------------------------------------
# Reminders: open visits + YES/NO audit
# ---------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
@requires_db
async def test_open_visits_lists_only_my_checked_in_visits_from_any_day(env, client, cleanup):
    _, vid_open, emp = await checked_in_visit(client, env)
    _, vid_done, _ = await checked_in_visit(client, env)
    await client.post(f"/api/v1/visits/{vid_done}/check-out", headers=emp, json=fix(5, 5))
    _, vid_other, _ = await checked_in_visit(client, env, user="ub")
    async with AsyncSessionLocal() as s:  # an open visit from three days ago still counts
        row = (await s.execute(select(Visit).where(Visit.id == uuid.UUID(vid_open)))).scalar_one()
        row.check_in_at = datetime.now(timezone.utc) - timedelta(days=3)
        row.scheduled_at = row.check_in_at
        await s.commit()
    r = await client.get("/api/v1/visits/me/open", headers=emp)
    assert r.status_code == 200, r.text
    ids = [v["id"] for v in r.json()]
    assert vid_open in ids and vid_done not in ids and vid_other not in ids
    assert r.headers["X-Checkout-Reminder-Minutes"] == str(settings.checkout_reminder_interval_minutes)


@pytest.mark.asyncio
@requires_db
async def test_presence_yes_no_audit_and_idempotency(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    url = f"/api/v1/visits/{vid}/presence-confirmations"
    yes = {"response": "YES", "responded_at": now_iso(), "prompted_at": now_iso(-30), "source": "NOTIFICATION",
           "reminder_seq": 1, "idempotency_key": "pres-yes-1", "latitude": LAT, "longitude": LON, "accuracy_m": 9}
    r = await client.post(url, headers=emp, json=yes)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["reminders_active"] is True and j["visit_status"] == "IN_PROGRESS"
    nxt = datetime.fromisoformat(j["next_reminder_at"])
    assert timedelta(minutes=19) < nxt - datetime.now(timezone.utc) <= timedelta(minutes=20, seconds=5)
    assert j["confirmation"]["distance_from_outlet_m"] is not None
    # replay (offline queue) -> same row
    r2 = await client.post(url, headers=emp, json=yes)
    assert r2.status_code == 201 and r2.json()["confirmation"]["id"] == j["confirmation"]["id"]
    no = {"response": "NO", "responded_at": now_iso(), "source": "APP_OPEN", "reminder_seq": 2, "idempotency_key": "pres-no-2"}
    r3 = await client.post(url, headers=emp, json=no)
    assert r3.status_code == 201 and r3.json()["next_reminder_at"] is None and r3.json()["reminders_active"] is True
    # the app then checks out; a late answer for the closed visit says "stop reminding"
    await client.post(f"/api/v1/visits/{vid}/check-out", headers=emp, json=fix(800, 10) | {"source": "REMINDER_NO"})
    late = await client.post(url, headers=emp, json=yes | {"idempotency_key": "pres-late-3", "responded_at": now_iso(1)})
    assert late.status_code == 201 and late.json()["reminders_active"] is False and late.json()["next_reminder_at"] is None
    lst = await client.get(url, headers=hdr(env["admin"].id, Role.ADMIN))
    assert lst.status_code == 200 and [x["response"] for x in lst.json()] == ["YES", "NO", "YES"]
    assert lst.json()[2]["visit_status_at_receipt"] == "COMPLETED"


@pytest.mark.asyncio
@requires_db
async def test_presence_validation_and_access(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    url = f"/api/v1/visits/{vid}/presence-confirmations"
    good = {"response": "YES", "responded_at": now_iso(), "idempotency_key": "pres-acc-1"}
    assert (await client.post(url, headers=emp, json=good | {"response": "MAYBE"})).status_code == 422
    other = await client.post(url, headers=hdr(env["uc"].id), json=good)
    assert other.status_code in (403, 404)
    admin = await client.post(url, headers=hdr(env["admin"].id, Role.ADMIN), json=good)
    assert admin.status_code == 403
    async with AsyncSessionLocal() as s:
        n = (await s.execute(select(func.count(VisitPresenceConfirmation.id)).where(
            VisitPresenceConfirmation.visit_id == uuid.UUID(vid)))).scalar_one()
    assert n == 0


# ---------------------------------------------------------------------------------------------------------------
# Late outlet-photo uploads (retry queue)
# ---------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
@requires_db
async def test_late_upload_is_stored_for_review_never_auto_accepted(env, client, monkeypatch):
    monkeypatch.setattr(settings, "outlet_proof_first_location_auto_accept", True)
    cid = await make_customer(env)  # no location: a LIVE proof would be auto-accepted
    key = f"late-{uuid.uuid4().hex}"
    r = await upload(client, hdr(env["ua"].id), make_image(3401), customer_id=cid, captured=iso_now(-45 * 60), key=key)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["status"] == "PENDING" and j["auto_accepted"] is False
    assert 2690 <= j["upload_delay_s"] <= 2710
    # the retry of the same capture returns the stored proof (no duplicate)
    again = await upload(client, hdr(env["ua"].id), make_image(3401), customer_id=cid, captured=iso_now(-46 * 60), key=key)
    assert again.status_code == 201 and again.json()["id"] == j["id"]
    async with AsyncSessionLocal() as s:
        n = (await s.execute(select(func.count(OutletProof.id)).where(OutletProof.customer_id == cid))).scalar_one()
    assert n == 1
    # a LIVE proof for another unlocated outlet is still auto-accepted (behaviour unchanged)
    cid2 = await make_customer(env)
    live = await upload(client, hdr(env["ua"].id), make_image(3402), customer_id=cid2)
    assert live.status_code == 201 and live.json()["auto_accepted"] is True and live.json()["upload_delay_s"] is None


@pytest.mark.asyncio
@requires_db
async def test_late_upload_limits(env, client, monkeypatch):
    cid = await make_customer(env)
    too_old = await upload(client, hdr(env["ua"].id), make_image(3403), customer_id=cid,
                           captured=iso_now(-(settings.outlet_proof_late_upload_max_age_hours * 3600 + 60)))
    assert too_old.status_code == 422 and ecode(too_old) == "OUTLET_PROOF_STALE_CAPTURE"
    # new outlets (no customer_id) still need a live photo
    new_outlet = await upload(client, hdr(env["ua"].id), make_image(3404), captured=iso_now(-600))
    assert new_outlet.status_code == 422 and ecode(new_outlet) == "OUTLET_PROOF_STALE_CAPTURE"
    monkeypatch.setattr(settings, "outlet_proof_late_upload_max_age_hours", 0)
    off = await upload(client, hdr(env["ua"].id), make_image(3405), customer_id=cid, captured=iso_now(-600))
    assert off.status_code == 422 and ecode(off) == "OUTLET_PROOF_STALE_CAPTURE"


# ---------------------------------------------------------------------------------------------------------------
# Alerts: dedup, escalation, resolution, acknowledgement, API
# ---------------------------------------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def alert_key():
    key = f"test_{uuid.uuid4().hex[:10]}"
    yield key
    async with AsyncSessionLocal() as s:
        await s.execute(delete(SystemAlert).where(SystemAlert.alert_key == key))
        await s.execute(delete(Notification).where(Notification.type == NotificationType.SYSTEM_ALERT,
                                                   Notification.message.like(f"%{key}%")))
        await s.commit()


async def notif_count(user_id, key) -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.count(Notification.id)).where(
            Notification.user_id == user_id, Notification.type == NotificationType.SYSTEM_ALERT,
            Notification.message.like(f"%{key}%")))).scalar_one()


@pytest.mark.asyncio
@requires_db
async def test_alert_lifecycle_dedup_escalation_resolution(env, alert_key):
    admin_id = env["admin"].id
    warn = mon.CheckResult(alert_key, "test", "WARNING", "Test thing degraded", f"degraded {alert_key}", "fix it")
    async with AsyncSessionLocal() as s:
        a1 = await mon.apply_result(s, warn)
        a2 = await mon.apply_result(s, warn)
        a3 = await mon.apply_result(s, warn)
    assert a1.id == a2.id == a3.id and a3.occurrences == 3
    assert await notif_count(admin_id, alert_key) == 1           # one notification for one ongoing incident
    crit = mon.CheckResult(alert_key, "test", "CRITICAL", "Test thing down", f"down {alert_key}")
    async with AsyncSessionLocal() as s:
        a4 = await mon.apply_result(s, crit)
        await mon.apply_result(s, crit)
    assert a4.id == a1.id and a4.severity == "CRITICAL"
    assert await notif_count(admin_id, alert_key) == 2           # escalation notifies once
    async with AsyncSessionLocal() as s:
        await mon.apply_result(s, mon.CheckResult(alert_key, "test", "OK", "fine", "fine"))
        rows = (await s.execute(select(SystemAlert).where(SystemAlert.alert_key == alert_key))).scalars().all()
    assert len(rows) == 1 and rows[0].status == "RESOLVED" and rows[0].resolved_at is not None
    async with AsyncSessionLocal() as s:                        # recurrence = a NEW incident
        a5 = await mon.apply_result(s, warn)
    assert a5.id != a1.id and await notif_count(admin_id, alert_key) == 3
    async with AsyncSessionLocal() as s:                        # UNKNOWN never resolves or opens anything
        await mon.apply_result(s, mon.CheckResult(alert_key, "test", "UNKNOWN", "?", "?"))
        open_rows = (await s.execute(select(SystemAlert).where(
            SystemAlert.alert_key == alert_key, SystemAlert.status != "RESOLVED"))).scalars().all()
    assert len(open_rows) == 1


@pytest.mark.asyncio
@requires_db
async def test_alert_api_and_acknowledge(env, client, alert_key):
    async with AsyncSessionLocal() as s:
        a = await mon.apply_result(s, mon.CheckResult(alert_key, "test", "CRITICAL", "Crit", f"crit {alert_key}"))
    admin = hdr(env["admin"].id, Role.ADMIN)
    emp = hdr(env["ua"].id)
    assert (await client.get("/api/v1/monitoring/alerts", headers=emp)).status_code == 403
    assert (await client.get("/api/v1/monitoring/status", headers=emp)).status_code == 403
    lst = await client.get("/api/v1/monitoring/alerts", headers=admin)
    assert lst.status_code == 200 and any(x["alert_key"] == alert_key for x in lst.json())
    ack = await client.post(f"/api/v1/monitoring/alerts/{a.id}/acknowledge", headers=admin)
    assert ack.status_code == 200 and ack.json()["status"] == "ACKNOWLEDGED"
    async with AsyncSessionLocal() as s:  # still failing: stays acknowledged, no new notification
        again = await mon.apply_result(s, mon.CheckResult(alert_key, "test", "CRITICAL", "Crit", f"crit {alert_key}"))
    assert again.status == "ACKNOWLEDGED" and await notif_count(env["admin"].id, alert_key) == 1
    st = await client.get("/api/v1/monitoring/status?refresh=true", headers=admin)
    assert st.status_code == 200, st.text
    j = st.json()
    assert j["overall"] in ("OK", "WARNING", "CRITICAL") and j["checks"]
    assert {c["category"] for c in j["checks"]} >= {"database", "backend", "uploads", "backup", "disk", "visits"}
    assert j["push_notifications"].startswith(("NOT_CONFIGURED", "CONFIGURED"))


@pytest.mark.asyncio
@requires_db
async def test_stale_visit_check_counts_old_open_visits(env, client, cleanup):
    _, vid, emp = await checked_in_visit(client, env)
    async with AsyncSessionLocal() as s:
        before = next(r for r in await mon.check_stale_visits(s) if r.key == "stale_visits").details["count"]
        row = (await s.execute(select(Visit).where(Visit.id == uuid.UUID(vid)))).scalar_one()
        row.check_in_at = datetime.now(timezone.utc) - timedelta(hours=settings.monitoring_stale_visit_hours + 1)
        await s.commit()
        res = next(r for r in await mon.check_stale_visits(s) if r.key == "stale_visits")
    assert res.status == "WARNING" and res.details["count"] == before + 1
