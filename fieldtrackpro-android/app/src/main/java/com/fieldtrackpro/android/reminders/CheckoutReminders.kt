package com.fieldtrackpro.android.reminders

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.workDataOf
import com.fieldtrackpro.android.MainActivity
import com.fieldtrackpro.android.R
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.VisitDto
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * Entry point for visit check-out reminders ("Are you still at the outlet?"), release 3.4.
 *
 * Scheduling uses WorkManager only (no exact alarms): WorkManager persists work across process death and reboots
 * and re-arms it itself, delays are relative so timezone changes do not matter, and it needs no extra permission.
 * Each visit has ONE pending reminder job. The job alternates between two unique names ("slot" 0/1) so the running
 * job can schedule its successor without cancelling itself; app-side changes cancel both slots and enqueue one.
 */
object CheckoutReminders {
    private const val TAG = "CheckoutReminders"
    const val CHANNEL_ID = "fieldtrack_checkout_reminders"
    const val EXTRA_REMINDER_VISIT_ID = "extra_checkout_reminder_visit_id"
    const val WORK_TAG = "checkout-reminder"
    private const val NOTIFICATION_BASE = 0x4C00_0000

    internal fun workName(visitId: String, slot: Int) = "checkout-reminder-$visitId-$slot"
    fun notificationId(visitId: String): Int = NOTIFICATION_BASE or (visitId.hashCode() and 0x00FF_FFFF)

    private fun store(context: Context) = CheckoutReminderStore.get(context)
    private fun userId(context: Context): String? = TokenManager.getInstance(context).getUserId()

    // ----------------------------------------------------------------------------------------------------------
    // Visit lifecycle hooks
    // ----------------------------------------------------------------------------------------------------------

    /** Check-in succeeded (online) or was queued offline: first reminder in 20 minutes. */
    fun onCheckedIn(context: Context, visitId: String, customerId: String?, outletName: String?, nowMs: Long = System.currentTimeMillis()) {
        val existing = store(context).get(visitId)
        if (existing != null && !existing.checkoutPending) return // already tracked: never a second reminder
        val state = CheckoutReminderPolicy.onCheckIn(visitId, userId(context), customerId, outletName, nowMs)
        store(context).put(state)
        scheduleFromApp(context, state, nowMs)
    }

    /** Check-out sent or queued on this phone: stop everything for the visit at once. */
    fun onCheckedOut(context: Context, visitId: String) {
        store(context).update { m -> m[visitId]?.let { m + (visitId to it.copy(checkoutPending = true, notifiedAtMs = null)) } ?: m }
        cancelWork(context, visitId)
        cancelNotification(context, visitId)
        CheckoutPromptCoordinator.clearIf(visitId)
    }

    /** The server says the visit is no longer open (completed elsewhere, missed, deleted). */
    fun onServerClosed(context: Context, visitId: String) {
        store(context).remove(visitId)
        cancelWork(context, visitId)
        cancelNotification(context, visitId)
        CheckoutPromptCoordinator.clearIf(visitId)
    }

    /** Logout / session expiry / account switch: nothing of the previous user may fire. */
    fun clearAll(context: Context) {
        store(context).all().keys.forEach { cancelNotification(context, it) }
        store(context).clear()
        runCatching { WorkManager.getInstance(context).cancelAllWorkByTag(WORK_TAG) }
        CheckoutPromptCoordinator.clearAll()
    }

    // ----------------------------------------------------------------------------------------------------------
    // Answers
    // ----------------------------------------------------------------------------------------------------------

    /** YES / NO from the popup. Audited to the server (queued until online), and the next reminder re-armed. */
    fun answer(context: Context, visitId: String, response: String, source: String, promptedAtMs: Long?, nowMs: Long = System.currentTimeMillis()) {
        val current = store(context).get(visitId) ?: return
        val next = if (response == "YES") CheckoutReminderPolicy.onYes(current, nowMs) else CheckoutReminderPolicy.onNo(current, nowMs)
        store(context).put(next)
        cancelNotification(context, visitId)
        scheduleFromApp(context, next, nowMs)
        PresenceAnswerWorker.enqueue(
            context,
            visitId = visitId,
            response = response,
            source = source,
            seq = next.seq,
            promptedAtIso = promptedAtMs?.let { Instant.ofEpochMilli(it).toString() },
            respondedAtIso = Instant.ofEpochMilli(nowMs).toString(),
            idempotencyKey = "pres-" + UUID.randomUUID().toString()
        )
    }

    /** Popup closed without YES/NO: stays quiet until the next reminder (already scheduled). */
    fun dismissed(context: Context, visitId: String, nowMs: Long = System.currentTimeMillis()) {
        store(context).update { m -> m[visitId]?.let { m + (visitId to CheckoutReminderPolicy.onDismissed(it, nowMs)) } ?: m }
    }

    // ----------------------------------------------------------------------------------------------------------
    // Reconciliation with the server
    // ----------------------------------------------------------------------------------------------------------

    /** Applies the server's open-visit list (see [CheckoutReminderPolicy.reconcile]) and (re)schedules jobs. */
    fun reconcile(context: Context, openVisits: List<VisitDto>, nowMs: Long = System.currentTimeMillis()) {
        val uid = userId(context) ?: return
        val queue = OfflineQueueManager.getInstance(context).getQueueForUser(uid)
        val queuedIn = queue.filter { it.actionType == "CHECK_IN" }.map { it.visitId }.toSet()
        val queuedOut = queue.filter { it.actionType == "CHECK_OUT" }.map { it.visitId }.toSet()
        val open = openVisits.map {
            OpenVisit(it.id, it.customerId, it.customerName, it.checkInAt?.let { iso -> parseIso(iso) })
        }
        val before = store(context).all()
        val after = store(context).update { m ->
            CheckoutReminderPolicy.reconcile(m, open, uid, queuedIn, queuedOut, nowMs)
        }
        (before.keys - after.keys).forEach { id ->
            cancelWork(context, id)
            cancelNotification(context, id)
            CheckoutPromptCoordinator.clearIf(id)
        }
        after.values.filter { !it.checkoutPending }.forEach { s ->
            if (before[s.visitId]?.nextDueAtMs != s.nextDueAtMs || before[s.visitId]?.checkoutPending == true || s.visitId !in before) {
                scheduleFromApp(context, s, nowMs)
            }
        }
    }

    internal fun parseIso(iso: String): Long? = try {
        java.time.OffsetDateTime.parse(iso).toInstant().toEpochMilli()
    } catch (e: Exception) {
        try { Instant.parse(iso).toEpochMilli() } catch (e2: Exception) { null }
    }

    // ----------------------------------------------------------------------------------------------------------
    // Scheduling
    // ----------------------------------------------------------------------------------------------------------

    private fun scheduleFromApp(context: Context, state: ReminderState, nowMs: Long) {
        cancelWork(context, state.visitId)
        val s = state.copy(workSlot = 0)
        store(context).update { m -> if (m.containsKey(s.visitId)) m + (s.visitId to (m[s.visitId]!!.copy(workSlot = 0))) else m }
        enqueue(context, s.visitId, 0, s.nextDueAtMs - nowMs)
    }

    /** Called by the running worker for the following reminder: uses the OTHER slot so it never cancels itself. */
    internal fun scheduleFromWorker(context: Context, state: ReminderState, nowMs: Long): ReminderState {
        val slot = 1 - state.workSlot
        val s = state.copy(workSlot = slot)
        WorkManager.getInstance(context).cancelUniqueWork(workName(s.visitId, slot))
        enqueue(context, s.visitId, slot, s.nextDueAtMs - nowMs)
        return s
    }

    private fun enqueue(context: Context, visitId: String, slot: Int, delayMs: Long) {
        try {
            val req = OneTimeWorkRequestBuilder<CheckoutReminderWorker>()
                .setInitialDelay(delayMs.coerceAtLeast(0L), TimeUnit.MILLISECONDS)
                .setInputData(workDataOf(CheckoutReminderWorker.KEY_VISIT_ID to visitId, CheckoutReminderWorker.KEY_SLOT to slot))
                .addTag(WORK_TAG)
                .addTag("$WORK_TAG-$visitId")
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(workName(visitId, slot), ExistingWorkPolicy.REPLACE, req)
        } catch (e: Exception) {
            Log.w(TAG, "Could not schedule reminder: ${e.javaClass.simpleName}")
        }
    }

    private fun cancelWork(context: Context, visitId: String) {
        runCatching {
            val wm = WorkManager.getInstance(context)
            wm.cancelUniqueWork(workName(visitId, 0))
            wm.cancelUniqueWork(workName(visitId, 1))
        }
    }

    // ----------------------------------------------------------------------------------------------------------
    // Notification
    // ----------------------------------------------------------------------------------------------------------

    fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "Check-out reminders", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Asks whether you are still at the outlet while a visit is checked in"
                enableVibration(true)
            }
            (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(ch)
        }
    }

    /** Returns false when notifications are blocked (the popup still appears when the app is opened). */
    internal fun showNotification(context: Context, s: ReminderState): Boolean {
        val nm = NotificationManagerCompat.from(context)
        if (!nm.areNotificationsEnabled()) return false
        ensureChannel(context)
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_REMINDER_VISIT_ID, s.visitId)
        }
        val pi = PendingIntent.getActivity(
            context, notificationId(s.visitId), intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val outlet = s.outletName?.takeIf { it.isNotBlank() } ?: "the outlet"
        val text = "You are still checked in at $outlet. Tap to confirm you are still there, or check out."
        val n = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_mark)
            .setContentTitle("Are you still at $outlet?")
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        return try {
            // Same id per visit: a later reminder replaces the earlier one, never a second notification.
            nm.notify(notificationId(s.visitId), n)
            true
        } catch (e: SecurityException) {
            false
        }
    }

    fun cancelNotification(context: Context, visitId: String) {
        runCatching { NotificationManagerCompat.from(context).cancel(notificationId(visitId)) }
    }
}
