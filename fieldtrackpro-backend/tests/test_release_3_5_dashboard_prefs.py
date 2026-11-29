"""
Release 3.5: per-user dashboard layout, and the Tally status reporting the ACTIVE agent (the one the monitor checks).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.sync_agent import SyncAgent
from app.models.user import Role, User
from tests.conftest import requires_db


def tok(u):
    return {"Authorization": f"Bearer {create_access_token(subject=str(u.id), role=u.role.value)}"}


@pytest_asyncio.fixture
async def users():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        mk = lambda r, n: User(email=f"{n}_dp_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=r, is_active=True)
        a, b, acct = mk(Role.ADMIN, "a"), mk(Role.ADMIN, "b"), mk(Role.ACCOUNTANT, "acct")
        s.add_all([a, b, acct])
        await s.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield {"c": c, "a": a, "b": b, "acct": acct, "tag": tag}


LAYOUT = {"version": 1, "kpis": [{"id": "sales", "visible": True}, {"id": "outstanding", "visible": False}],
          "sections": [{"id": "ageing", "visible": True}, {"id": "targets", "visible": True}]}


@requires_db
@pytest.mark.asyncio
async def test_layout_is_saved_per_user_and_resets(users):
    c, a, b = users["c"], users["a"], users["b"]
    assert (await c.get("/api/v1/dashboard/preferences", headers=tok(a))).json()["layout"] is None   # default
    r = await c.put("/api/v1/dashboard/preferences", json={"layout": LAYOUT}, headers=tok(a))
    assert r.status_code == 200, r.text
    got = (await c.get("/api/v1/dashboard/preferences", headers=tok(a))).json()["layout"]          # survives a new request
    assert got["kpis"] == LAYOUT["kpis"] and got["sections"] == LAYOUT["sections"]
    assert (await c.get("/api/v1/dashboard/preferences", headers=tok(b))).json()["layout"] is None   # not shared
    # update replaces; duplicate ids are dropped (first kept)
    dup = {**LAYOUT, "sections": [{"id": "ageing", "visible": False}, {"id": "ageing", "visible": True}]}
    assert (await c.put("/api/v1/dashboard/preferences", json={"layout": dup}, headers=tok(a))).json()["layout"]["sections"] == [
        {"id": "ageing", "visible": False}]
    assert (await c.delete("/api/v1/dashboard/preferences", headers=tok(a))).status_code == 204
    assert (await c.get("/api/v1/dashboard/preferences", headers=tok(a))).json()["layout"] is None
    assert (await c.delete("/api/v1/dashboard/preferences", headers=tok(a))).status_code == 204       # idempotent


@requires_db
@pytest.mark.asyncio
async def test_layout_validation_and_roles(users):
    c = users["c"]
    bad = {"layout": {"version": 1, "kpis": [{"id": "<script>", "visible": True}], "sections": []}}
    assert (await c.put("/api/v1/dashboard/preferences", json=bad, headers=tok(users["a"]))).status_code == 422
    too_many = {"layout": {"version": 1, "kpis": [{"id": f"k{i}", "visible": True} for i in range(61)], "sections": []}}
    assert (await c.put("/api/v1/dashboard/preferences", json=too_many, headers=tok(users["a"]))).status_code == 422
    # the read-only accountant may still arrange her own dashboard
    assert (await c.put("/api/v1/dashboard/preferences", json={"layout": LAYOUT}, headers=tok(users["acct"]))).status_code == 200
    assert (await c.get("/api/v1/dashboard/preferences")).status_code == 401


@requires_db
@pytest.mark.asyncio
async def test_tally_status_reports_the_active_agent(users):
    """A deactivated agent updated more recently must not hide the real (active) agent's state."""
    from app.services.tally_sync_service import get_integration_status
    tag = users["tag"]
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as s:
        # make our two agents the only ones considered: park existing active agents for the test
        from sqlalchemy import select, update
        prev = [i for (i,) in (await s.execute(select(SyncAgent.id).where(SyncAgent.is_active.is_(True)))).all()]
        if prev:
            await s.execute(update(SyncAgent).where(SyncAgent.id.in_(prev)).values(is_active=False))
        active = SyncAgent(name=f"Active {tag}", is_active=True, last_heartbeat_at=now - timedelta(days=3),
                           api_key_hash=f"h1{tag}", tally_status="ONLINE", updated_at=now - timedelta(days=3))
        old = SyncAgent(name=f"Retired {tag}", is_active=False, last_heartbeat_at=now, api_key_hash=f"h2{tag}",
                        tally_status="ONLINE", updated_at=now)
        s.add(active)
        await s.flush()
        s.add(old)
        await s.commit()
        try:
            st = await get_integration_status(s)
            assert st.agent_name == f"Active {tag}"
            assert st.agent_status == "OFFLINE" and st.sync_state == "OFFLINE" and st.is_connected is False
        finally:
            await s.execute(delete(SyncAgent).where(SyncAgent.name.in_([f"Active {tag}", f"Retired {tag}"])))
            if prev:
                await s.execute(update(SyncAgent).where(SyncAgent.id.in_(prev)).values(is_active=True))
            await s.commit()
