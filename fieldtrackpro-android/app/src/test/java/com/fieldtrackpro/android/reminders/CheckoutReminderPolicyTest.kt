package com.fieldtrackpro.android.reminders

import com.fieldtrackpro.android.reminders.CheckoutReminderPolicy.INTERVAL_MS
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CheckoutReminderPolicyTest {
    private val t0 = 1_764_000_000_000L
    private val min = 60_000L

    private fun checkIn(id: String = "v1", at: Long = t0, user: String = "u1") =
        CheckoutReminderPolicy.onCheckIn(id, user, "c1", "Sharma Store", at)

    @Test fun firstReminderIs20MinutesAfterCheckIn() {
        val s = checkIn()
        assertEquals(t0 + 20 * min, s.nextDueAtMs)
        assertFalse(CheckoutReminderPolicy.isPromptDue(s, t0 + 19 * min))
        assertTrue(CheckoutReminderPolicy.isPromptDue(s, t0 + 20 * min))
    }

    @Test fun firingRaisesReminderAndSchedulesNextIn20Minutes() {
        val fired = CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min)!!
        assertEquals(1, fired.seq)
        assertEquals(t0 + 20 * min, fired.notifiedAtMs)
        assertEquals(t0 + 40 * min, fired.nextDueAtMs)
        assertTrue(CheckoutReminderPolicy.isPromptDue(fired, t0 + 21 * min)) // unanswered -> popup on open
    }

    @Test fun noResponseRemindsAgainEvery20Minutes_keepsFirstUnansweredTime() {
        var s = CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min)!!
        s = CheckoutReminderPolicy.onReminderFired(s, t0 + 40 * min)!!
        s = CheckoutReminderPolicy.onReminderFired(s, t0 + 60 * min)!!
        assertEquals(3, s.seq)
        assertEquals(t0 + 20 * min, s.notifiedAtMs)
        assertEquals(t0 + 80 * min, s.nextDueAtMs)
    }

    @Test fun earlyWakeUpDoesNotFire() {
        assertNull(CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 10 * min))
        // within the tolerance it counts as on time
        assertNotNull(CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min - 30_000))
    }

    @Test fun yesKeepsVisitOpenAndRemindsIn20Minutes() {
        val fired = CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min)!!
        val yes = CheckoutReminderPolicy.onYes(fired, t0 + 25 * min)
        assertNull(yes.notifiedAtMs)
        assertEquals("YES", yes.lastAnswer)
        assertEquals(t0 + 45 * min, yes.nextDueAtMs)
        assertFalse(CheckoutReminderPolicy.isPromptDue(yes, t0 + 30 * min))
    }

    @Test fun noRecordsAnswer_andIfCheckoutIsAbandonedRemindsLater() {
        val fired = CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min)!!
        val no = CheckoutReminderPolicy.onNo(fired, t0 + 22 * min)
        assertEquals("NO", no.lastAnswer)
        assertNull(no.notifiedAtMs)
        assertEquals(t0 + 42 * min, no.nextDueAtMs)
    }

    @Test fun checkedOutVisitNeverPromptsOrFires() {
        val s = checkIn().copy(checkoutPending = true)
        assertFalse(CheckoutReminderPolicy.isPromptDue(s, t0 + 999 * min))
        assertNull(CheckoutReminderPolicy.onReminderFired(s, t0 + 999 * min))
        assertNull(CheckoutReminderPolicy.nextPrompt(listOf(s), "u1", t0 + 999 * min))
    }

    @Test fun dismissHidesPopupUntilNextReminder() {
        val fired = CheckoutReminderPolicy.onReminderFired(checkIn(), t0 + 20 * min)!!
        val d = CheckoutReminderPolicy.onDismissed(fired, t0 + 21 * min)
        assertFalse(CheckoutReminderPolicy.isPromptDue(d, t0 + 21 * min))
        assertTrue(CheckoutReminderPolicy.isPromptDue(d, t0 + 40 * min))
    }

    @Test fun clockMovedBackNeverDelaysMoreThanOneInterval() {
        val s = checkIn().copy(nextDueAtMs = t0 + 10 * 60 * min)
        assertEquals(t0 + INTERVAL_MS, CheckoutReminderPolicy.normalize(s, t0).nextDueAtMs)
        val ok = checkIn()
        assertEquals(ok, CheckoutReminderPolicy.normalize(ok, t0))
    }

    @Test fun multipleVisits_onePromptAtATime_oldestFirst_onlyCurrentUser() {
        val a = CheckoutReminderPolicy.onReminderFired(checkIn("a", t0), t0 + 20 * min)!!
        val b = CheckoutReminderPolicy.onReminderFired(checkIn("b", t0 + 5 * min), t0 + 25 * min)!!
        val other = CheckoutReminderPolicy.onReminderFired(checkIn("z", t0 - 60 * min, user = "u2"), t0)!!
        assertEquals("a", CheckoutReminderPolicy.nextPrompt(listOf(b, a, other), "u1", t0 + 30 * min)!!.visitId)
        assertEquals("z", CheckoutReminderPolicy.nextPrompt(listOf(b, a, other), "u2", t0 + 30 * min)!!.visitId)
        val aYes = CheckoutReminderPolicy.onYes(a, t0 + 30 * min)
        assertEquals("b", CheckoutReminderPolicy.nextPrompt(listOf(b, aYes), "u1", t0 + 31 * min)!!.visitId)
    }

    @Test fun reconcile_addsServerOpenVisits_dueImmediatelyForOldCheckIns() {
        val out = CheckoutReminderPolicy.reconcile(
            emptyMap(),
            listOf(OpenVisit("old", "c", "Old Shop", t0 - 3 * 24 * 60 * min), OpenVisit("new", "c", null, t0 - 5 * min)),
            "u1", emptySet(), emptySet(), t0
        )
        assertEquals(t0, out["old"]!!.nextDueAtMs)                 // stale visit: ask right away
        assertEquals(t0 + 15 * min, out["new"]!!.nextDueAtMs)      // 20 min after its check-in
        assertEquals("Old Shop", out["old"]!!.outletName)
    }

    @Test fun reconcile_dropsVisitsClosedElsewhere_keepsQueuedOrFreshCheckIns_dropsOtherUsers() {
        val closed = checkIn("closed", t0 - 60 * min).copy(createdAtMs = t0 - 60 * min)
        val queuedIn = checkIn("queued", t0 - 60 * min).copy(createdAtMs = t0 - 60 * min)
        val fresh = checkIn("fresh", t0 - min)
        val foreign = checkIn("foreign", t0 - min, user = "u2")
        val out = CheckoutReminderPolicy.reconcile(
            mapOf("closed" to closed, "queued" to queuedIn, "fresh" to fresh, "foreign" to foreign),
            emptyList(), "u1", setOf("queued"), emptySet(), t0
        )
        assertEquals(setOf("queued", "fresh"), out.keys)
    }

    @Test fun reconcile_rearmsVisitWhoseLocalCheckoutFailed_keepsPendingWhileQueued() {
        val pending = checkIn("v").copy(checkoutPending = true)
        val stillQueued = CheckoutReminderPolicy.reconcile(mapOf("v" to pending), listOf(OpenVisit("v", "c", null, t0)), "u1", emptySet(), setOf("v"), t0 + min)
        assertTrue(stillQueued["v"]!!.checkoutPending)
        val failed = CheckoutReminderPolicy.reconcile(mapOf("v" to pending), listOf(OpenVisit("v", "c", null, t0)), "u1", emptySet(), emptySet(), t0 + min)
        assertFalse(failed["v"]!!.checkoutPending)
        assertTrue(CheckoutReminderPolicy.isPromptDue(failed["v"]!!, t0 + min))
        // a checked-out visit that the server no longer lists disappears
        assertTrue(CheckoutReminderPolicy.reconcile(mapOf("v" to pending), emptyList(), "u1", emptySet(), emptySet(), t0).isEmpty())
    }

    @Test fun reconcile_neverDuplicatesAnExistingReminder() {
        val s = CheckoutReminderPolicy.onReminderFired(checkIn("v"), t0 + 20 * min)!!
        val out = CheckoutReminderPolicy.reconcile(mapOf("v" to s), listOf(OpenVisit("v", "c", "X", t0)), "u1", emptySet(), emptySet(), t0 + 21 * min)
        assertEquals(1, out.size)
        assertEquals(s.seq, out["v"]!!.seq)
        assertEquals(s.notifiedAtMs, out["v"]!!.notifiedAtMs)
    }
}
