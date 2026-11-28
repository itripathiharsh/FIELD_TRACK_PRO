from __future__ import annotations
import enum
import uuid
from typing import Optional
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


class PaymentMethod(str, enum.Enum):
    CASH = "CASH"
    CHEQUE = "CHEQUE"
    ONLINE = "ONLINE"
    # Tally receipt whose voucher states no transaction type and whose money did not
    # go to a cash ledger: the mode is unknown and is not guessed.
    UNSPECIFIED = "UNSPECIFIED"


class PaymentStatus(str, enum.Enum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class PaymentSource(str, enum.Enum):
    MANUAL = "MANUAL"
    EXCEL_IMPORT = "EXCEL_IMPORT"
    TALLY = "TALLY"
    # A Tally receipt Tally no longer has as a customer receipt (kept for history).
    TALLY_RETIRED = "TALLY_RETIRED"


class Payment(Base):
    """
    A field collection recorded by an employee during a visit ("Collection" in
    the product spec). Never orphaned: always traces Employee -> Visit ->
    Outlet -> Payment -> Proof, per the P1 requirement. `invoice_id` is
    optional - an employee collecting cash/cheque/online payment in the field
    usually cannot (and should not have to) pick the exact invoice it settles;
    when unset, the amount is an unallocated/on-account payment against the
    outlet's total outstanding, which an accountant can later reconcile
    against a specific invoice.

    A payment captured by an employee is never auto-trusted: it starts
    PENDING_VERIFICATION and only counts toward the outlet's paid/outstanding
    totals once an admin/accountant marks it VERIFIED (see aging_service.py
    and payment_service.py) - this is deliberate, matching the client's
    explicit "similar retailer name" mistrust concern.
    """

    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Nullable only for historical EXCEL_IMPORT/TALLY rows, which have no
    # associated field visit. Every live field collection (source=MANUAL)
    # still requires one - enforced in payment_service.create_payment, not
    # at the column level, since the column must accept both cases.
    visit_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("visits.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), index=True)
    # Release 2.1.0: the original Tally ledger of this row (customer_id = its physical outlet).
    tally_debtor_ledger_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("tally_debtor_ledgers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    employee_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    invoice_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True, index=True
    )

    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_method: Mapped[PaymentMethod] = mapped_column(Enum(PaymentMethod, name="payment_method_enum"))
    payment_date: Mapped[date] = mapped_column(Date)

    # CHEQUE-specific fields (nullable; required by schema validation only
    # when payment_method == CHEQUE).
    cheque_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    cheque_bank_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)

    # ONLINE-specific field (nullable; required by schema validation only
    # when payment_method == ONLINE).
    utr_reference: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status_enum"), default=PaymentStatus.PENDING_VERIFICATION, index=True
    )
    # MANUAL = live field collection (default, unchanged behaviour).
    # EXCEL_IMPORT/TALLY = historical data brought in via the import
    # pipeline - these are created directly as VERIFIED (the source system
    # already treats them as settled/recorded) but are never confused with a
    # freshly-collected field payment because `source` says otherwise.
    source: Mapped[PaymentSource] = mapped_column(
        Enum(PaymentSource, name="payment_source_enum"), default=PaymentSource.MANUAL
    )
    # Mirrors Invoice.source_reference - the originating external row/id, for
    # import traceability and idempotency (re-import updates the same row).
    source_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Tally v2: the voucher this row comes from (one voucher can yield several rows,
    # one per debtor ledger), its type, Tally's change counter and narration. A row
    # Tally no longer has (cancelled, optional, deleted, changed into another type or
    # party) is RETIRED: source -> TALLY_RETIRED (so it drops out of every TALLY money
    # query), never deleted.
    tally_voucher_guid: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    # 3.5: the Tally company the row came from (SGRG Services / SGRG Technologies); NULL = not from Tally.
    company_guid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    tally_voucher_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tally_alter_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    narration: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tally_retired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    tally_retired_reason: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    # Raw bank-allocation transaction type (Cash, Cheque, Cheque/DD, Inter Bank Transfer ...)
    # and every bank allocation line exactly as Tally gave it.
    tally_transaction_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    tally_bank_details: Mapped[Optional[list[dict]]] = mapped_column(JSONB, nullable=True)
    # The receipt's Tally bill allocations, signed exactly as Tally gives them (+ settles a bill,
    # - re-opens one). Kept so the receipt can be linked to an invoice that arrives later.
    tally_bill_allocations: Mapped[Optional[list[dict]]] = mapped_column(JSONB, nullable=True)
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Optional bank-verification record captured by the admin at verify time
    # (what the admin matched this collection against in the bank statement).
    bank_reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    bank_verified_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    verified_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Client-generated key so a double-tap/retried submit cannot create two
    # collection rows for the same visit. Nullable (historical EXCEL_IMPORT/
    # TALLY rows never set one; those dedupe by source_reference instead) -
    # Postgres treats NULL as distinct under a UniqueConstraint, so any number
    # of rows without a key coexist safely. Mirrors the identical pattern
    # already used for GeoVerificationLog.idempotency_key.
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # A MANUAL field collection confirmed by an admin as the same money as a
    # receipt the agent imported from Tally. Several collections may share one
    # receipt (the accountant can batch a day's cash); their total may not
    # exceed it. Once linked, the TALLY row carries the money in every total and
    # this row only keeps the operational record (who collected, when, visit).
    tally_receipt_payment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    tally_linked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    tally_linked_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    visit: Mapped["Visit"] = relationship(back_populates="payments")
    customer: Mapped["Customer"] = relationship()
    employee: Mapped["Employee"] = relationship()
    invoice: Mapped[Optional["Invoice"]] = relationship(back_populates="payments")
    proofs: Mapped[list["PaymentProof"]] = relationship(
        back_populates="payment", cascade="all, delete-orphan"
    )
    allocations: Mapped[list["PaymentBrandAllocation"]] = relationship(
        "PaymentBrandAllocation", back_populates="payment", cascade="all, delete-orphan"
    )
    invoice_allocations: Mapped[list["PaymentInvoiceAllocation"]] = relationship(
        "PaymentInvoiceAllocation", back_populates="payment", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # A retried/double-tapped submission must not create a second
        # collection row for the same visit.
        UniqueConstraint("visit_id", "idempotency_key", name="uq_payments_visit_idempotency"),
    )


class PaymentBrandAllocation(Base):
    """
    Brand-wise breakdown of a payment (e.g. Total 10,000 -> USHA 6,000, Zebronics 4,000).
    Strict brand isolation is enforced: a payment allocated to a brand reduces only that brand's
    outstanding and never spills over to other brands.
    """

    __tablename__ = "payment_brand_allocations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    payment: Mapped["Payment"] = relationship(back_populates="allocations")
    brand_rel: Mapped[Optional["Brand"]] = relationship(back_populates="payment_allocations")

    __table_args__ = (
        UniqueConstraint("payment_id", "brand", name="uq_payment_brand_allocations_payment_brand"),
    )
