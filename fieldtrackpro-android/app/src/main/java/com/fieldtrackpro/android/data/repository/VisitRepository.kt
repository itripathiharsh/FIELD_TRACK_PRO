package com.fieldtrackpro.android.data.repository

import com.fieldtrackpro.android.data.api.CustomerApi
import com.fieldtrackpro.android.data.api.DashboardApi
import com.fieldtrackpro.android.data.api.GeoApi
import com.fieldtrackpro.android.data.api.VisitApi
import com.fieldtrackpro.android.data.local.ConflictType
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.PendingAction
import com.fieldtrackpro.android.data.local.SyncConflict
import com.fieldtrackpro.android.data.local.SyncErrorClass
import com.fieldtrackpro.android.data.local.SyncErrorPolicy
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.AdHocVisitCreateRequest
import com.fieldtrackpro.android.data.model.CheckInRequest
import com.fieldtrackpro.android.data.model.CheckOutRequest
import com.fieldtrackpro.android.data.model.CustomerDto
import com.fieldtrackpro.android.data.model.DashboardSummaryDto
import com.fieldtrackpro.android.data.model.EmployeeDayDashboardDto
import com.fieldtrackpro.android.data.model.GeoVerificationLogDto
import com.fieldtrackpro.android.data.model.LocationVerifyRequest
import com.fieldtrackpro.android.data.model.LocationVerifyResponse
import com.fieldtrackpro.android.data.model.SyncResult
import com.fieldtrackpro.android.data.model.VisitDto
import com.fieldtrackpro.android.data.remote.ApiClient
import java.time.Instant
import java.util.UUID

/**
 * Visit repository for managing visit lifecycle, geo verification, offline sync, and dashboard summaries.
 *
 * APP-CUST-001 / APP-CUST-002: Eliminated N+1 sequential customer queries; VisitDto contains customer details inline.
 * APP-API-002: Offline queue pauses on 401 and preserves queued actions without deletion.
 * APP-NAV-003: Integrated backend dashboard summary aggregates.
 */
class VisitRepository(
    private val visitApi: VisitApi,
    private val customerApi: CustomerApi,
    private val geoApi: GeoApi,
    private val offlineQueueManager: OfflineQueueManager,
    private val dashboardApi: DashboardApi? = null,
    private val tokenManager: TokenManager? = null,
    private val workdayApi: com.fieldtrackpro.android.data.api.WorkdayApi? = null,
    private val collectionApi: com.fieldtrackpro.android.data.api.CollectionApi? = null,
    private val outletProofApi: com.fieldtrackpro.android.data.api.OutletProofApi? = null,
) {
    suspend fun getVisits(
        status: String? = null,
        search: String? = null,
        skip: Int = 0,
        limit: Int = 50
    ): Resource<List<VisitDto>> {
        return try {
            val response = visitApi.getVisits(
                status = status,
                search = search,
                skip = skip,
                limit = limit
            )
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to fetch visits (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun getTodayVisits(
        status: String? = null,
        search: String? = null,
        skip: Int = 0,
        limit: Int = 50
    ): Resource<List<VisitDto>> {
        return try {
            val response = visitApi.getMyTodayVisits(
                status = status,
                search = search,
                skip = skip,
                limit = limit
            )
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to fetch today's visits (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun createAdHocVisit(
        customerId: String,
        adhocReason: String,
        adhocNotes: String? = null,
        scheduledAt: String? = null,
        requiredFormId: String? = null
    ): Resource<VisitDto> {
        return try {
            val response = visitApi.createAdHocVisit(
                AdHocVisitCreateRequest(
                    customerId = customerId,
                    adhocReason = adhocReason,
                    adhocNotes = adhocNotes,
                    scheduledAt = scheduledAt,
                    requiredFormId = requiredFormId
                )
            )
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to initiate ad-hoc visit (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun searchCustomers(
        query: String,
        skip: Int = 0,
        limit: Int = 50
    ): Resource<List<CustomerDto>> {
        return try {
            val response = customerApi.getCustomers(
                skip = skip,
                limit = limit,
                search = query.ifBlank { null }
            )
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to search customers (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun getVisitById(visitId: String): Resource<VisitDto> {
        return try {
            val response = visitApi.getVisitById(visitId)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Visit not found (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun getDashboardSummary(): Resource<DashboardSummaryDto> {
        if (dashboardApi == null) return Resource.Error("Dashboard API not initialized")
        return try {
            val response = dashboardApi.getDashboardSummary(month = "LIVE")
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to fetch dashboard summary (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun getMyDayDashboard(): Resource<EmployeeDayDashboardDto> {
        if (dashboardApi == null) return Resource.Error("Dashboard API not initialized")
        return try {
            val response = dashboardApi.getMyDayDashboard()
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to fetch my day dashboard (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun checkIn(
        visitId: String,
        latitude: Double,
        longitude: Double,
        capturedAtMillis: Long,
        accuracyM: Double,
        isMock: Boolean = false,
        isOfflineMode: Boolean = false,
        skipEnqueueOnFailure: Boolean = false,
        idempotencyKey: String? = null,
    ): Resource<VisitDto> {
        val currentUserId = tokenManager?.getUserId()
        val key = idempotencyKey ?: UUID.randomUUID().toString()
        if (isOfflineMode) {
            offlineQueueManager.enqueueAction(
                PendingAction(
                    userId = currentUserId,
                    visitId = visitId,
                    actionType = "CHECK_IN",
                    latitude = latitude,
                    longitude = longitude,
                    timestamp = capturedAtMillis,
                    accuracyM = accuracyM,
                    isMockLocation = isMock
                )
            )
            return Resource.Error("Network offline. Action queued for sync.", isQueued = true)
        }

        return try {
            val req = CheckInRequest(
                latitude = latitude,
                longitude = longitude,
                accuracyM = accuracyM,
                isMockLocation = isMock,
                capturedAt = Instant.ofEpochMilli(capturedAtMillis).toString(),
                idempotencyKey = key,
            )
            val response = visitApi.checkIn(visitId, req)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errBody = response.errorBody()?.string() ?: "Check-in failed"
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Check-in rejected (${response.code()}): $errBody"), response.code())
            }
        } catch (e: Exception) {
            if (!skipEnqueueOnFailure) {
                offlineQueueManager.enqueueAction(
                    PendingAction(
                        userId = currentUserId,
                        visitId = visitId,
                        actionType = "CHECK_IN",
                        latitude = latitude,
                        longitude = longitude,
                        timestamp = capturedAtMillis,
                        accuracyM = accuracyM,
                        isMockLocation = isMock
                    )
                )
            }
            Resource.Error("Network error during check-in. Queued for offline sync.", isQueued = true)
        }
    }

    /**
     * Check-out (3.4) is allowed anywhere: [latitude]/[longitude]/[accuracyM] may be null when there is no GPS fix.
     * The same [idempotencyKey] is used for the online attempt AND the queued copy (the queue entry's id), so a lost
     * response followed by a replay can never complete the visit twice; the server also returns an already
     * completed visit unchanged.
     */
    suspend fun checkOut(
        visitId: String,
        latitude: Double?,
        longitude: Double?,
        capturedAtMillis: Long,
        accuracyM: Double?,
        isMock: Boolean = false,
        notes: String? = null,
        isOfflineMode: Boolean = false,
        skipEnqueueOnFailure: Boolean = false,
        idempotencyKey: String? = null,
        source: String? = null,
        locationCapturedAtMillis: Long? = null,
    ): Resource<VisitDto> {
        val currentUserId = tokenManager?.getUserId()
        val key = idempotencyKey ?: UUID.randomUUID().toString()
        val hasFix = latitude != null && longitude != null
        fun queued(): PendingAction = PendingAction(
            id = key,
            userId = currentUserId,
            visitId = visitId,
            actionType = "CHECK_OUT",
            latitude = latitude ?: 0.0,
            longitude = longitude ?: 0.0,
            timestamp = capturedAtMillis,
            notes = notes,
            accuracyM = accuracyM,
            isMockLocation = isMock,
            gpsUnavailable = !hasFix,
            source = source
        )
        if (isOfflineMode) {
            offlineQueueManager.enqueueAction(queued())
            return Resource.Error("Network offline. Action queued for sync.", isQueued = true)
        }

        return try {
            val req = CheckOutRequest(
                latitude = if (hasFix) latitude else null,
                longitude = if (hasFix) longitude else null,
                accuracyM = if (hasFix) accuracyM else null,
                isMockLocation = isMock,
                capturedAt = Instant.ofEpochMilli(capturedAtMillis).toString(),
                locationCapturedAt = locationCapturedAtMillis?.let { Instant.ofEpochMilli(it).toString() },
                idempotencyKey = key,
                notes = notes,
                source = source,
            )
            val response = visitApi.checkOut(visitId, req)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else if (!skipEnqueueOnFailure && SyncErrorPolicy.isTransient(response.code())) {
                // 5xx/408/429: the server may not have it; keep it queued (same key) instead of losing it.
                offlineQueueManager.enqueueAction(queued())
                Resource.Error("Server busy during check-out. Queued for sync.", response.code(), isQueued = true)
            } else {
                val errBody = response.errorBody()?.string() ?: "Check-out failed"
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Check-out rejected (${response.code()}): $errBody"), response.code())
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            if (!skipEnqueueOnFailure) {
                offlineQueueManager.enqueueAction(queued())
            }
            Resource.Error("Network error during check-out. Queued for offline sync.", isQueued = true)
        }
    }

    /** 3.4: my checked-in, not checked-out visits (any day). */
    suspend fun getMyOpenVisits(): Resource<List<VisitDto>> = try {
        val r = visitApi.getMyOpenVisits()
        if (r.isSuccessful && r.body() != null) Resource.Success(r.body()!!) else Resource.Error("HTTP ${r.code()}", r.code())
    } catch (e: kotlinx.coroutines.CancellationException) {
        throw e
    } catch (e: Exception) {
        Resource.Error("Network error")
    }

    suspend fun verifyLocation(
        customerId: String,
        latitude: Double,
        longitude: Double,
        accuracyM: Double = 10.0,
        isMockLocation: Boolean = false
    ): Resource<LocationVerifyResponse> {
        return try {
            val req = LocationVerifyRequest(
                customerId = customerId,
                latitude = latitude,
                longitude = longitude,
                accuracyM = accuracyM,
                isMockLocation = isMockLocation
            )
            val response = geoApi.verifyLocation(req)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Location pre-check failed (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error("Location service error: ${e.localizedMessage}")
        }
    }

    suspend fun getVisitGeoLogs(visitId: String): Resource<List<GeoVerificationLogDto>> {
        return try {
            val response = visitApi.getVisitGeoLogs(visitId)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to fetch geo logs (${response.code()})"), response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    /**
     * Sync offline queue with conflict detection and user isolation.
     *
     * APP-API-002:
     * - When a 401 is received, pauses sync immediately and leaves all queued actions intact.
     * - User Isolation: Actions belonging to a different user are skipped and preserved for when that user logs in.
     * - Returns a [SyncResult] containing synced count and detected conflicts.
     */
    suspend fun syncOfflineQueue(activeUserId: String? = tokenManager?.getUserId()): SyncResult {
        val effectiveUserId = activeUserId ?: tokenManager?.getUserId()
        if (effectiveUserId.isNullOrBlank()) {
            // Unauthenticated: cannot sync actions without an active user session
            return SyncResult(syncedCount = 0, conflicts = emptyList())
        }

        // Per-user view (also adopts legacy un-owned entries): another employee's items are never touched.
        val queue = offlineQueueManager.getQueueForUser(effectiveUserId)
        var syncedCount = 0
        val conflicts = mutableListOf<SyncConflict>()
        var retryableFailures = 0
        // Visits whose check-in/out failed transiently this pass: their payments wait for the next run so they
        // are always replayed AFTER the visit actions.
        val visitsWithPendingVisitActions = mutableSetOf<String>()

        // Forced password change (403 PASSWORD_CHANGE_REQUIRED): pause - queue intact, nothing failed or
        // conflicted - and resume once the password has been changed (see OfflineSyncScheduler).
        fun passwordChangePending() = tokenManager?.isPasswordChangeRequired() == true
        fun pausedResult() = SyncResult(
            syncedCount, conflicts,
            pausedForAuth = true,
            retryableFailures = retryableFailures,
            pausedForPasswordChange = passwordChangePending()
        )
        // L2: if the active user changed (logout / user switch) mid-run, stop replaying immediately: the
        // remaining entries belong to the previous user and must never be sent under the new session.
        fun activeUserChanged(): Boolean {
            val tm = tokenManager ?: return false
            val current = tm.getUserId()
            return (current != null && current != effectiveUserId) || !tm.isLoggedIn()
        }

        // Payments are replayed after every check-in/out/workday action (stable sort keeps capture order).
        // Outlet photos go FIRST: they are the most time-sensitive (the server only accepts a fresh capture).
        for (action in queue.sortedBy { if (it.isOutletProof) -1 else if (it.isPayment) 1 else 0 }) {
            // User Isolation: If action is tagged with a userId that does NOT match the active session, skip it
            if (action.userId != null && action.userId != effectiveUserId) {
                continue
            }
            if (passwordChangePending()) return pausedResult()
            if (activeUserChanged()) {
                return SyncResult(syncedCount, conflicts, retryableFailures = retryableFailures)
            }

            if (action.isOutletProof) {
                val oApi = outletProofApi ?: tokenManager?.let { ApiClient.createOutletProofApi(it) }
                if (oApi == null) {
                    retryableFailures++
                    continue
                }
                when (val outcome = OutletProofQueueProcessor(oApi, offlineQueueManager).replay(action)) {
                    is OutletProofReplayOutcome.Synced -> syncedCount++
                    is OutletProofReplayOutcome.AuthExpired -> return pausedResult()
                    is OutletProofReplayOutcome.Retry -> retryableFailures++
                    is OutletProofReplayOutcome.Skipped -> Unit // the dedicated upload worker has it
                    is OutletProofReplayOutcome.Conflict -> {
                        offlineQueueManager.moveToConflict(outcome.conflict)
                        conflicts.add(outcome.conflict)
                    }
                }
                continue
            }

            if (action.isPayment) {
                if (action.visitId in visitsWithPendingVisitActions) {
                    retryableFailures++
                    continue
                }
                val cApi = collectionApi ?: tokenManager?.let { ApiClient.createCollectionApi(it) }
                if (cApi == null) {
                    retryableFailures++
                    continue
                }
                when (val outcome = PaymentQueueProcessor(cApi, offlineQueueManager).replay(action)) {
                    is PaymentReplayOutcome.Synced -> syncedCount++
                    is PaymentReplayOutcome.AuthExpired -> return pausedResult()
                    is PaymentReplayOutcome.Retry -> retryableFailures++
                    is PaymentReplayOutcome.Conflict -> {
                        offlineQueueManager.moveToConflict(outcome.conflict)
                        conflicts.add(outcome.conflict)
                    }
                }
                continue
            }

            // Check current visit status before attempting sync (for visit-specific actions)
            if (action.actionType in listOf("CHECK_IN", "CHECK_OUT")) {
                val visitStatus = getVisitById(action.visitId)
                if (visitStatus is Resource.Error && (visitStatus.code == 401 || (visitStatus.code == 403 && passwordChangePending()))) {
                    // 401 Auth expired (or forced password change): pause without modifying the queue
                    return pausedResult()
                }

                if (visitStatus is Resource.Error && SyncErrorPolicy.classify(visitStatus.code) == SyncErrorClass.NOT_AVAILABLE) {
                    // 404: visit gone / reassigned. Never retry forever: move to conflicts and tell the user.
                    val gone = SyncErrorPolicy.notAvailableConflict(action)
                    offlineQueueManager.moveToConflict(gone)
                    conflicts.add(gone)
                    continue
                }

                if (visitStatus is Resource.Success) {
                    val visit = visitStatus.data
                    if (action.actionType == "CHECK_OUT" && visit.status == "COMPLETED") {
                        // Already checked out on the server (this same check-out whose response was lost, or one
                        // made elsewhere). Idempotent: drop the queued copy instead of raising a conflict.
                        offlineQueueManager.removeAction(action.id)
                        syncedCount++
                        continue
                    }
                    val conflict = detectConflict(action, visit.status)
                    if (conflict != null) {
                        offlineQueueManager.saveConflict(conflict)
                        conflicts.add(conflict)
                        continue
                    }
                }
            }

            val res = when (action.actionType) {
                "START_DAY" -> {
                    val wApi = workdayApi ?: (tokenManager?.let { ApiClient.createWorkdayApi(it) })
                    if (wApi != null) {
                        val repo = WorkdayRepository(wApi, offlineQueueManager, tokenManager)
                        repo.startDay(
                            action.latitude, action.longitude,
                            accuracyM = action.accuracyM,
                            notes = action.notes,
                            capturedAtMillis = action.timestamp,
                            skipEnqueueOnFailure = true,
                        )
                    } else {
                        Resource.Error("Missing Workday API client")
                    }
                }
                "END_DAY" -> {
                    val wApi = workdayApi ?: (tokenManager?.let { ApiClient.createWorkdayApi(it) })
                    if (wApi != null) {
                        val repo = WorkdayRepository(wApi, offlineQueueManager, tokenManager)
                        repo.endDay(
                            action.latitude, action.longitude,
                            accuracyM = action.accuracyM,
                            notes = action.notes,
                            capturedAtMillis = action.timestamp,
                            skipEnqueueOnFailure = true,
                        )
                    } else {
                        Resource.Error("Missing Workday API client")
                    }
                }
                "CHECK_IN" -> {
                    checkIn(
                        action.visitId, action.latitude, action.longitude,
                        capturedAtMillis = action.timestamp,
                        accuracyM = action.accuracyM ?: 0.0,
                        isMock = action.isMockLocation,
                        isOfflineMode = false,
                        idempotencyKey = action.id,
                        skipEnqueueOnFailure = true,
                    )
                }
                else -> {
                    checkOut(
                        action.visitId,
                        if (action.gpsUnavailable) null else action.latitude,
                        if (action.gpsUnavailable) null else action.longitude,
                        capturedAtMillis = action.timestamp,
                        accuracyM = if (action.gpsUnavailable) null else action.accuracyM,
                        isMock = action.isMockLocation,
                        notes = action.notes,
                        isOfflineMode = false,
                        idempotencyKey = action.id,
                        skipEnqueueOnFailure = true,
                        source = "OFFLINE_SYNC",
                    )
                }
            }

            when (res) {
                is Resource.Success -> {
                    offlineQueueManager.removeAction(action.id)
                    syncedCount++
                }
                is Resource.Error -> {
                    if (res.code == 401 || (res.code == 403 && passwordChangePending())) {
                        // 401 Auth expired (or forced password change): pause synchronization, preserve queue items
                        return pausedResult()
                    }
                    if (SyncErrorPolicy.classify(res.code) == SyncErrorClass.NOT_AVAILABLE) {
                        // 404: record no longer accessible. Surface as a conflict and stop retrying it.
                        val notAvailable = SyncErrorPolicy.notAvailableConflict(action)
                        offlineQueueManager.moveToConflict(notAvailable)
                        conflicts.add(notAvailable)
                        continue
                    }
                    val conflict = detectConflictFromError(action, res.message, res.code)
                    if (conflict != null) {
                        offlineQueueManager.saveConflict(conflict)
                        conflicts.add(conflict)
                    }
                    // Network failure (no HTTP code) or server 5xx: the action stays queued; ask for a retry.
                    if (res.code == null || res.code >= 500) {
                        retryableFailures++
                        visitsWithPendingVisitActions.add(action.visitId)
                    }
                }
                is Resource.Loading -> { /* no-op */ }
            }
        }

        return SyncResult(syncedCount = syncedCount, conflicts = conflicts, retryableFailures = retryableFailures)
    }

    private fun detectConflict(action: PendingAction, serverStatus: String?): SyncConflict? =
        Companion.detectConflict(action, serverStatus)

    private fun detectConflictFromError(action: PendingAction, errorMessage: String?, errorCode: Int?): SyncConflict? =
        Companion.detectConflictFromError(action, errorMessage, errorCode)

    companion object {
        fun detectConflict(action: PendingAction, serverStatus: String?): SyncConflict? {
            if (serverStatus == null) return null
            return when {
                action.actionType == "CHECK_IN" && serverStatus == "COMPLETED" -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.STATUS_CHANGED,
                    serverStatus = serverStatus,
                    message = "Visit was already completed on server before check-in sync"
                )
                action.actionType == "CHECK_OUT" && serverStatus == "COMPLETED" -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.STATUS_CHANGED,
                    serverStatus = serverStatus,
                    message = "Visit was already completed on server before check-out sync"
                )
                action.actionType == "CHECK_IN" && serverStatus == "MISSED" -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.STATUS_CHANGED,
                    serverStatus = serverStatus,
                    message = "Visit was marked as missed on server"
                )
                action.actionType == "CHECK_OUT" && serverStatus == "PENDING" -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.STATUS_CHANGED,
                    serverStatus = serverStatus,
                    message = "Cannot check out: visit has not been checked in"
                )
                else -> null
            }
        }

        fun detectConflictFromError(action: PendingAction, errorMessage: String?, errorCode: Int?): SyncConflict? {
            if (errorMessage == null) return null
            return when {
                errorCode == 404 -> SyncErrorPolicy.notAvailableConflict(action)
                errorCode == 422 && errorMessage.contains("GEO_VERIFICATION_FAILED", ignoreCase = true) -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.GEO_VALIDATION_FAILED,
                    serverStatus = null,
                    message = errorMessage
                )
                errorCode == 409 || errorMessage.contains("conflict", ignoreCase = true) -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.SERVER_REJECTED,
                    serverStatus = null,
                    message = errorMessage
                )
                errorMessage.contains("not found", ignoreCase = true) -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.VISIT_UNAVAILABLE,
                    serverStatus = null,
                    message = errorMessage
                )
                errorCode != null && errorCode >= 500 -> SyncConflict(
                    pendingAction = action,
                    conflictType = ConflictType.NETWORK_ERROR,
                    serverStatus = null,
                    message = errorMessage
                )
                else -> null
            }
        }
    }
}
