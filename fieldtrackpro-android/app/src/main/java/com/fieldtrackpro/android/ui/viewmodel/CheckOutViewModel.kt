package com.fieldtrackpro.android.ui.viewmodel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.VisitDto
import com.fieldtrackpro.android.data.remote.ApiClient
import com.fieldtrackpro.android.data.repository.Resource
import com.fieldtrackpro.android.data.repository.VisitRepository
import com.fieldtrackpro.android.reminders.CheckoutReminders
import com.fieldtrackpro.android.services.LocationCaptureService
import com.fieldtrackpro.android.services.LocationResult
import com.fieldtrackpro.android.utils.CoordinateValidator
import com.fieldtrackpro.android.workers.OfflineSyncScheduler
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.util.UUID

sealed class CheckOutState {
    object Idle : CheckOutState()
    object Processing : CheckOutState()
    data class ActionSuccess(val visit: VisitDto, val message: String) : CheckOutState()
    data class Queued(val message: String) : CheckOutState()
    data class GeoRejected(val message: String) : CheckOutState()
    data class LowAccuracy(val message: String) : CheckOutState()
    data class StaleLocation(val message: String) : CheckOutState()
    data class InvalidCoordinates(val message: String) : CheckOutState()
    data class Conflict(val message: String) : CheckOutState()
    data class Error(val message: String) : CheckOutState()
}

/** What the check-out screen knows about the phone's position (3.4: informative only, never blocking). */
sealed class CheckOutGps {
    object Locating : CheckOutGps()
    data class Fix(val fix: LocationResult, val distanceM: Double?, val radiusM: Int?) : CheckOutGps() {
        val outside: Boolean get() = distanceM != null && radiusM != null && distanceM > radiusM
        val poor: Boolean get() = !fix.accuracy.isFinite() || fix.accuracy <= 0f || fix.accuracy > CheckOutRules.POOR_ACCURACY_M
    }
    data class Unavailable(val reason: String) : CheckOutGps()
}

object CheckOutRules {
    /** Above this accuracy the fix is labelled "poor" (server: checkout_poor_accuracy_m). */
    const val POOR_ACCURACY_M = 100f
    const val GPS_TIMEOUT_MS = 20_000L

    /** Plain sentence for the recorded GPS, shown before and after check-out. Pure (unit tested). */
    fun describe(gps: CheckOutGps): String = when (gps) {
        CheckOutGps.Locating -> "Getting your location…"
        is CheckOutGps.Unavailable -> "GPS unavailable (${gps.reason}). You can still check out; it will be recorded without a location."
        is CheckOutGps.Fix -> buildString {
            val d = gps.distanceM
            if (d != null) append(if (d >= 1000) "%.1f km".format(d / 1000) else "${d.toInt()} m").append(" from the outlet")
            else append("Location captured")
            append(" (GPS ±${gps.fix.accuracy.toInt()} m).")
            if (gps.outside) append(" You are outside the outlet area; that is fine, it is recorded.")
            if (gps.poor) append(" GPS is weak; it is recorded as poor accuracy.")
        }
    }

    fun successMessage(visit: VisitDto): String = when (visit.checkOutGpsStatus) {
        "OUTSIDE_RADIUS" -> "Checked out. You were away from the outlet; your location was recorded."
        "GPS_UNAVAILABLE" -> "Checked out without a location (GPS was unavailable)."
        "POOR_ACCURACY" -> "Checked out. GPS was weak; recorded as poor accuracy."
        "MOCK_LOCATION" -> "Checked out. A mock location app was detected and recorded for admin review."
        else -> "Checked out. Visit completed!"
    }
}

/**
 * Check-out (3.4): allowed anywhere. The GPS fix is captured automatically and recorded with distance and accuracy;
 * being outside the outlet radius, a weak fix or no fix at all never blocks it. Offline, the check-out is queued
 * with a stable idempotency key and synced later without duplicates. Any successful or queued check-out stops the
 * visit's reminders at once.
 */
class CheckOutViewModel(
    application: Application,
    tokenManager: TokenManager,
    offlineQueueManager: OfflineQueueManager
) : AndroidViewModel(application) {

    private val repository = VisitRepository(
        visitApi = ApiClient.createVisitApi(tokenManager),
        customerApi = ApiClient.createCustomerApi(tokenManager),
        geoApi = ApiClient.createGeoApi(tokenManager),
        offlineQueueManager = offlineQueueManager,
        tokenManager = tokenManager
    )

    private val _state = MutableStateFlow<CheckOutState>(CheckOutState.Idle)
    val state: StateFlow<CheckOutState> = _state.asStateFlow()

    private val _gps = MutableStateFlow<CheckOutGps>(CheckOutGps.Locating)
    val gps: StateFlow<CheckOutGps> = _gps.asStateFlow()

    private val _visit = MutableStateFlow<VisitDto?>(null)
    val visit: StateFlow<VisitDto?> = _visit.asStateFlow()

    /** One key per check-out attempt on this screen: a double tap or a retry can never complete twice. */
    private var attemptKey: String = UUID.randomUUID().toString()
    private var boundVisitId: String? = null

    fun resetState() {
        _state.value = CheckOutState.Idle
    }

    /** Called when the screen opens: loads the outlet (for the distance) and captures GPS. */
    fun start(visitId: String) {
        if (boundVisitId != visitId) {
            boundVisitId = visitId
            attemptKey = UUID.randomUUID().toString()
            _visit.value = null
        }
        _state.value = CheckOutState.Idle
        viewModelScope.launch {
            (repository.getVisitById(visitId) as? Resource.Success)?.let { _visit.value = it.data }
            refreshLocation()
        }
    }

    fun refreshLocation() {
        _gps.value = CheckOutGps.Locating
        viewModelScope.launch {
            val svc = LocationCaptureService(getApplication())
            val fix: LocationResult? = try {
                svc.getCurrentLocation(timeoutMs = CheckOutRules.GPS_TIMEOUT_MS, requiredAccuracyM = 5_000f)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _gps.value = CheckOutGps.Unavailable(e.message?.take(80) ?: "no fix")
                runCatching { svc.getLastLocation() }.getOrNull()
            }
            if (fix != null && CoordinateValidator.isValidCoordinate(fix.latitude, fix.longitude)) {
                val v = _visit.value
                val distance = if (v?.customerLatitude != null && v.customerLongitude != null) {
                    LocationCaptureService.calculateDistanceM(fix.latitude, fix.longitude, v.customerLatitude, v.customerLongitude)
                } else null
                _gps.value = CheckOutGps.Fix(fix, distance, v?.customerGeofenceRadiusM)
            } else if (_gps.value is CheckOutGps.Locating) {
                _gps.value = CheckOutGps.Unavailable("no fix")
            }
        }
    }

    fun executeCheckOut(visitId: String, notes: String?, source: String?, isOfflineMode: Boolean = false) {
        if (_state.value is CheckOutState.Processing) return
        val fix = (_gps.value as? CheckOutGps.Fix)?.fix
        val now = System.currentTimeMillis()
        viewModelScope.launch {
            _state.value = CheckOutState.Processing
            val res = repository.checkOut(
                visitId,
                fix?.latitude,
                fix?.longitude,
                capturedAtMillis = now,
                accuracyM = fix?.accuracy?.toDouble(),
                isMock = fix?.isMockLocation ?: false,
                notes = notes,
                isOfflineMode = isOfflineMode,
                idempotencyKey = attemptKey,
                source = source ?: "MANUAL",
                locationCapturedAtMillis = fix?.timestamp,
            )
            when (res) {
                is Resource.Success -> {
                    CheckoutReminders.onCheckedOut(getApplication(), visitId)
                    _state.value = CheckOutState.ActionSuccess(res.data, CheckOutRules.successMessage(res.data))
                }
                is Resource.Error -> {
                    if (res.isQueued) {
                        CheckoutReminders.onCheckedOut(getApplication(), visitId)
                        OfflineSyncScheduler.scheduleSync(getApplication())
                        _state.value = CheckOutState.Queued("Check-out saved on this phone. It will sync automatically when the network returns.")
                    } else {
                        _state.value = parseError(res.message, res.code)
                        if (_state.value is CheckOutState.Conflict) CheckoutReminders.onServerClosed(getApplication(), visitId)
                        attemptKey = UUID.randomUUID().toString() // a definitive answer: a new attempt gets a new key
                    }
                }
                else -> {}
            }
        }
    }

    private fun parseError(rawMessage: String, code: Int?): CheckOutState {
        val msg = rawMessage.lowercase()
        return when {
            msg.contains("checkin_required") || msg.contains("check-in is required") ->
                CheckOutState.Conflict("This visit is not checked in on the server, so it cannot be checked out.")
            code == 409 || (code == 422 && msg.contains("invalid_state_transition")) || msg.contains("cannot transition") ->
                CheckOutState.Conflict("Visit status changed on server (e.g. already completed or missed).")
            msg.contains("invalid_visit_duration") ->
                CheckOutState.Error("Your phone's clock looks wrong (check-out before check-in). Set date and time to automatic.")
            else -> CheckOutState.Error(rawMessage)
        }
    }
}
