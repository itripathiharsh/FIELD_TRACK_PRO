"""
Tally Integration API Router — /api/v1/integrations/tally

Provides secure endpoints for local Tally Sync Agent bridge service:
- Admin management & agent provisioning
- Agent heartbeat and liveness
- Idempotent batch synchronization of Customers, Invoices, and Payments
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps.agent_auth import AuthenticatedAgent, authenticate_agent
from app.core.deps.auth import CurrentUser, _get_user_from_token, require_role
from app.database import get_async_session
from app.exceptions.custom import ForbiddenException, UnauthorizedException
from app.models.employee import Employee
from app.models.sync_agent import SyncAgent
from app.models.user import Role, User
from app.schemas.tally_sync import (
    CustomerSyncBatch,
    HeartbeatRequest,
    HeartbeatResponse,
    InvoiceSyncBatch,
    PaymentSyncBatch,
    SyncAgentCreate,
    SyncAgentRead,
    SyncAgentRegistrationResponse,
    SyncResultResponse,
    TallyAuditLogListResponse,
    TallyIntegrationStatusResponse,
)
from app.schemas.tally_writeback import (
    TallyWritebackAckRequest,
    TallyWritebackActionResponse,
    TallyWritebackFailRequest,
    TallyWritebackJobRead,
)
from app.schemas.tally_sync_v2 import (
    BillsSyncBatch,
    LedgerSyncBatch,
    ManifestSyncBatch,
    ReconcileBatch,
    ReconcileResult,
    V2SyncResult,
    VoucherSyncBatch,
)
from app.services import (
    tally_audit_service,
    tally_reconciliation,
    tally_sync_service,
    tally_v2_sync,
    tally_writeback_service,
)


router = APIRouter(prefix="/integrations/tally", tags=["tally-integration"])

DbSession = Annotated[AsyncSession, Depends(get_async_session)]
AdminOnly = Depends(require_role(Role.ADMIN))


_optional_bearer = HTTPBearer(auto_error=False)


async def require_admin_or_agent(
    request: Request,
    session: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
) -> None:
    """Allow either an authenticated ADMIN (JWT) or an authenticated Sync Agent (X-Agent-* headers)."""
    if request.headers.get("X-Agent-Id") or request.headers.get("X-Agent-Key"):
        await authenticate_agent(
            session, request, request.headers.get("X-Agent-Id"), request.headers.get("X-Agent-Key")
        )
        return
    if credentials is None:
        raise UnauthorizedException("Authentication required")
    user = await _get_user_from_token(credentials, session)
    # The read-only ACCOUNTANT may READ the integration status; every write stays Administrator-only.
    if not (user.is_admin or (user.role == Role.ACCOUNTANT and request.method.upper() in ("GET", "HEAD"))):
        raise ForbiddenException("Access restricted to Administrators")


# ---------------------------------------------------------------------------
# Admin Agent Management
# ---------------------------------------------------------------------------

@router.post(
    "/agents",
    response_model=SyncAgentRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminOnly],
)
async def register_sync_agent(data: SyncAgentCreate, session: DbSession):
    """
    Register a new local Tally Sync Agent.
    Generates and returns the one-time raw secret API key for agent configuration.
    """
    agent, raw_key = await tally_sync_service.register_agent(data, session)
    return SyncAgentRegistrationResponse(
        agent=SyncAgentRead.model_validate(agent),
        api_key=raw_key,
    )


@router.get("/agents", response_model=list[SyncAgentRead], dependencies=[AdminOnly])
async def list_sync_agents(session: DbSession):
    """List all registered Tally Sync Agents."""
    stmt = select(SyncAgent).order_by(SyncAgent.created_at.desc())
    agents = (await session.execute(stmt)).scalars().all()
    return [SyncAgentRead.model_validate(a) for a in agents]


class AgentCompanyBind(BaseModel):
    company_guid: str


@router.patch("/agents/{agent_id}/company", response_model=SyncAgentRead, dependencies=[AdminOnly])
async def bind_agent_company(agent_id: uuid.UUID, body: AgentCompanyBind, session: DbSession,
                             current_user: CurrentUser):
    """3.5: (re)binds an agent to a REGISTERED Tally company - the admin's way out when an agent got bound to the
    wrong company. A heartbeat never changes the binding; this is audited in the server log."""
    import logging
    from app.models.tally_company import TallyCompany
    agent = await session.get(SyncAgent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    guid = body.company_guid.strip()
    company = await session.get(TallyCompany, guid) if guid else None
    if company is None:
        raise HTTPException(status_code=422, detail="Register the company first (POST /integrations/tally/companies)")
    before = agent.bound_company_guid
    agent.bound_company_guid = company.guid
    health = dict(agent.health or {})
    if health.pop("company_mismatch", None) is not None:
        agent.health = health
    await session.commit()
    await session.refresh(agent)
    logging.getLogger(__name__).warning("event=agent_company_rebound agent_id=%s before=%s after=%s by_user=%s",
                                        agent.id, before, company.guid, current_user.id)
    return SyncAgentRead.model_validate(agent)


@router.get(
    "/status",
    response_model=TallyIntegrationStatusResponse,
    dependencies=[Depends(require_admin_or_agent)],
)
async def get_tally_status(session: DbSession):
    """
    Get live Tally integration connectivity, company, and sync statistics.
    Restricted to Administrators and the Sync Agent (employees have no access).
    """
    return await tally_sync_service.get_integration_status(session)


@router.get(
    "/audit-logs",
    response_model=TallyAuditLogListResponse,
    dependencies=[AdminOnly],
)
async def get_tally_audit_logs(
    session: DbSession,
    direction: Optional[str] = Query(None, description="Filter by direction: READ or WRITE"),
    status: Optional[str] = Query(None, description="Filter by status: SUCCESS, FAILED, PARTIAL, PENDING, PROCESSING"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type: CUSTOMERS, INVOICES, PAYMENTS"),
    start_date: Optional[datetime] = Query(None, description="Start datetime ISO filter"),
    end_date: Optional[datetime] = Query(None, description="End datetime ISO filter"),
    sort_order: Optional[str] = Query("desc", description="Sort order: desc or asc"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    """
    Retrieve unified chronological audit log of all Tally READ and WRITE operations.
    Combines persistent read audit logs with live writeback queue records.
    Restricted to Administrators.
    """
    return await tally_audit_service.get_audit_logs(
        session=session,
        direction=direction,
        status=status,
        entity_type=entity_type,
        start_date=start_date,
        end_date=end_date,
        sort_order=sort_order,
        skip=skip,
        limit=limit,
    )


# ---------------------------------------------------------------------------
# Agent Communication Endpoints (Authenticated by X-Agent-Id + X-Agent-Key)
# ---------------------------------------------------------------------------

@router.get("/capabilities")
async def agent_capabilities(agent: AuthenticatedAgent):
    """Release 2.2.0: what this backend guarantees to the agent. `history_safe` = Tally rows dated before the
    reporting floor (historical financial years) cannot create pending-close reporting periods (B1), are kept
    out of live screens / BI / ageing (B4), and bill due dates are matched on date when bill names repeat (B6).
    The 2.2.0 agent uploads a historical FY only when this is true (and the FY is listed in HISTORY_UPLOAD)."""
    from app.services.reporting_floor import reporting_floor
    return {"history_safe": True, "reporting_floor": reporting_floor().isoformat(), "backend_release": "2.2.0",
            "agent_id": str(agent.id)}


@router.get("/fos-moves/pending")
async def agent_pending_fos_moves(agent: AuthenticatedAgent, session: DbSession):
    """Release 3.3 (OFF unless TALLY_FOS_WRITEBACK_ENABLED): ledger moves an admin made in FieldTrack, for an agent
    that can ALTER a ledger's parent group (nothing else). The agent reports each result; the next ledger sync is
    what confirms the move. Returns [] while write-back is disabled."""
    from app.config import settings
    from app.models.tally_fos import FosLedgerMove, MOVE_PENDING, WB_QUEUED
    if not settings.tally_fos_writeback_enabled:
        return {"enabled": False, "moves": []}
    rows = (await session.execute(select(FosLedgerMove).where(
        FosLedgerMove.status == MOVE_PENDING, FosLedgerMove.writeback_status == WB_QUEUED,
        FosLedgerMove.to_group.is_not(None), FosLedgerMove.tally_ledger_guid.is_not(None)).limit(50))).scalars().all()
    return {"enabled": True, "moves": [
        {"id": str(m.id), "idempotency_key": m.idempotency_key, "ledger_guid": m.tally_ledger_guid,
         "ledger_name": m.ledger_name, "from_group": m.from_group, "to_group": m.to_group} for m in rows]}


class FosMoveResult(BaseModel):
    ok: bool
    error: Optional[str] = None


@router.post("/fos-moves/{move_id}/result")
async def agent_fos_move_result(move_id: uuid.UUID, body: FosMoveResult, agent: AuthenticatedAgent, session: DbSession):
    """The agent's result for one ledger move. Idempotent: repeating a result changes nothing more."""
    from app.models.tally_fos import FosLedgerMove, WB_DONE, WB_FAILED
    m = await session.get(FosLedgerMove, move_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Unknown move")
    if m.writeback_status != WB_DONE:
        m.writeback_attempts += 1
        m.writeback_status = WB_DONE if body.ok else WB_FAILED
        m.writeback_error = None if body.ok else (body.error or "failed")[:500]
        await session.commit()
    return {"id": str(m.id), "writeback_status": m.writeback_status}


@router.post("/heartbeat", response_model=HeartbeatResponse)
async def agent_heartbeat(
    data: HeartbeatRequest,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """Record heartbeat, version, and status from the local Sync Agent."""
    return await tally_sync_service.record_heartbeat(agent, data, session)


@router.post("/sync/customers", response_model=SyncResultResponse)
async def sync_customers(
    batch: CustomerSyncBatch,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """Idempotently sync customer / outlet records from Tally."""
    return await tally_sync_service.sync_customers(agent, batch, session)


@router.post("/sync/invoices", response_model=SyncResultResponse)
async def sync_invoices(
    batch: InvoiceSyncBatch,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """Idempotently sync sales invoices from Tally."""
    return await tally_sync_service.sync_invoices(agent, batch, session)


@router.post("/sync/payments", response_model=SyncResultResponse)
async def sync_payments(
    batch: PaymentSyncBatch,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """Idempotently sync payment / receipt records from Tally."""
    return await tally_sync_service.sync_payments(agent, batch, session)


# ---------------------------------------------------------------------------
# Agent 2.0 sync (ledgers, every debtor voucher, Bills Receivable, GUID manifest)
# ---------------------------------------------------------------------------

@router.post("/sync/ledgers", response_model=V2SyncResult)
async def sync_ledgers_v2(batch: LedgerSyncBatch, agent: AuthenticatedAgent, session: DbSession):
    """Ledger masters (debtors in full, other ledgers by GUID/group) and balance snapshots."""
    return await tally_v2_sync.sync_ledgers(agent, batch, session)


@router.post("/sync/vouchers", response_model=V2SyncResult)
async def sync_vouchers_v2(batch: VoucherSyncBatch, agent: AuthenticatedAgent, session: DbSession):
    """Changed vouchers with their debtor lines; classified into invoices, receipts, adjustments."""
    return await tally_v2_sync.sync_vouchers(agent, batch, session)


@router.post("/sync/bills", response_model=V2SyncResult)
async def sync_bills_v2(batch: BillsSyncBatch, agent: AuthenticatedAgent, session: DbSession):
    """Tally's Bills Receivable report as on a date (chunked snapshot)."""
    return await tally_v2_sync.sync_bills(agent, batch, session)


@router.post("/sync/reconcile", response_model=ReconcileResult)
async def sync_reconcile_v3(batch: ReconcileBatch, agent: AuthenticatedAgent, session: DbSession):
    """Release 3.0: Tally's voucher headers (GUID, AlterID) for a date window -> what FieldTrack is missing, holds in
    an older version, or holds although Tally no longer lists it. Read-only."""
    try:
        return await tally_v2_sync.reconcile(agent, batch, session)
    except tally_v2_sync.ReconcileCompanyMismatch as ex:
        raise HTTPException(status_code=409, detail=str(ex))


@router.post("/sync/manifest", response_model=V2SyncResult)
async def sync_manifest_v2(batch: ManifestSyncBatch, agent: AuthenticatedAgent, session: DbSession):
    """Every voucher GUID in a date window; synced rows absent from it are retired."""
    return await tally_v2_sync.sync_manifest(agent, batch, session)


@router.get("/reconciliation", dependencies=[AdminOnly])
async def get_tally_reconciliation(
    session: DbSession,
    limit: int = Query(200, ge=1, le=5000),
):
    """FieldTrack vs Tally, per debtor: opening + synced movements - closing (must be 0)."""
    return await tally_reconciliation.build_report(session, limit=limit)


# ---------------------------------------------------------------------------
# 3.5 Tally companies (SGRG Services / SGRG Technologies)
# ---------------------------------------------------------------------------
class TallyCompanyPatch(BaseModel):
    name: Optional[str] = None
    short_name: Optional[str] = None
    brand: Optional[str] = None          # brand restriction ("RR"); "" clears it
    cutover_date: Optional[str] = None   # YYYY-MM-DD; "" clears it
    is_active: Optional[bool] = None
    note: Optional[str] = None


class TallyCompanyCreate(TallyCompanyPatch):
    guid: str


async def _company_out(session, c) -> dict:
    from app.models.brand import Brand
    brand = (await session.get(Brand, c.brand_restriction_id)).name if c.brand_restriction_id else None
    return {"guid": c.guid, "name": c.name, "short_name": c.short_name, "is_primary": c.is_primary,
            "is_active": c.is_active, "brand_restriction": brand,
            "cutover_date": c.cutover_date.isoformat() if c.cutover_date else None, "note": c.note}


async def _apply_company_patch(session, c, body: TallyCompanyPatch) -> None:
    from datetime import date as _date
    from app.services import brand_service
    if body.name is not None and body.name.strip():
        c.name = body.name.strip()[:255]
    if body.short_name is not None:
        c.short_name = body.short_name.strip()[:60] or None
    if body.brand is not None:
        if body.brand.strip():
            b = await brand_service.get_brand_by_name(session, body.brand)
            if b is None:
                raise HTTPException(status_code=422, detail=f"Brand '{body.brand}' does not exist")
            c.brand_restriction_id = b.id
        else:
            c.brand_restriction_id = None
    if body.cutover_date is not None:
        try:
            c.cutover_date = _date.fromisoformat(body.cutover_date) if body.cutover_date.strip() else None
        except ValueError:
            raise HTTPException(status_code=422, detail="cutover_date must be YYYY-MM-DD")
    if body.is_active is not None:
        c.is_active = body.is_active
    if body.note is not None:
        c.note = body.note.strip()[:300] or None


@router.get("/companies", dependencies=[AdminOnly])
async def list_tally_companies(session: DbSession):
    """The Tally companies FieldTrack reads, with their brand restriction and cut-over date."""
    from app.models.tally_company import TallyCompany
    rows = (await session.execute(select(TallyCompany).order_by(TallyCompany.is_primary.desc(), TallyCompany.name))).scalars().all()
    return [await _company_out(session, c) for c in rows]


@router.post("/companies", dependencies=[AdminOnly], status_code=status.HTTP_201_CREATED)
async def register_tally_company(body: TallyCompanyCreate, session: DbSession):
    """Registers a company BEFORE its agent is connected (e.g. SGRG Technologies with brand RR and its cut-over date),
    so its first batch is already isolated and restricted."""
    from app.models.tally_company import TallyCompany
    guid = body.guid.strip()
    if not guid or await session.get(TallyCompany, guid) is not None:
        raise HTTPException(status_code=409, detail="Company already registered (or empty GUID)")
    c = TallyCompany(guid=guid, name=(body.name or guid).strip()[:255], is_primary=False)
    session.add(c)
    await _apply_company_patch(session, c, body)
    await session.commit()
    return await _company_out(session, c)


@router.patch("/companies/{guid}", dependencies=[AdminOnly])
async def update_tally_company(guid: str, body: TallyCompanyPatch, session: DbSession):
    from app.models.tally_company import TallyCompany
    c = await session.get(TallyCompany, guid)
    if c is None:
        raise HTTPException(status_code=404, detail="Company not found")
    await _apply_company_patch(session, c, body)
    await session.commit()
    return await _company_out(session, c)


@router.get("/companies/brand-summary", dependencies=[AdminOnly])
async def tally_company_brand_summary(session: DbSession):
    """Live Tally invoices / receipts per company and brand (the RR line = SGRG Services RR + SGRG Technologies RR;
    every voucher counted once - identity is the Tally GUID), plus the SGRG Services RR invoices dated on/after a
    brand-restricted company's cut-over, listed for review (never hidden)."""
    from sqlalchemy import func as _f
    from app.models.invoice import Invoice, InvoiceSource
    from app.models.payment import Payment, PaymentBrandAllocation, PaymentSource
    from app.models.tally_company import TallyCompany
    from app.models.brand import Brand
    names = {c.guid: c.short_name or c.name for c in (await session.execute(select(TallyCompany))).scalars()}
    inv = (await session.execute(
        select(Invoice.company_guid, Invoice.brand, _f.count(), _f.coalesce(_f.sum(Invoice.amount), 0))
        .where(Invoice.source == InvoiceSource.TALLY).group_by(Invoice.company_guid, Invoice.brand)
    )).all()
    rec = (await session.execute(
        select(Payment.company_guid, PaymentBrandAllocation.brand, _f.count(), _f.coalesce(_f.sum(PaymentBrandAllocation.allocated_amount), 0))
        .join(PaymentBrandAllocation, PaymentBrandAllocation.payment_id == Payment.id)
        .where(Payment.source == PaymentSource.TALLY).group_by(Payment.company_guid, PaymentBrandAllocation.brand)
    )).all()
    review = []
    for c in (await session.execute(select(TallyCompany).where(TallyCompany.brand_restriction_id.is_not(None),
                                                               TallyCompany.cutover_date.is_not(None)))).scalars():
        b = await session.get(Brand, c.brand_restriction_id)
        rows = (await session.execute(
            select(Invoice.id, Invoice.invoice_number, Invoice.invoice_date, Invoice.amount, Invoice.company_guid)
            .where(Invoice.source == InvoiceSource.TALLY, _f.lower(Invoice.brand) == b.name.lower(),
                   Invoice.invoice_date >= c.cutover_date,
                   (Invoice.company_guid != c.guid) | Invoice.company_guid.is_(None))
            .order_by(Invoice.invoice_date.desc()).limit(500)
        )).all()
        review.append({"brand": b.name, "cutover_date": c.cutover_date.isoformat(), "restricted_company": names.get(c.guid),
                       "other_company_invoices_after_cutover": [
                           {"id": str(r[0]), "number": r[1], "date": r[2].isoformat() if r[2] else None,
                            "amount": str(r[3]), "company": names.get(r[4], r[4])} for r in rows]})
    return {
        "invoices": [{"company": names.get(g, g or "Unknown"), "company_guid": g, "brand": b or "Unattributed",
                      "count": n, "amount": str(a)} for g, b, n, a in inv],
        "receipts": [{"company": names.get(g, g or "Unknown"), "company_guid": g, "brand": b, "count": n,
                      "amount": str(a)} for g, b, n, a in rec],
        "cutover_review": review,
    }


# ---------------------------------------------------------------------------
# Outbox Endpoints: BE -> Tally Write-Back
# ---------------------------------------------------------------------------

@router.get("/outbox/pending", response_model=list[TallyWritebackJobRead])
async def get_pending_outbox_jobs(
    agent: AuthenticatedAgent,
    session: DbSession,
    limit: int = Query(10, ge=1, le=100),
):
    """
    Fetch and atomically claim pending Tally write-back jobs.
    Uses database row-level locking to ensure safe concurrency across agent pollers.
    """
    jobs = await tally_writeback_service.claim_pending_jobs(session, limit=limit)
    return [TallyWritebackJobRead.model_validate(j) for j in jobs]


@router.post("/outbox/{job_id}/ack", response_model=TallyWritebackActionResponse)
async def ack_outbox_job(
    job_id: uuid.UUID,
    data: TallyWritebackAckRequest,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """
    Acknowledge successful creation of receipt voucher in Tally.
    Persists Tally GUID and identifiers, prevents duplicate write-backs.
    """
    job = await tally_writeback_service.ack_writeback_job(session, job_id, data, agent=agent)
    return TallyWritebackActionResponse(
        status="CONFIRMED",
        job_id=job.id,
        message="Job successfully acknowledged and confirmed with Tally identifiers.",
    )


@router.post("/outbox/{job_id}/fail", response_model=TallyWritebackActionResponse)
async def fail_outbox_job(
    job_id: uuid.UUID,
    data: TallyWritebackFailRequest,
    agent: AuthenticatedAgent,
    session: DbSession,
):
    """
    Record error attempting to write to Tally.
    Applies exponential backoff for retryable errors or marks terminal failure.
    """
    job = await tally_writeback_service.fail_writeback_job(session, job_id, data, agent=agent)
    return TallyWritebackActionResponse(
        status=job.status.value if hasattr(job.status, "value") else str(job.status),
        job_id=job.id,
        message=f"Job status updated to {job.status}: {data.error_message}",
    )


@router.post(
    "/outbox/{job_id}/retry",
    response_model=TallyWritebackActionResponse,
    dependencies=[AdminOnly],
)
async def retry_outbox_job(
    job_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
):
    """
    Manually reset a failed or pending outbox write-back job to PENDING.
    Clears error and backoff timer so the local Sync Agent picks it up on next cycle.
    """
    job = await tally_writeback_service.retry_writeback_job(session, job_id, actor_user_id=user.id)
    return TallyWritebackActionResponse(
        status="PENDING",
        job_id=job.id,
        message="Write-back operation reset to PENDING and scheduled for immediate Tally execution.",
    )


