package com.fieldtrackpro.android.data.model

import com.google.gson.annotations.SerializedName

/**
 * Visit and geo DTOs.
 *
 * FT-025: `VisitDto` declared eight fields the API has never returned
 * (`scheduled_start_time`, `scheduled_end_time`, `purpose`, `notes`,
 * `actual_check_in_time`, `actual_check_out_time`,
 * `verification_failure_count`, `customer_address`). Several were non-null
 * Kotlin types, so Gson would populate them with null and the screen would
 * fail with a NullPointerException at first use.
 *
 * FT-026: `LocationVerifyResponse` read `allowed_radius_m`; the API field is
 * `geofence_radius_m`, so the radius always deserialised to 0.0 and the
 * geofence UI could not describe the rule it was enforcing.
 *
 * Verified against the live OpenAPI schema for VisitRead, CheckInRequest,
 * CheckOutRequest, LocationVerifyResponse and GeoVerificationLogRead.
 */

/** Response of GET /api/v1/visits and /visits/{id} (VisitRead). */
data class VisitDto(
    val id: String,
    @SerializedName("customer_id") val customerId: String,
    @SerializedName("employee_id") val employeeId: String,
    @SerializedName("scheduled_at") val scheduledAt: String,
    val status: String,
    @SerializedName("visit_type") val visitType: String = "PLANNED",
    @SerializedName("adhoc_reason") val adhocReason: String? = null,
    @SerializedName("adhoc_notes") val adhocNotes: String? = null,
    @SerializedName("check_in_at") val checkInAt: String? = null,
    @SerializedName("check_in_received_at") val checkInReceivedAt: String? = null,
    /** HIGH | LOW (uncertain, flagged for admin review) | OFFLINE | ADMIN_VERIFIED | ADMIN_CONFIRMED. */
    @SerializedName("check_in_confidence") val checkInConfidence: String? = null,
    @SerializedName("check_out_at") val checkOutAt: String? = null,
    @SerializedName("check_out_received_at") val checkOutReceivedAt: String? = null,
    @SerializedName("check_out_gps_status") val checkOutGpsStatus: String? = null,
    @SerializedName("check_out_distance_m") val checkOutDistanceM: Double? = null,
    val synced: Boolean = false,
    @SerializedName("created_by") val createdBy: String? = null,
    @SerializedName("created_at") val createdAt: String? = null,
    @SerializedName("updated_at") val updatedAt: String? = null,
    @SerializedName("required_form_id") val requiredFormId: String? = null,
    @SerializedName("required_form_name") val requiredFormName: String? = null,
    @SerializedName("required_form_status") val requiredFormStatus: String? = null,
    @SerializedName("customer_name") val customerName: String? = null,
    @SerializedName("customer_address") val customerAddress: String? = null,
    @SerializedName("employee_name") val employeeName: String? = null,
    @SerializedName("area_name") val areaName: String? = null,
    @SerializedName("territory_name") val territoryName: String? = null,
    @SerializedName("customer_latitude") val customerLatitude: Double? = null,
    @SerializedName("customer_longitude") val customerLongitude: Double? = null,
    @SerializedName("customer_geofence_radius_m") val customerGeofenceRadiusM: Int? = null,
    @SerializedName("customer_outlet_code") val customerOutletCode: String? = null,
    @SerializedName("customer_contact_number") val customerContactNumber: String? = null,
    @SerializedName("customer_contact_person") val customerContactPerson: String? = null,
    @SerializedName("notes") val notes: String? = null
) {
    val isPending: Boolean get() = status == "PENDING"
    val isInProgress: Boolean get() = status == "IN_PROGRESS"
    val isComplete: Boolean get() = status == "COMPLETED"
    val isAdHoc: Boolean get() = visitType == "AD_HOC"
    val isPlanned: Boolean get() = visitType != "AD_HOC"

    /** Check-in is offered for a visit that has not yet started. */
    val canCheckIn: Boolean get() = status == "PENDING" || status == "FLAGGED"

    /** Check-out is offered once the visit is under way or flagged for review. */
    val canCheckOut: Boolean get() = status == "IN_PROGRESS" || status == "FLAGGED"

    /**
     * Converts inline visit customer summary into CustomerDto without requiring secondary network requests.
     */
    fun toCustomerSummaryDto(): CustomerDto = CustomerDto(
        id = customerId,
        name = customerName ?: "Outlet #${customerId.take(8)}",
        contactNumber = customerContactNumber,
        contactPerson = customerContactPerson,
        address = customerAddress,
        location = if (customerLatitude != null && customerLongitude != null) GeoPointDto(customerLatitude, customerLongitude) else null,
        geofenceRadiusM = customerGeofenceRadiusM ?: 75,
        outletCode = customerOutletCode,
        areaName = areaName,
        territoryName = territoryName
    )
}

data class CheckInRequest(
    val latitude: Double,
    val longitude: Double,
    @SerializedName("accuracy_m") val accuracyM: Double,
    @SerializedName("is_mock_location") val isMockLocation: Boolean = false,
    /**
     * When the device's GPS sensor actually captured this fix, ISO-8601 UTC.
     * The backend rejects a fix older than 24h - this can differ from "now"
     * by hours if the device was offline and this is a queued retry.
     */
    @SerializedName("captured_at") val capturedAt: String,
    /**
     * Client-generated key so a replayed offline request is not double-logged.
     * The backend enforces uniqueness per visit.
     */
    @SerializedName("idempotency_key") val idempotencyKey: String? = null
)

/**
 * Check-out (3.4): allowed anywhere, so the GPS fields are optional. A missing fix is sent as no coordinates and the
 * server records GPS_UNAVAILABLE; Gson omits null fields, so older servers never see unknown nulls.
 */
data class CheckOutRequest(
    val latitude: Double? = null,
    val longitude: Double? = null,
    @SerializedName("accuracy_m") val accuracyM: Double? = null,
    @SerializedName("is_mock_location") val isMockLocation: Boolean = false,
    /** Device time of the check-out. */
    @SerializedName("captured_at") val capturedAt: String,
    /** Device time of the GPS fix, when there is one. */
    @SerializedName("location_captured_at") val locationCapturedAt: String? = null,
    @SerializedName("idempotency_key") val idempotencyKey: String? = null,
    @SerializedName("notes") val notes: String? = null,
    /** MANUAL | REMINDER_NO | OFFLINE_SYNC */
    @SerializedName("source") val source: String? = null
)

/** Answer to "Are you still at the outlet?" (POST /visits/{id}/presence-confirmations). */
data class PresenceConfirmationRequest(
    val response: String,
    @SerializedName("responded_at") val respondedAt: String,
    @SerializedName("prompted_at") val promptedAt: String? = null,
    val source: String? = null,
    @SerializedName("reminder_seq") val reminderSeq: Int? = null,
    @SerializedName("idempotency_key") val idempotencyKey: String,
    val latitude: Double? = null,
    val longitude: Double? = null,
    @SerializedName("accuracy_m") val accuracyM: Double? = null
)

data class PresenceConfirmationResult(
    @SerializedName("visit_status") val visitStatus: String? = null,
    @SerializedName("reminders_active") val remindersActive: Boolean = true,
    @SerializedName("next_reminder_at") val nextReminderAt: String? = null,
    @SerializedName("reminder_interval_minutes") val reminderIntervalMinutes: Int? = null
)

data class LocationVerifyRequest(
    @SerializedName("customer_id") val customerId: String,
    val latitude: Double,
    val longitude: Double,
    @SerializedName("accuracy_m") val accuracyM: Double,
    @SerializedName("is_mock_location") val isMockLocation: Boolean = false
)

data class LocationVerifyResponse(
    @SerializedName("is_valid") val isValid: Boolean,
    @SerializedName("distance_m") val distanceM: Double,
    // FT-026: the API field is geofence_radius_m, not allowed_radius_m.
    @SerializedName("geofence_radius_m") val geofenceRadiusM: Double,
    @SerializedName("is_mock") val isMock: Boolean,
    @SerializedName("accuracy_m") val accuracyM: Double? = null,
    @SerializedName("failure_reason") val failureReason: String? = null
)

/** Response of GET /api/v1/visits/{id}/geo-logs (GeoVerificationLogRead). */
data class GeoVerificationLogDto(
    val id: String,
    @SerializedName("visit_id") val visitId: String,
    @SerializedName("verification_type") val verificationType: String,
    @SerializedName("attempted_at") val attemptedAt: String,
    val latitude: Double? = null,
    val longitude: Double? = null,
    @SerializedName("distance_from_customer_m") val distanceFromCustomerM: Double,
    @SerializedName("is_valid") val isValid: Boolean,
    @SerializedName("failure_reason") val failureReason: String? = null,
    @SerializedName("idempotency_key") val idempotencyKey: String? = null
)

data class AdHocVisitCreateRequest(
    @SerializedName("customer_id") val customerId: String,
    @SerializedName("adhoc_reason") val adhocReason: String,
    @SerializedName("adhoc_notes") val adhocNotes: String? = null,
    @SerializedName("scheduled_at") val scheduledAt: String? = null,
    @SerializedName("required_form_id") val requiredFormId: String? = null
)
