from __future__ import annotations

import uuid
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps.auth import CurrentUser, require_role
from app.database import get_async_session
from app.models.user import Role
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate
from app.services import brand_service

router = APIRouter(prefix="/brands", tags=["brands"])

DbSession = Annotated[AsyncSession, Depends(get_async_session)]
AnyAuth = Depends(require_role(Role.ADMIN, Role.EMPLOYEE))
# Read-only lists for the report filters (GET only).
ReadLists = Depends(require_role(Role.ADMIN, Role.EMPLOYEE, Role.ACCOUNTANT))
AdminAuth = Depends(require_role(Role.ADMIN))


FinanceRead = Depends(require_role(Role.ADMIN, Role.ACCOUNTANT))


@router.get("/filter-options", dependencies=[FinanceRead])
async def brand_filter_options(session: DbSession, include_inactive_brands: bool = Query(False)):
    """Brands to offer in the Dashboard / Reports brand filter: the ACTIVE master brands (most records first),
    plus 'Unattributed' when Tally sends records without a brand. ``include_inactive_brands`` (history view) also
    offers discontinued brands that hold records."""
    from app.services.brand_reconciliation import brand_filter_options as _opts
    return await _opts(session, include_inactive_brands)


@router.get("/reconciliation", dependencies=[FinanceRead])
async def brand_reconciliation(session: DbSession):
    """Read-only Tally vs FieldTrack brand table (Tally brand | FieldTrack brand | status | records)."""
    from app.services.brand_reconciliation import brand_reconciliation as _rec
    return await _rec(session)


# ---------------------------------------------------------------------------
# 3.5 brand attribution: rules, dry-run / apply re-attribution, runs, revert
# ---------------------------------------------------------------------------
class BrandRuleIn(BaseModel):
    match_type: Literal["VOUCHER_TYPE", "LEDGER_GROUP"]
    pattern: str = Field(min_length=1, max_length=150)
    brand: str = Field(min_length=1, max_length=100)
    is_active: bool = True
    note: Optional[str] = Field(default=None, max_length=300)


class BrandRulePatch(BaseModel):
    is_active: Optional[bool] = None
    brand: Optional[str] = Field(default=None, max_length=100)
    note: Optional[str] = Field(default=None, max_length=300)


def _rule_out(r, brand_name: str) -> dict:
    return {"id": str(r.id), "match_type": r.match_type, "pattern": r.pattern, "brand": brand_name,
            "is_active": r.is_active, "note": r.note,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


@router.get("/attribution/rules", dependencies=[FinanceRead])
async def list_attribution_rules(session: DbSession):
    """Active and inactive brand rules (voucher type / ledger group -> brand)."""
    from sqlalchemy import select
    from app.models.brand import Brand
    from app.models.brand_attribution import TallyBrandRule
    rows = (await session.execute(select(TallyBrandRule, Brand.name).join(Brand, Brand.id == TallyBrandRule.brand_id)
                                  .order_by(TallyBrandRule.match_type, TallyBrandRule.pattern))).all()
    return [_rule_out(r, n) for r, n in rows]


@router.post("/attribution/rules", status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_attribution_rule(body: BrandRuleIn, session: DbSession, user: CurrentUser):
    """Adds a rule. Nothing is re-labelled until a re-attribution run is applied."""
    from sqlalchemy import select
    from app.exceptions.custom import BaseAPIException
    from app.models.brand_attribution import TallyBrandRule
    from app.services.brand_attribution import norm
    brand = await brand_service.get_brand_by_name(session, body.brand)
    if brand is None:
        raise BaseAPIException(status_code=422, detail=f"Brand '{body.brand}' does not exist.", error_code="UNKNOWN_BRAND")
    pattern = norm(body.pattern)
    if (await session.execute(select(TallyBrandRule.id).where(
            TallyBrandRule.match_type == body.match_type, TallyBrandRule.pattern == pattern))).first():
        raise BaseAPIException(status_code=409, detail="A rule for this pattern already exists.", error_code="RULE_EXISTS")
    r = TallyBrandRule(match_type=body.match_type, pattern=pattern, brand_id=brand.id, is_active=body.is_active,
                       note=body.note, created_by=user.id)
    session.add(r)
    await session.commit()
    await session.refresh(r)
    return _rule_out(r, brand.name)


@router.patch("/attribution/rules/{rule_id}", dependencies=[AdminAuth])
async def update_attribution_rule(rule_id: uuid.UUID, body: BrandRulePatch, session: DbSession):
    from app.exceptions.custom import BaseAPIException
    from app.models.brand_attribution import TallyBrandRule
    r = await session.get(TallyBrandRule, rule_id)
    if r is None:
        raise BaseAPIException(status_code=404, detail="Rule not found.", error_code="RULE_NOT_FOUND")
    if body.brand is not None:
        brand = await brand_service.get_brand_by_name(session, body.brand)
        if brand is None:
            raise BaseAPIException(status_code=422, detail=f"Brand '{body.brand}' does not exist.", error_code="UNKNOWN_BRAND")
        r.brand_id = brand.id
    if body.is_active is not None:
        r.is_active = body.is_active
    if body.note is not None:
        r.note = body.note
    await session.commit()
    await session.refresh(r)
    b = await brand_service.get_brand_by_id(session, r.brand_id)
    return _rule_out(r, b.name if b else "")


@router.post("/attribution/preview", dependencies=[AdminAuth])
async def preview_reattribution(session: DbSession):
    """Dry run: what the current rules would re-label (nothing is written)."""
    from app.services.brand_attribution import reattribute
    return await reattribute(session, apply=False)


@router.post("/attribution/apply", dependencies=[AdminAuth])
async def apply_reattribution(session: DbSession, user: CurrentUser):
    """Re-labels live Tally invoices / receipt allocations with the current rules. Brand columns only; one audit row
    per change; reversible with POST /brands/attribution/runs/{run_id}/revert."""
    from app.services.brand_attribution import reattribute
    result = await reattribute(session, apply=True, actor_id=user.id)
    await session.commit()
    return result


@router.get("/attribution/runs", dependencies=[FinanceRead])
async def list_reattribution_runs(session: DbSession):
    from app.services.brand_attribution import list_runs
    return await list_runs(session)


@router.post("/attribution/runs/{run_id}/revert", dependencies=[AdminAuth])
async def revert_reattribution_run(run_id: uuid.UUID, session: DbSession):
    from app.services.brand_attribution import revert_run
    result = await revert_run(session, run_id)
    await session.commit()
    return result


class ReviewDecisionIn(BaseModel):
    decision: Literal["CONFIRM", "REJECT"]
    note: Optional[str] = Field(default=None, max_length=500)


@router.get("/attribution/reviews", dependencies=[FinanceRead])
async def list_brand_reviews(session: DbSession,
                             status_: Optional[Literal["PENDING", "CONFIRMED", "REJECTED", "SUPERSEDED", "REVERTED"]] =
                             Query(None, alias="status")):
    """Brand changes held for an admin's decision (a brand that would REPLACE an existing one, read only from the
    customer's ledger / group / name), with the invoice / receipt facts and the decision history."""
    from app.services.brand_attribution import list_reviews
    return await list_reviews(session, status_)


@router.post("/attribution/reviews/{review_id}/decision", dependencies=[AdminAuth])
async def decide_brand_review(review_id: uuid.UUID, body: ReviewDecisionIn, session: DbSession, user: CurrentUser):
    """Admin / Super Admin confirms (applies the proposed brand to that ONE record, audited and revertible) or rejects
    (nothing changes; the proposal is not made again) a held brand change. A rejection needs a note."""
    from app.exceptions.custom import BaseAPIException
    from app.services.brand_attribution import ReviewError, decide_review
    if body.decision == "REJECT" and not (body.note or "").strip():
        raise BaseAPIException(status_code=422, detail="Give a reason for rejecting the brand change.",
                               error_code="NOTE_REQUIRED")
    try:
        result = await decide_review(session, review_id, confirm=body.decision == "CONFIRM", actor_id=user.id,
                                     note=body.note)
    except ReviewError as e:
        if e.code == "REVIEW_STALE":
            await session.commit()  # keep the refreshed review (it shows the record's brand as it is now)
        raise BaseAPIException(status_code=e.status_code, detail=e.detail, error_code=e.code)
    await session.commit()
    return result


@router.get("/attribution/unattributed", dependencies=[FinanceRead])
async def unattributed_groups(session: DbSession):
    """Tally groups whose invoices still have no brand (awaiting client confirmation; nothing is assigned)."""
    from app.services.brand_attribution import unattributed_groups as _u
    return await _u(session)


@router.get("", response_model=list[BrandOut], dependencies=[ReadLists])
async def list_brands(
    session: DbSession,
    active_only: bool = Query(True, description="Filter only active brands"),
):
    """
    Returns the list of master brands.
    By default, returns active brands. Pass active_only=false to include inactive brands (for Admin management).
    """
    brands = await brand_service.list_brands(session, active_only=active_only)
    return brands


@router.post("", response_model=BrandOut, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_brand(
    data: BrandCreate,
    session: DbSession,
):
    """
    Create a new master brand (Admin only).
    Enforces case-insensitive duplicate prevention.
    """
    brand = await brand_service.create_brand(session, data)
    await session.commit()
    await session.refresh(brand)
    return brand


@router.get("/{brand_id}", response_model=BrandOut, dependencies=[AnyAuth])
async def get_brand(
    brand_id: uuid.UUID,
    session: DbSession,
):
    """Get brand details by ID."""
    brand = await brand_service.get_brand_by_id(session, brand_id)
    if brand is None:
        from app.exceptions.custom import BaseAPIException
        raise BaseAPIException(
            status_code=404,
            detail=f"Brand with id '{brand_id}' not found.",
            error_code="BRAND_NOT_FOUND",
        )
    return brand


@router.patch("/{brand_id}", response_model=BrandOut, dependencies=[AdminAuth])
async def update_brand(
    brand_id: uuid.UUID,
    data: BrandUpdate,
    session: DbSession,
):
    """Update brand properties or toggle active status (Admin only)."""
    brand = await brand_service.update_brand(session, brand_id, data)
    await session.commit()
    await session.refresh(brand)
    return brand
