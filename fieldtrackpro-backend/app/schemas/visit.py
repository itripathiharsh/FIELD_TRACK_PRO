"""
Visit request/response schemas.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from app.models.form_template import FormStatus
from app.models.visit import VisitStatus, VisitType
from app.schemas.customer import LocationIn


class AdHocReason(str, enum.Enum):
    PAYMENT_FOLLOW_UP = "Payment Follow-up"
    CHEQUE_BOUNCE = "Cheque Bounce"
    CUSTOMER_REQUESTED = "Customer Requested"
    URGENT_COLLECTION = "Urgent Collection"
    NEW_BUSINESS_OPPORTUNITY = "New Business Opportunity"
    OTHER = "Other"


class VisitCreate(BaseModel):
    customer_id: uuid.UUID
    employee_id: uuid.UUID
    scheduled_at: datetime
    # The form the employee must fill during this visit. Optional - not
    # every visit requires one. Must reference a PUBLISHED template
    # (enforced in visit_service) - a draft isn't ready for employees to
    # see, and an archived one is no longer meant for new work.
    required_form_id: uuid.UUID | None = None
    visit_type: VisitType = VisitType.PLANNED
    adhoc_reason: str | None = Field(default=None, max_length=100)
    adhoc_notes: str | None = Field(default=None, max_length=500)


class AdHocVisitCreate(BaseModel):
    customer_id: uuid.UUID
    adhoc_reason: str = Field(..., min_length=1, max_length=100, description="Reason for the ad-hoc / off-beat visit")
    adhoc_notes: str | None = Field(default=None, max_length=500, description="Optional notes for ad-hoc visit")
    scheduled_at: datetime | None = None
    required_form_id: uuid.UUID | None = None


class BulkVisitCreate(BaseModel):
    """Bulk create visits for multiple customers."""
    customer_ids: list[uuid.UUID]
    employee_id: uuid.UUID
    scheduled_at: datetime
    required_form_id: uuid.UUID | None = None


class VisitRequiredFormUpdate(BaseModel):
    """Admin: assign/change/clear the form required for an existing visit."""
    required_form_id: uuid.UUID | None = None


class CheckInRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Device latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Device longitude")
    # P0-4: required, not optional. A real GPS fix always reports an accuracy;
    # making this mandatory closes the loophole where an omitted value let a
    # request skip GeoVerificationService's accuracy-threshold check entirely
    # rather than being evaluated by it. This does not by itself prove the
    # coordinates came from a sensor rather than a keyboard - the server
    # cannot verify that without a device-attestation mechanism, which is a
    # separate, larger decision (see the audit) - but it does close a real,
    # unconditional bypass of an existing check.
    accuracy_m: float = Field(..., ge=0.0, description="GPS horizontal accuracy in meters")
    is_mock_location: bool = Field(default=False, description="Flag indicating if location source is fake/mock provider")
    # Required, not optional, for the same reason accuracy_m is required: an
    # omitted timestamp must not silently skip GeoVerificationService's
    # freshness check. This is when the DEVICE captured the fix, not when the
    # request reached the server - the two can differ by hours if the device
    # was offline and queued the attempt (see OfflineQueueManager).
    captured_at: datetime = Field(..., description="When the device captured this GPS fix")
    idempotency_key: str | None = None


class CheckOutRequest(BaseModel):
    """
    Check-out is allowed ANYWHERE (3.4): the employee is never blocked for being outside the outlet radius or for
    a poor/missing GPS fix. The fix (when there is one) is recorded and labelled on the visit instead
    (check_out_gps_status / check_out_distance_m / check_out_accuracy_m).
    """
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, description="Device latitude (omit when GPS is unavailable)")
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, description="Device longitude (omit when GPS is unavailable)")
    accuracy_m: float | None = Field(default=None, ge=0.0, description="GPS horizontal accuracy in meters")
    is_mock_location: bool = Field(default=False, description="Flag indicating if location source is fake/mock provider")
    captured_at: datetime = Field(..., description="Device time of the check-out (older apps: time of the GPS fix)")
    location_captured_at: datetime | None = Field(default=None, description="Device time of the GPS fix, when different")
    idempotency_key: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    # MANUAL | REMINDER_NO | OFFLINE_SYNC (free text is rejected so reports stay clean)
    source: str | None = Field(default=None, pattern="^(MANUAL|REMINDER_NO|OFFLINE_SYNC)$")


class PresenceConfirmationCreate(BaseModel):
    """The employee's answer to "Are you still at the outlet?"."""
    response: str = Field(..., pattern="^(YES|NO)$")
    responded_at: datetime
    prompted_at: datetime | None = None
    source: str | None = Field(default=None, pattern="^(NOTIFICATION|APP_OPEN)$")
    reminder_seq: int | None = Field(default=None, ge=0, le=10_000)
    idempotency_key: str = Field(..., min_length=8, max_length=100)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0)


class PresenceConfirmationRead(BaseModel):
    id: uuid.UUID
    visit_id: uuid.UUID
    response: str
    source: str | None = None
    reminder_seq: int | None = None
    prompted_at: datetime | None = None
    responded_at: datetime
    received_at: datetime | None = None
    visit_status_at_receipt: str | None = None
    distance_from_outlet_m: float | None = None
    accuracy_m: float | None = None
    model_config = {"from_attributes": True}


class PresenceConfirmationResult(BaseModel):
    """What the phone needs after an answer: is the visit still open, and when to ask again."""
    confirmation: PresenceConfirmationRead
    visit_status: str
    reminders_active: bool
    next_reminder_at: datetime | None = None
    reminder_interval_minutes: int


class VisitRead(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    employee_id: uuid.UUID
    scheduled_at: datetime
    status: VisitStatus
    visit_type: VisitType = VisitType.PLANNED
    adhoc_reason: str | None = None
    adhoc_notes: str | None = None
    check_in_at: datetime | None
    check_in_received_at: datetime | None = None
    check_in_confidence: str | None = None
    check_out_at: datetime | None
    check_out_received_at: datetime | None = None
    check_out_distance_m: float | None = None
    check_out_accuracy_m: float | None = None
    check_out_gps_status: str | None = None
    check_out_source: str | None = None
    synced: bool
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    required_form_id: uuid.UUID | None = None
    # Denormalized so a visit list/detail view never needs a second round
    # trip just to show which form is required and whether it's still usable.
    required_form_name: str | None = None
    required_form_status: FormStatus | None = None
    customer_name: str
    customer_address: str
    employee_name: str
    area_name: str | None = None
    territory_name: str | None = None
    customer_latitude: float | None = None
    customer_longitude: float | None = None
    customer_geofence_radius_m: int | None = None
    customer_outlet_code: str | None = None
    customer_contact_number: str | None = None
    customer_contact_person: str | None = None
    notes: str | None = None
    # Ad-hoc review fields. `is_adhoc` is always present (derived from
    # visit_type). `outside_assignment` / `review_label` are populated ONLY on
    # ADMIN responses (null for employees) and are computed at read time.
    is_adhoc: bool = False
    outside_assignment: bool | None = None
    review_label: str | None = None

    @model_validator(mode="after")
    def _derive_is_adhoc(self):
        self.is_adhoc = self.visit_type == VisitType.AD_HOC
        return self

    class Config:
        from_attributes = True


class VisitStatusUpdate(BaseModel):
    """Admin-only forced status override."""

    status: VisitStatus
    reason: str | None = None
