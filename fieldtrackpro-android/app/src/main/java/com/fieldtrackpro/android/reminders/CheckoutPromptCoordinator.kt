package com.fieldtrackpro.android.reminders

import android.content.Context
import com.fieldtrackpro.android.data.local.TokenManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * The single YES/NO popup. At most ONE prompt exists at a time (one StateFlow value), and a visit is prompted only
 * while its persisted reminder is due, so the same visit can never have two prompts.
 */
object CheckoutPromptCoordinator {

    data class Prompt(
        val visitId: String,
        val customerId: String?,
        val outletName: String?,
        val checkedInAtMs: Long,
        val promptedAtMs: Long,
        /** NOTIFICATION (tapped) | APP_OPEN (shown on open/resume) */
        val source: String
    )

    private val _prompt = MutableStateFlow<Prompt?>(null)
    val prompt: StateFlow<Prompt?> = _prompt.asStateFlow()

    /** Visit to open after a notification tap on a running app (consumed by MainActivity's UI). */
    private val _openVisit = MutableStateFlow<String?>(null)
    val openVisit: StateFlow<String?> = _openVisit.asStateFlow()

    fun consumeOpenVisit() { _openVisit.value = null }

    private fun toPrompt(s: ReminderState, source: String, now: Long) =
        Prompt(s.visitId, s.customerId, s.outletName, s.checkedInAtMs, now, source)

    /** Notification tapped: show the prompt for exactly that visit (if it is still checked in on this phone). */
    fun onNotificationTapped(context: Context, visitId: String, now: Long = System.currentTimeMillis()) {
        val s = CheckoutReminderStore.get(context).get(visitId) ?: return
        if (s.checkoutPending || s.userId != TokenManager.getInstance(context).getUserId()) return
        _openVisit.value = visitId
        _prompt.value = toPrompt(s, "NOTIFICATION", now)
    }

    /** App opened / resumed: show the popup for the oldest due reminder, unless one is already showing. */
    fun evaluate(context: Context, now: Long = System.currentTimeMillis()) {
        val tm = TokenManager.getInstance(context)
        if (!tm.isLoggedIn()) { _prompt.value = null; return }
        val store = CheckoutReminderStore.get(context)
        val current = _prompt.value
        if (current != null) {
            val s = store.get(current.visitId)
            if (s != null && !s.checkoutPending) return
            _prompt.value = null
        }
        val next = CheckoutReminderPolicy.nextPrompt(store.all().values, tm.getUserId(), now) ?: return
        _prompt.value = toPrompt(next, "APP_OPEN", now)
    }

    /** A reminder was raised while the app may be in the foreground: show it now if nothing else is showing. */
    fun onReminderRaised(s: ReminderState) {
        if (_prompt.value == null) _prompt.value = toPrompt(s, "APP_OPEN", System.currentTimeMillis())
    }

    fun clearIf(visitId: String) {
        if (_prompt.value?.visitId == visitId) _prompt.value = null
    }

    fun clearAll() {
        _prompt.value = null
        _openVisit.value = null
    }

    /** The popup was answered or closed. */
    fun resolved(visitId: String) = clearIf(visitId)
}
