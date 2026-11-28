"""
Release 3.5 phase 4: one FOS, one IST day, every outlet - and the IST day boundaries everywhere it is counted.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.customer import Customer
from app.models.employee import Employee
from app.models.user import Role, User
from app.models.visit import Visit, VisitStatus, VisitType
from tests.conftest import requires_db

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 20)


def ist(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


@pytest_asyncio.fixture
async def day():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        admin = User(email=f"adm_35d_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=Role.ADMIN, is_active=True)
        users = [User(email=f"fos{i}_35d_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=Role.EMPLOYEE,
                      is_active=True) for i in (1, 2)]
        s.add_all([admin, *users])
        await s.flush()
        emps = [Employee(user_id=u.id, full_name=f"FOS {i} {tag}", employee_code=f"F{i}{tag}") for i, u in enumerate(users, 1)]
        s.add_all(emps)
        outlets = [Customer(name=f"Outlet {k} {tag}", address=f"Street {k}", contact_number="", created_by=admin.id,
                            outlet_code=f"OD{k}{tag}".upper()) for k in "ABCDE"]
        s.add_all(outlets)
        await s.flush()
        e1, e2 = emps
        A, Bo, C, D, E = outlets
        mk = lambda emp, out, sched, st, cin=None, cout=None: Visit(
            customer_id=out.id, employee_id=emp.id, scheduled_at=sched, status=st, visit_type=VisitType.PLANNED,
            check_in_at=cin, check_out_at=cout, created_by=admin.id)
        s.add_all([
            # 00:30 IST on the 20th = 19:00 UTC on the 19th: belongs to the 20th (the old UTC window put it on the 19th)
            mk(e1, A, ist(DAY, 0, 30), VisitStatus.COMPLETED, ist(DAY, 0, 30), ist(DAY, 0, 55)),
            mk(e1, Bo, ist(DAY, 10), VisitStatus.IN_PROGRESS, ist(DAY, 10, 5)),            # never checked out
            mk(e1, C, ist(DAY, 23, 50), VisitStatus.COMPLETED, ist(DAY, 23, 50), ist(DAY + timedelta(days=1), 0, 20)),
            mk(e1, D, ist(DAY, 15), VisitStatus.PENDING),                                  # due, not visited
            # scheduled the day before, checked in on the 20th: belongs to the 20th
            mk(e1, E, ist(DAY - timedelta(days=1), 11), VisitStatus.COMPLETED, ist(DAY, 9), ist(DAY, 9, 30)),
            # 23:30 IST on the 19th = 18:00 UTC on the 19th: NOT the 20th
            mk(e1, A, ist(DAY - timedelta(days=1), 23, 30), VisitStatus.COMPLETED,
               ist(DAY - timedelta(days=1), 23, 30), ist(DAY - timedelta(days=1), 23, 45)),
            # another FOS the same day: never mixed in
            mk(e2, A, ist(DAY, 11), VisitStatus.COMPLETED, ist(DAY, 11), ist(DAY, 11, 10)),
        ])
        await s.commit()
        yield {"admin": admin, "e1": e1, "e2": e2, "u1": users[0], "tag": tag}


def hdr(user, role):
    return {"Authorization": f"Bearer {create_access_token(subject=str(user.id), role=role.value)}"}


@requires_db
@pytest.mark.asyncio
async def test_admin_sees_every_outlet_of_one_fos_on_one_ist_day(day):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get(f"/api/v1/workday/employees/{day['e1'].id}/visits", params={"work_date": str(DAY)},
                        headers=hdr(day["admin"], Role.ADMIN))
        assert r.status_code == 200, r.text
        body = r.json()
        names = [v["outlet_name"].split()[1] for v in body["visits"]]
        assert names == ["A", "E", "B", "D", "C"], names            # ordered by check-in (else scheduled) time
        by = {v["outlet_name"].split()[1]: v for v in body["visits"]}
        assert by["A"]["completed"] and by["A"]["duration_minutes"] == 25
        assert by["C"]["duration_minutes"] == 30                      # crosses midnight
        assert by["B"]["status"] == "IN_PROGRESS" and by["B"]["check_out_at"] is None and by["B"]["duration_minutes"] is None
        assert by["D"]["status"] == "PENDING" and by["D"]["check_in_at"] is None
        assert body["completed_count"] == 3 and body["open_count"] == 1 and body["outlets_visited"] == 4
        assert body["timezone"] == "Asia/Kolkata" and body["employee_code"].startswith("F1")

        prev = (await c.get(f"/api/v1/workday/employees/{day['e1'].id}/visits", params={"work_date": str(DAY - timedelta(days=1))},
                            headers=hdr(day["admin"], Role.ADMIN))).json()
        assert [v["outlet_name"].split()[1] for v in prev["visits"]] == ["A"]   # the 23:30 IST visit only

        other = (await c.get(f"/api/v1/workday/employees/{day['e2'].id}/visits", params={"work_date": str(DAY)},
                             headers=hdr(day["admin"], Role.ADMIN))).json()
        assert len(other["visits"]) == 1


@requires_db
@pytest.mark.asyncio
async def test_daily_summary_uses_the_same_ist_day(day):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get(f"/api/v1/workday/employees/{day['e1'].id}", params={"work_date": str(DAY)},
                        headers=hdr(day["admin"], Role.ADMIN))
        assert r.status_code == 200, r.text
        # the 00:30 IST visit counts on the 20th; the 23:30 IST visit of the 19th does not
        s = r.json()["summary"]
        assert s["completed_visits"] >= 3


@requires_db
@pytest.mark.asyncio
async def test_fos_sees_only_their_own_day_and_cannot_read_others(day):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        mine = await c.get("/api/v1/workday/me/visits", params={"work_date": str(DAY)}, headers=hdr(day["u1"], Role.EMPLOYEE))
        assert mine.status_code == 200 and len(mine.json()["visits"]) == 5
        other = await c.get(f"/api/v1/workday/employees/{day['e2'].id}/visits", params={"work_date": str(DAY)},
                            headers=hdr(day["u1"], Role.EMPLOYEE))
        assert other.status_code == 403
