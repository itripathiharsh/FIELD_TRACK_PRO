package com.fieldtrackpro.android.reminders

import com.google.gson.annotations.SerializedName

/**
 * Reminder state for ONE checked-in visit, persisted on the phone (survives process death, reboot, offline).
 * All times are epoch milliseconds (UTC), so a timezone change does not move a reminder.
 */
data class ReminderState(
    @SerializedName("visitId") val visitId: String,
    @SerializedName("userId") val userId: String?,
    @SerializedName("customerId") val customerId: String? = null,
    @SerializedName("outletName") val outletName: String? = null,
    @SerializedName("checkedInAtMs") val checkedInAtMs: Long,
    /** When the next reminder notification is due. */
    @SerializedName("nextDueAtMs") val nextDueAtMs: Long,
    /** Number of reminders raised so far for this visit. */
    @SerializedName("seq") val seq: Int = 0,
    /** Set while a raised reminder is unanswered: the YES/NO popup is shown when the app is opened. */
    @SerializedName("notifiedAtMs") val notifiedAtMs: Long? = null,
    @SerializedName("lastAnswer") val lastAnswer: String? = null,
    @SerializedName("lastAnswerAtMs") val lastAnswerAtMs: Long? = null,
    /** A check-out was made on this phone (sent or queued offline): never remind again for this visit. */
    @SerializedName("checkoutPending") val checkoutPending: Boolean = false,
    /** Which of the two WorkManager slots holds the next reminder (see CheckoutReminderScheduler). */
    @SerializedName("workSlot") val workSlot: Int = 0,
    @SerializedName("createdAtMs") val createdAtMs: Long = checkedInAtMs
)

/** One server-side open visit, as needed for reconciliation. */
data class OpenVisit(val visitId: String, val customerId: String?, val outletName: String?, val checkedInAtMs: Long?)

/**
 * Pure reminder rules (unit tested; no Android).
 *
 * - first reminder [INTERVAL_MS] after check-in; YES -> again [INTERVAL_MS] later; no answer -> the reminder fires
 *   again [INTERVAL_MS] after the previous one; NO -> the app starts check-out (and if that is abandoned the visit
 *   is reminded again later); check-out -> the state is removed, so nothing is ever shown for a checked-out visit.
 * - one state per visit id (a map key), so there can never be two reminders or prompts for the same visit.
 */
object CheckoutReminderPolicy {
    const val INTERVAL_MS: Long = 20L * 60 * 1000

    /** A worker that wakes up this much early still counts as on time (WorkManager may batch). */
    const val EARLY_TOLERANCE_MS: Long = 60_000L

    /** A visit that the server does not list yet (e.g. just checked in) is kept at least this long. */
    const val NEW_STATE_GRACE_MS: Long = 10L * 60 * 1000

    fun onCheckIn(visitId: String, userId: String?, customerId: String?, outletName: String?, nowMs: Long): ReminderState =
        ReminderState(
            visitId = visitId, userId = userId, customerId = customerId, outletName = outletName,
            checkedInAtMs = nowMs, nextDueAtMs = nowMs + INTERVAL_MS, createdAtMs = nowMs
        )

    /** Is the YES/NO popup due when the app is opened? */
    fun isPromptDue(s: ReminderState, nowMs: Long): Boolean =
        !s.checkoutPending && (s.notifiedAtMs != null || nowMs >= s.nextDueAtMs)

    /** The background reminder fired. Returns null when nothing must be shown (too early or checked out). */
    fun onReminderFired(s: ReminderState, nowMs: Long): ReminderState? {
        if (s.checkoutPending) return null
        if (nowMs < s.nextDueAtMs - EARLY_TOLERANCE_MS) return null
        return s.copy(seq = s.seq + 1, notifiedAtMs = s.notifiedAtMs ?: nowMs, nextDueAtMs = nowMs + INTERVAL_MS)
    }

    fun onYes(s: ReminderState, nowMs: Long): ReminderState =
        s.copy(notifiedAtMs = null, lastAnswer = "YES", lastAnswerAtMs = nowMs, nextDueAtMs = nowMs + INTERVAL_MS)

    /** NO: the check-out flow starts now; if it is not completed the visit is reminded again in one interval. */
    fun onNo(s: ReminderState, nowMs: Long): ReminderState =
        s.copy(notifiedAtMs = null, lastAnswer = "NO", lastAnswerAtMs = nowMs, nextDueAtMs = nowMs + INTERVAL_MS)

    /** Popup closed without an answer: hide it until the next reminder fires (which is already scheduled). */
    fun onDismissed(s: ReminderState, nowMs: Long): ReminderState =
        s.copy(notifiedAtMs = null, nextDueAtMs = maxOf(s.nextDueAtMs, nowMs + EARLY_TOLERANCE_MS))

    /** The device clock was moved back: never wait more than one interval for the next reminder. */
    fun normalize(s: ReminderState, nowMs: Long): ReminderState =
        if (s.nextDueAtMs - nowMs > INTERVAL_MS + EARLY_TOLERANCE_MS) s.copy(nextDueAtMs = nowMs + INTERVAL_MS) else s

    /** The visit's server-side check-in time (ISO), or now. */
    fun firstDueFor(checkedInAtMs: Long?, nowMs: Long): Long =
        maxOf((checkedInAtMs ?: nowMs) + INTERVAL_MS, nowMs)

    /**
     * Brings the local reminders in line with the server's open visits for [userId]:
     * - adds a reminder for every open visit that has none (old check-ins are due at once),
     * - drops reminders for visits the server no longer lists as open, unless a check-in for it is still waiting in
     *   the offline queue or the reminder was created moments ago,
     * - re-arms a visit whose local check-out never reached the server (it failed and the visit is still open),
     * - drops every reminder that belongs to another user.
     */
    fun reconcile(
        current: Map<String, ReminderState>,
        open: List<OpenVisit>,
        userId: String,
        queuedCheckInVisitIds: Set<String>,
        queuedCheckOutVisitIds: Set<String>,
        nowMs: Long
    ): Map<String, ReminderState> {
        val openById = open.associateBy { it.visitId }
        val out = LinkedHashMap<String, ReminderState>()
        for ((id, s) in current) {
            if (s.userId != userId) continue
            val serverOpen = openById[id]
            when {
                serverOpen == null && (id in queuedCheckInVisitIds || nowMs - s.createdAtMs < NEW_STATE_GRACE_MS) && !s.checkoutPending ->
                    out[id] = normalize(s, nowMs)
                serverOpen == null -> Unit // closed on the server (or elsewhere): stop reminding
                s.checkoutPending && id !in queuedCheckOutVisitIds ->
                    // Our check-out did not go through (rejected) and the visit is still open: remind again.
                    out[id] = s.copy(checkoutPending = false, nextDueAtMs = nowMs)
                else -> out[id] = normalize(s, nowMs).let {
                    if (it.outletName == null && serverOpen.outletName != null) it.copy(outletName = serverOpen.outletName) else it
                }
            }
        }
        for (v in open) {
            if (v.visitId in out || current[v.visitId]?.checkoutPending == true) continue
            val checkedIn = v.checkedInAtMs ?: nowMs
            out[v.visitId] = ReminderState(
                visitId = v.visitId, userId = userId, customerId = v.customerId, outletName = v.outletName,
                checkedInAtMs = checkedIn, nextDueAtMs = firstDueFor(v.checkedInAtMs, nowMs), createdAtMs = nowMs
            )
        }
        return out
    }

    /** The visit to prompt for now (oldest unanswered first), or null. */
    fun nextPrompt(states: Collection<ReminderState>, userId: String?, nowMs: Long): ReminderState? =
        states.filter { it.userId == userId && isPromptDue(it, nowMs) }
            .minWithOrNull(compareBy<ReminderState> { it.notifiedAtMs ?: it.nextDueAtMs }.thenBy { it.visitId })
}
