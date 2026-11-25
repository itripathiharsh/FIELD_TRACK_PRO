from __future__ import annotations
import enum
import uuid
from typing import Any, Optional
from datetime import datetime
from decimal import Decimal
from sqlalchemy import ForeignKey, Enum, DateTime, func, Boolean, String, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship
from geoalchemy2 import Geography
from app.database import Base


class VisitStatus(str, enum.Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    MISSED = "MISSED"
    FLAGGED = "FLAGGED"


class VisitType(str, enum.Enum):
    PLANNED = "PLANNED"
    AD_HOC = "AD_HOC"


class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[VisitStatus] = mapped_column(Enum(VisitStatus, name="visit_status_enum"), default=VisitStatus.PENDING, index=True)
    visit_type: Mapped[VisitType] = mapped_column(
        Enum(VisitType, name="visit_type_enum"),
        default=VisitType.PLANNED,
        server_default="PLANNED",
        index=True,
    )
    adhoc_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    adhoc_notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    check_in_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    check_in_location: Mapped[Optional[Any]] = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    check_in_received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # HIGH | LOW (uncertain, flagged) | OFFLINE (queued) | ADMIN_VERIFIED | ADMIN_CONFIRMED; null for older rows.
    check_in_confidence: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    check_out_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    check_out_location: Mapped[Optional[Any]] = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    check_out_received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Check-out GPS audit (3.4). Check-out is allowed anywhere; these record WHERE it happened and how good the fix was.
    check_out_distance_m: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    check_out_accuracy_m: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2), nullable=True)
    # OK | OUTSIDE_RADIUS | POOR_ACCURACY | GPS_UNAVAILABLE | MOCK_LOCATION | NO_OUTLET_LOCATION; null = older rows.
    check_out_gps_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    # MANUAL | REMINDER_NO | OFFLINE_SYNC | ADMIN; null = older rows / older app versions.
    check_out_source: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    synced: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # The form template an employee must fill for this visit (Forms-as-a-
    # Visit-workflow fix). Nullable - not every visit requires a form.
    # RESTRICT so a template currently required by a visit can never be
    # deleted out from under it (mirrors how form_templates.submissions
    # already blocks deletion) - only a submission-free DRAFT template with
    # no visits pointing at it is ever actually deletable.
    required_form_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("form_templates.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    employee: Mapped["Employee"] = relationship(back_populates="visits", lazy="joined")
    customer: Mapped["Customer"] = relationship(back_populates="visits", lazy="joined")
    # lazy="joined" to match customer/employee above - required_form_name is
    # read on every visit list/detail response, so it must never trip the
    # async lazy-load trap (MissingGreenlet) that bit this codebase before.
    required_form: Mapped[Optional["FormTemplate"]] = relationship(lazy="joined")
    requirement_form: Mapped[Optional["RequirementForm"]] = relationship(back_populates="visit", uselist=False, cascade="all, delete-orphan")
    media: Mapped[list["VisitMedia"]] = relationship(back_populates="visit", cascade="all, delete-orphan")
    signatures: Mapped[list["VisitSignature"]] = relationship(back_populates="visit", cascade="all, delete-orphan")
    geo_verification_logs: Mapped[list["GeoVerificationLog"]] = relationship(back_populates="visit", cascade="all, delete-orphan")
    # No cascade delete: payments are financial history and must survive even
    # if a visit row were ever removed (the FK is RESTRICT, not CASCADE, so a
    # visit with payments cannot be deleted at all).
    payments: Mapped[list["Payment"]] = relationship(back_populates="visit")

    @property
    def required_form_name(self) -> Optional[str]:
        return self.required_form.name if self.required_form else None

    @property
    def required_form_status(self):
        return self.required_form.status if self.required_form else None

    @property
    def customer_name(self) -> str:
        return self.customer.name if self.customer else ""

    @property
    def customer_address(self) -> str:
        return self.customer.address if self.customer else ""

    @property
    def employee_name(self) -> str:
        return self.employee.full_name if self.employee else ""

    @property
    def area_name(self) -> Optional[str]:
        return self.customer.area.name if self.customer and self.customer.area else None

    @property
    def territory_name(self) -> Optional[str]:
        return self.customer.territory.name if self.customer and self.customer.territory else None

    @property
    def customer_latitude(self) -> Optional[float]:
        if self.customer and self.customer.location:
            from app.services.customer_service import extract_coords
            lat, _ = extract_coords(self.customer.location)
            return lat
        return None

    @property
    def customer_longitude(self) -> Optional[float]:
        if self.customer and self.customer.location:
            from app.services.customer_service import extract_coords
            _, lng = extract_coords(self.customer.location)
            return lng
        return None

    @property
    def customer_geofence_radius_m(self) -> Optional[int]:
        return self.customer.geofence_radius_m if self.customer else None

    @property
    def customer_outlet_code(self) -> Optional[str]:
        return self.customer.outlet_code if self.customer else None

    @property
    def customer_contact_number(self) -> Optional[str]:
        return self.customer.contact_number if self.customer else None

    @property
    def customer_contact_person(self) -> Optional[str]:
        return self.customer.contact_person if self.customer else None
