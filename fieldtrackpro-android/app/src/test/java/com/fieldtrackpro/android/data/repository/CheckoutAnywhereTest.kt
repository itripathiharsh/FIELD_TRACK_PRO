package com.fieldtrackpro.android.data.repository

import com.fieldtrackpro.android.data.api.CustomerApi
import com.fieldtrackpro.android.data.api.GeoApi
import com.fieldtrackpro.android.data.api.VisitApi
import com.fieldtrackpro.android.data.local.InMemorySharedPreferences
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.CheckOutRequest
import com.fieldtrackpro.android.data.model.VisitDto
import com.fieldtrackpro.android.services.LocationResult
import com.fieldtrackpro.android.ui.viewmodel.CheckOutGps
import com.fieldtrackpro.android.ui.viewmodel.CheckOutRules
import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Response
import java.io.IOException
import java.lang.reflect.Proxy

/** 3.4 check-out anywhere: optional GPS, stable idempotency key, offline queue, idempotent replay. */
class CheckoutAnywhereTest {

    private val sent = mutableListOf<CheckOutRequest>()
    private var checkoutAnswer: () -> Response<VisitDto> = { Response.success(visit("COMPLETED")) }
    private var serverStatus = "IN_PROGRESS"

    private fun visit(status: String) = VisitDto(id = "v1", customerId = "c1", employeeId = "e1", scheduledAt = "2026-11-25T04:00:00Z", status = status)

    private inline fun <reified T> stub(crossinline handler: (String, Array<Any?>) -> Any?): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, m, args ->
            when (m.name) {
                "toString" -> "stub"; "hashCode" -> 1; "equals" -> false
                else -> handler(m.name, args ?: emptyArray())
            }
        } as T

    private val visitApi: VisitApi = stub { name, args ->
        when (name) {
            "checkOut" -> { sent += args[1] as CheckOutRequest; checkoutAnswer() }
            "getVisitById" -> Response.success(visit(serverStatus))
            else -> throw IllegalStateException("unexpected $name")
        }
    }

    private val tokens = TokenManager(null, InMemorySharedPreferences()).apply {
        saveTokens("a", "r"); saveUserProfile("N", null, "EMPLOYEE", id = "u1")
    }
    private val queue = OfflineQueueManager(InMemorySharedPreferences())
    private val repo = VisitRepository(visitApi, stub<CustomerApi> { _, _ -> null }, stub<GeoApi> { _, _ -> null }, queue, tokenManager = tokens)

    @Test fun checkoutWithoutGpsSendsNoCoordinates() = runBlocking {
        val r = repo.checkOut("v1", null, null, capturedAtMillis = 1_000L, accuracyM = null, idempotencyKey = "k1", source = "REMINDER_NO")
        assertTrue(r is Resource.Success)
        val req = sent.single()
        assertNull(req.latitude); assertNull(req.longitude); assertNull(req.accuracyM)
        assertEquals("REMINDER_NO", req.source)
        assertEquals("k1", req.idempotencyKey)
    }

    @Test fun checkoutFarAwaySendsTheFixUnchanged() = runBlocking {
        repo.checkOut("v1", 28.7, 77.3, capturedAtMillis = 2_000L, accuracyM = 250.0, idempotencyKey = "k2", locationCapturedAtMillis = 1_500L)
        val req = sent.single()
        assertEquals(28.7, req.latitude!!, 0.0)
        assertEquals(250.0, req.accuracyM!!, 0.0)
        assertTrue(req.locationCapturedAt!!.startsWith("1970-01-01T00:00:01.5"))
    }

    @Test fun networkLossQueuesWithTheSameKey_andReplayIsIdempotent() = runBlocking {
        checkoutAnswer = { throw IOException("no network") }
        val r = repo.checkOut("v1", null, null, capturedAtMillis = 3_000L, accuracyM = null, idempotencyKey = "k3", source = "REMINDER_NO")
        assertTrue(r is Resource.Error && r.isQueued)
        val queued = queue.getQueue().single()
        assertEquals("k3", queued.id)
        assertTrue(queued.gpsUnavailable)
        assertEquals("CHECK_OUT", queued.actionType)

        // network back: the replay sends the same key, no coordinates, source OFFLINE_SYNC
        checkoutAnswer = { Response.success(visit("COMPLETED")) }
        sent.clear()
        repo.syncOfflineQueue("u1")
        val replay = sent.single()
        assertEquals("k3", replay.idempotencyKey)
        assertNull(replay.latitude)
        assertEquals("OFFLINE_SYNC", replay.source)
        assertTrue(queue.getQueue().isEmpty())
        assertTrue(queue.getConflicts().isEmpty())
    }

    @Test fun serverBusyQueuesInsteadOfLosingTheCheckout() = runBlocking {
        checkoutAnswer = { Response.error(503, "{}".toResponseBody("application/json".toMediaTypeOrNull())) }
        val r = repo.checkOut("v1", 1.0, 2.0, capturedAtMillis = 4_000L, accuracyM = 5.0, idempotencyKey = "k4")
        assertTrue(r is Resource.Error && r.isQueued)
        assertEquals("k4", queue.getQueue().single().id)
    }

    @Test fun definitiveRejectionIsNotQueued() = runBlocking {
        checkoutAnswer = { Response.error(400, """{"error":{"code":"CHECKIN_REQUIRED"}}""".toResponseBody("application/json".toMediaTypeOrNull())) }
        val r = repo.checkOut("v1", 1.0, 2.0, capturedAtMillis = 4_000L, accuracyM = 5.0, idempotencyKey = "k5")
        assertTrue(r is Resource.Error && !r.isQueued)
        assertTrue(queue.getQueue().isEmpty())
    }

    @Test fun queuedCheckoutForAVisitAlreadyCompletedOnServerIsDroppedNotAConflict() = runBlocking {
        checkoutAnswer = { throw IOException("offline") }
        repo.checkOut("v1", 1.0, 2.0, capturedAtMillis = 5_000L, accuracyM = 5.0, idempotencyKey = "k6")
        serverStatus = "COMPLETED" // e.g. the lost-response case: the first attempt actually reached the server
        sent.clear()
        repo.syncOfflineQueue("u1")
        assertTrue(sent.isEmpty())
        assertTrue(queue.getQueue().isEmpty())
        assertTrue(queue.getConflicts().isEmpty())
    }

    @Test fun gpsDescriptionsNeverBlockAndSayWhatIsRecorded() {
        val fix = LocationResult(28.0, 77.0, 12f, false, 0L)
        assertTrue(CheckOutRules.describe(CheckOutGps.Fix(fix, 2400.0, 75)).contains("2.4 km from the outlet"))
        assertTrue(CheckOutRules.describe(CheckOutGps.Fix(fix, 2400.0, 75)).contains("outside the outlet area"))
        assertFalse(CheckOutRules.describe(CheckOutGps.Fix(fix, 30.0, 75)).contains("outside"))
        assertTrue(CheckOutRules.describe(CheckOutGps.Fix(fix.copy(accuracy = 400f), 30.0, 75)).contains("poor accuracy"))
        assertTrue(CheckOutRules.describe(CheckOutGps.Unavailable("no fix")).contains("You can still check out"))
        assertEquals("Checked out without a location (GPS was unavailable).",
            CheckOutRules.successMessage(visit("COMPLETED").copy(checkOutGpsStatus = "GPS_UNAVAILABLE")))
    }
}
