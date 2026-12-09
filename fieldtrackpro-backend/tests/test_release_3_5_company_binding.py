"""
Release 3.5 audit fixes (10 Dec 2026).

B2 - the Tally company routes need an ADMIN token (they returned company GUIDs and per-company money totals to anyone).
B1 - an agent's company BINDING (sync_agents.bound_company_guid) is not what it last reported:
     * the live SGRG Services agent reported SGRG Technologies (status WRONG_COMPANY) while Technologies was open in
       Tally; that must neither re-bind it nor lock it out of its own company;
     * an agent refusing the open company never binds on that heartbeat;
     * an admin can re-bind an agent to a REGISTERED company (no SQL on production).
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.sync_agent import SyncAgent
from app.models.tally_company import TallyCompany
from app.models.user import Role, User
from tests.conftest import requires_db

BASE = "/api/v1/integrations/tally"


@pytest_asyncio.fixture
async def env():
    tag = uuid.uuid4().hex[:8]
    services = f"{tag}51-0000-4000-8000-000000000051"
    tech = f"{tag}7e-0000-4000-8000-00000000007e"
    async with AsyncSessionLocal() as s:
        admin = User(email=f"admin_bind_{tag}@fieldtrack.test", password_hash=hash_password("Admin123!"),
                     role=Role.ADMIN, is_active=True)
        emp = User(email=f"emp_bind_{tag}@fieldtrack.test", password_hash=hash_password("Emp12345!"),
                   role=Role.EMPLOYEE, is_active=True)
        s.add_all([admin, emp])
        await s.commit()
        h = {"Authorization": f"Bearer {create_access_token(subject=str(admin.id), role=Role.ADMIN.value)}"}
        he = {"Authorization": f"Bearer {create_access_token(subject=str(emp.id), role=Role.EMPLOYEE.value)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        reg = await c.post(f"{BASE}/agents", json={"name": f"BIND{tag}", "organization_id": "o"}, headers=h)
        assert reg.status_code == 201, reg.text
        agent = {"X-Agent-Id": reg.json()["agent"]["id"], "X-Agent-Key": reg.json()["api_key"]}
        yield {"c": c, "h": h, "he": he, "agent": agent, "id": reg.json()["agent"]["id"],
               "services": services, "tech": tech, "tag": tag}
    async with AsyncSessionLocal() as s:
        await s.execute(delete(TallyCompany).where(TallyCompany.guid.in_([services, tech])))
        await s.commit()


async def hb(e, guid, status="ONLINE", name=None):
    r = await e["c"].post(f"{BASE}/heartbeat", headers=e["agent"], json={
        "agent_version": "3.0.0", "tally_status": status, "company_name": name or guid, "company_guid": guid})
    assert r.status_code == 200, r.text


async def agent_row(e) -> SyncAgent:
    async with AsyncSessionLocal() as s:
        return await s.get(SyncAgent, uuid.UUID(e["id"]))


async def vouchers(e, company, status):
    r = await e["c"].post(f"{BASE}/sync/vouchers", headers=e["agent"],
                          json={"batch_id": str(uuid.uuid4()), "company_guid": company, "vouchers": []})
    assert r.status_code == status, r.text


# --- B2 -------------------------------------------------------------------------------------------------------------

@requires_db
@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/companies", "/companies/brand-summary"])
async def test_company_routes_need_an_admin(env, path):
    c = env["c"]
    assert (await c.get(BASE + path)).status_code == 401
    assert (await c.get(BASE + path, headers=env["he"])).status_code == 403
    assert (await c.get(BASE + path, headers=env["agent"])).status_code == 401
    assert (await c.get(BASE + path, headers=env["h"])).status_code == 200


# --- B1 -------------------------------------------------------------------------------------------------------------

@requires_db
@pytest.mark.asyncio
async def test_wrong_company_heartbeat_neither_binds_nor_locks_out(env):
    e = env
    # an agent that itself refuses the open company never binds on that heartbeat
    await hb(e, e["tech"], status="WRONG_COMPANY")
    a = await agent_row(e)
    assert a.bound_company_guid is None and a.tally_company_guid == e["tech"]
    # its first healthy heartbeat binds it
    await hb(e, e["services"], name="SGRG SERVICES")
    assert (await agent_row(e)).bound_company_guid == e["services"]
    # Technologies opened in Tally again: reported changes, binding does not, the mismatch is shown to the admin
    await hb(e, e["tech"], status="WRONG_COMPANY", name="SGRG TECHNOLOGIES")
    a = await agent_row(e)
    assert a.bound_company_guid == e["services"]
    assert a.tally_company_guid == e["tech"] and a.tally_company_name == "SGRG TECHNOLOGIES"
    assert a.health["company_mismatch"]["reported"] == e["tech"]
    # ...and the agent is NOT locked out of its own company; another company's batch is refused
    await vouchers(e, e["services"], 200)
    await vouchers(e, e["tech"], 409)
    # Services open again: the mismatch note goes away
    await hb(e, e["services"], name="SGRG SERVICES")
    a = await agent_row(e)
    assert "company_mismatch" not in (a.health or {}) and a.bound_company_guid == e["services"]


@requires_db
@pytest.mark.asyncio
async def test_multiple_companies_heartbeat_does_not_bind(env):
    e = env
    await hb(e, e["tech"], status="MULTIPLE_COMPANIES")
    assert (await agent_row(e)).bound_company_guid is None


@requires_db
@pytest.mark.asyncio
async def test_unbound_agent_binds_to_its_first_batch(env):
    e = env
    await vouchers(e, e["services"], 200)
    assert (await agent_row(e)).bound_company_guid == e["services"]
    await vouchers(e, e["tech"], 409)


@requires_db
@pytest.mark.asyncio
async def test_admin_rebinds_an_agent_to_a_registered_company(env):
    e = env
    c = e["c"]
    await hb(e, e["tech"], name="SGRG TECHNOLOGIES")  # wrongly bound to Technologies
    assert (await agent_row(e)).bound_company_guid == e["tech"]
    url = f"{BASE}/agents/{e['id']}/company"
    assert (await c.patch(url, json={"company_guid": e["services"]})).status_code == 401
    assert (await c.patch(url, json={"company_guid": e["services"]}, headers=e["he"])).status_code == 403
    # an unregistered company is refused
    r = await c.patch(url, json={"company_guid": e["services"]}, headers=e["h"])
    assert r.status_code == 422, r.text
    r = await c.post(f"{BASE}/companies", headers=e["h"], json={"guid": e["services"], "name": f"SGRG SERVICES {e['tag']}"})
    assert r.status_code == 201, r.text
    r = await c.patch(url, json={"company_guid": e["services"]}, headers=e["h"])
    assert r.status_code == 200, r.text
    assert r.json()["bound_company_guid"] == e["services"]
    await vouchers(e, e["services"], 200)
    await vouchers(e, e["tech"], 409)


@requires_db
@pytest.mark.asyncio
async def test_registration_with_a_company_binds_it(env):
    e = env
    r = await e["c"].post(f"{BASE}/agents", headers=e["h"], json={
        "name": f"BIND2{e['tag']}", "organization_id": "o", "tally_company_guid": e["services"],
        "tally_company_name": "SGRG SERVICES"})
    assert r.status_code == 201, r.text
    assert r.json()["agent"]["bound_company_guid"] == e["services"]
    async with AsyncSessionLocal() as s:
        await s.execute(delete(SyncAgent).where(SyncAgent.id == uuid.UUID(r.json()["agent"]["id"])))
        await s.commit()
