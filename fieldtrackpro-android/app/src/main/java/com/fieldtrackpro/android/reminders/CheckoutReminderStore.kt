package com.fieldtrackpro.android.reminders

import android.content.Context
import android.content.SharedPreferences
import com.fieldtrackpro.android.data.local.InMemorySharedPreferences
import com.fieldtrackpro.android.data.local.SecurePrefs
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

/**
 * Reminder state per visit id, persisted in encrypted prefs (holds outlet names). Every read-modify-write goes
 * through [update] under one process-wide lock, so the background worker and the UI never lose each other's change.
 */
class CheckoutReminderStore internal constructor(private val prefs: SharedPreferences) {
    private val gson = Gson()
    private val type = object : TypeToken<Map<String, ReminderState>>() {}.type

    fun all(): Map<String, ReminderState> = synchronized(LOCK) { read() }

    fun get(visitId: String): ReminderState? = synchronized(LOCK) { read()[visitId] }

    /** Atomically replaces the whole map with [block]'s result and returns it. */
    fun update(block: (Map<String, ReminderState>) -> Map<String, ReminderState>): Map<String, ReminderState> =
        synchronized(LOCK) {
            val next = block(read())
            prefs.edit().putString(KEY, gson.toJson(next)).commit()
            next
        }

    fun put(state: ReminderState) {
        update { it + (state.visitId to state) }
    }

    fun remove(visitId: String): ReminderState? {
        var removed: ReminderState? = null
        update { m -> removed = m[visitId]; m - visitId }
        return removed
    }

    fun clear() {
        synchronized(LOCK) { prefs.edit().remove(KEY).commit() }
    }

    private fun read(): Map<String, ReminderState> {
        val json = prefs.getString(KEY, null) ?: return emptyMap()
        return try {
            gson.fromJson<Map<String, ReminderState>>(json, type) ?: emptyMap()
        } catch (e: Exception) {
            emptyMap()
        }
    }

    companion object {
        private const val PREFS_NAME = "fieldtrackpro_checkout_reminders"
        private const val KEY = "reminders"
        private val LOCK = Any()

        @Volatile private var instance: CheckoutReminderStore? = null

        fun get(context: Context): CheckoutReminderStore = instance ?: synchronized(LOCK) {
            instance ?: CheckoutReminderStore(
                SecurePrefs.create(context.applicationContext, PREFS_NAME) ?: InMemorySharedPreferences()
            ).also { instance = it }
        }

        /** Tests only: a store over [prefs]; re-creating it over the same prefs simulates a process restart. */
        internal fun forTests(prefs: SharedPreferences): CheckoutReminderStore = CheckoutReminderStore(prefs)

        internal fun installForTests(store: CheckoutReminderStore?) {
            instance = store
        }
    }
}
