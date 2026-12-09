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
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from app.database import Base


def financial_year_of(d: date) -> str:
    """Indian financial year (April-March) of a date, e.g. 2026-05-01 -> "2026-27"."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


class InvoiceSource(str, enum.Enum):
    MANUAL = "MANUAL"
    EXCEL_IMPORT = "EXCEL_IMPORT"
    TALLY = "TALLY"
    # A Tally invoice Tally no longer has as a live sales voucher (kept for history).
    TALLY_RETIRED = "TALLY_RETIRED"


class Invoice(Base):
    """
    A single outlet invoice. Historical invoices are first-class rows, never
    overwritten by later payments - `Payment` rows reference an invoice and
    the outstanding/remaining amount is always derived at query time
    (invoice.amount - sum of its VERIFIED payments), so history stays intact
    as more payments are recorded (P1 requirement: history over a single
    running balance).
    """

    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    # Release 2.1.0: the original Tally ledger of this row (customer_id = its physical outlet).
    tally_debtor_ledger_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("tally_debtor_ledgers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    invoice_number: Mapped[str] = mapped_column(String(100))
    # Authoritative source for aging calculations (never due_date - see
    # aging_service.py). due_date is informational/display-only.
    invoice_date: Mapped[date] = mapped_column(Date)
    # April-March financial year of invoice_date ("2026-27"); set automatically.
    financial_year: Mapped[Optional[str]] = mapped_column(String(7), nullable=True, index=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Brand-level aggregation (P1: brand info, not SKU/product-level detail).
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    source: Mapped[InvoiceSource] = mapped_column(
        Enum(InvoiceSource, name="invoice_source_enum"), default=InvoiceSource.MANUAL
    )
    # Original external row/reference id (Tally voucher id, Excel row), for
    # import traceability and de-duplication. Not a FieldTrack identity.
    source_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # The bill this Tally invoice raises (party entry's bill allocation name). Tally
    # receipts settle bills by this name ("Agst Ref"); it can differ from invoice_number.
    tally_bill_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True, index=True)
    # If the source file states its own outstanding/remaining figure for this
    # invoice, it's preserved here for reference/cross-checking - it never
    # drives `remaining_amount` (still always amount - verified payments, the
    # one authoritative computation). Kept only so source information isn't
    # silently discarded when it doesn't reconcile with our own math.
    imported_outstanding_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    # Tally v2: the voucher this row comes from (one voucher can yield several rows,
    # one per debtor ledger), its type, Tally's change counter and narration. A row
    # Tally no longer has (cancelled, optional, deleted, changed into another type or
    # party) is RETIRED: source -> TALLY_RETIRED (so it drops out of every TALLY money
    # query), never deleted.
    tally_voucher_guid: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    # 3.5: the Tally company the row came from (SGRG Services / SGRG Technologies); NULL = not from Tally.
    company_guid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    tally_voucher_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # 3.5: the voucher's sales-side ledgers ("Sales VU; Output CGST 9%"): Tally's brand of the sale. NULL = stored
    # before this was captured (re-requested through reconciliation); '' = processed, no such line.
    tally_sales_ledger: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    tally_alter_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    narration: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tally_retired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    tally_retired_reason: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped["Customer"] = relationship(back_populates="invoices")
    brand_rel: Mapped[Optional["Brand"]] = relationship()
    payments: Mapped[list["Payment"]] = relationship(back_populates="invoice")
    payment_allocations: Mapped[list["PaymentInvoiceAllocation"]] = relationship(
        "PaymentInvoiceAllocation", back_populates="invoice", cascade="all, delete-orphan"
    )

    # Identity is the Tally voucher GUID (source_reference): unique where present.
    # Invoice numbers may repeat across financial years, so (outlet, number) is a
    # lookup, not a uniqueness rule.
    __table_args__ = (
        Index("ix_invoices_customer_number", "customer_id", "invoice_number"),
        Index("uq_invoices_source_reference", "source_reference", unique=True,
              postgresql_where=text("source_reference IS NOT NULL")),
    )

    @validates("invoice_date")
    def _derive_financial_year(self, _key, value):
        self.financial_year = financial_year_of(value) if value else None
        return value
