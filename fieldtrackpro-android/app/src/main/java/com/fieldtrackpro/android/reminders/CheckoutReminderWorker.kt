package com.fieldtrackpro.android.reminders

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.remote.ApiClient
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Fires one check-out reminder for one visit, then schedules the next (20 min later) until the visit is checked out.
 * Works offline: the server check is best effort, the notification and the next reminder never depend on it.
 */
class CheckoutReminderWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    companion object {
        const val KEY_VISIT_ID = "visit_id"
        const val KEY_SLOT = "slot"
        private const val TAG = "CheckoutReminderWorker"

        /** Server status of a visit (IN_PROGRESS, COMPLETED...), null when unknown/offline. Replaceable in tests. */
        @androidx.annotation.VisibleForTesting
        internal var statusProbe: (suspend (Context, String) -> String?)? = null
    }

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val visitId = inputData.getString(KEY_VISIT_ID) ?: return Result.success()
        val store = CheckoutReminderStore.get(ctx)
        val tokenManager = TokenManager.getInstance(ctx)
        val state = store.get(visitId) ?: return Result.success()
        if (!tokenManager.isLoggedIn() || state.userId != tokenManager.getUserId()) return Result.success()
        if (state.checkoutPending) return Result.success()

        val now = System.currentTimeMillis()
        if (now < state.nextDueAtMs - CheckoutReminderPolicy.EARLY_TOLERANCE_MS) {
            // Woken early (or the clock moved): just re-arm for the due time.
            val re = CheckoutReminders.scheduleFromWorker(ctx, CheckoutReminderPolicy.normalize(state, now), now)
            store.update { m -> if (m[visitId]?.checkoutPending == false) m + (visitId to re) else m }
            return Result.success()
        }

        // Best effort: never remind for a visit the server already closed (checked out elsewhere / by an admin).
        if (isClosedOnServer(tokenManager, visitId)) {
            CheckoutReminders.onServerClosed(ctx, visitId)
            return Result.success()
        }

        // Re-read under the lock: the user may have answered or checked out while we were on the network.
        var fired: ReminderState? = null
        store.update { m ->
            val cur = m[visitId] ?: return@update m
            val next = CheckoutReminderPolicy.onReminderFired(cur, System.currentTimeMillis()) ?: return@update m
            fired = next
            m + (visitId to next)
        }
        val s = fired ?: return Result.success()
        val shown = CheckoutReminders.showNotification(ctx, s)
        if (!shown) Log.i(TAG, "Reminder raised without a notification (notifications blocked); popup will show in app")
        CheckoutPromptCoordinator.onReminderRaised(s)
        val scheduled = CheckoutReminders.scheduleFromWorker(ctx, s, System.currentTimeMillis())
        store.update { m -> if (m[visitId]?.checkoutPending == false) m + (visitId to m[visitId]!!.copy(workSlot = scheduled.workSlot)) else m }
        return Result.success()
    }

    private suspend fun isClosedOnServer(tokenManager: TokenManager, visitId: String): Boolean {
        statusProbe?.let { probe ->
            val st = probe(applicationContext, visitId) ?: return false
            return st != "IN_PROGRESS" && st != "FLAGGED"
        }
        return realServerCheck(tokenManager, visitId)
    }

    private suspend fun realServerCheck(tokenManager: TokenManager, visitId: String): Boolean = try {
        withTimeoutOrNull(15_000L) {
            val r = ApiClient.createVisitApi(tokenManager).getVisitById(visitId)
            when {
                r.isSuccessful -> r.body()?.status.let { it != null && it != "IN_PROGRESS" && it != "FLAGGED" }
                r.code() == 404 -> true
                else -> false
            }
        } ?: false
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        false // offline: keep reminding
    }
}
