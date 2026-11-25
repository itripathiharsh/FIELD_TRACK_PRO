package com.fieldtrackpro.android.reminders

import android.app.Application
import android.app.NotificationManager
import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.work.Configuration
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.testing.SynchronousExecutor
import androidx.work.testing.WorkManagerTestInitHelper
import com.fieldtrackpro.android.data.local.InMemorySharedPreferences
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.PendingAction
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.VisitDto
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.util.TimeZone

/**
 * End-to-end reminder behaviour on the JVM: real WorkManager (test driver), real worker, real notifications
 * (Robolectric shadow). The device-only parts not covered here: an actual reboot (WorkManager re-arms persisted work
 * from its own boot receiver) and a real Doze delay; see the QA instructions.
 */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [34])
class CheckoutReminderFlowTest {
    private lateinit var ctx: Context
    private lateinit var prefs: InMemorySharedPreferences
    private lateinit var tm: TokenManager
    private lateinit var queue: OfflineQueueManager
    private val probeStatus = mutableMapOf<String, String?>()

    @Before fun setUp() {
        ctx = ApplicationProvider.getApplicationContext()
        WorkManagerTestInitHelper.initializeTestWorkManager(
            ctx, Configuration.Builder().setExecutor(SynchronousExecutor()).setMinimumLoggingLevel(android.util.Log.DEBUG).build()
        )
        tm = TokenManager(null, InMemorySharedPreferences())
        tm.saveTokens("access", "refresh")
        tm.saveUserProfile(name = "QA", email = null, role = "EMPLOYEE", id = "u1")
        TokenManager.installForTests(tm)
        queue = OfflineQueueManager(InMemorySharedPreferences())
        OfflineQueueManager.installForTests(queue)
        prefs = InMemorySharedPreferences()
        CheckoutReminderStore.installForTests(CheckoutReminderStore.forTests(prefs))
        CheckoutReminderWorker.statusProbe = { _, id -> probeStatus[id] }
        CheckoutPromptCoordinator.clearAll()
        shadowOf(ctx.getSystemService(NotificationManager::class.java)).setNotificationsEnabled(true)
    }

    @After fun tearDown() {
        CheckoutReminderWorker.statusProbe = null
        TokenManager.installForTests(null)
        OfflineQueueManager.installForTests(null)
        CheckoutReminderStore.installForTests(null)
        CheckoutPromptCoordinator.clearAll()
    }

    private val wm get() = WorkManager.getInstance(ctx)
    private val driver get() = WorkManagerTestInitHelper.getTestDriver(ctx)!!
    private val store get() = CheckoutReminderStore.get(ctx)
    private fun nm() = shadowOf(ctx.getSystemService(NotificationManager::class.java))

    private fun work(visitId: String, slot: Int): WorkInfo? =
        wm.getWorkInfosForUniqueWork(CheckoutReminders.workName(visitId, slot)).get().lastOrNull()

    private fun pending(visitId: String): List<Pair<Int, WorkInfo>> =
        (0..1).mapNotNull { s -> work(visitId, s)?.takeIf { it.state == WorkInfo.State.ENQUEUED }?.let { s to it } }

    /** Makes the visit's reminder due now and runs its pending job. */
    private fun fire(visitId: String) {
        store.update { m -> m + (visitId to m[visitId]!!.copy(nextDueAtMs = System.currentTimeMillis() - 1000)) }
        val (_, info) = pending(visitId).single()
        driver.setInitialDelayMet(info.id)
    }

    private fun notificationsFor(visitId: String) =
        nm().allNotifications.size.let { _ -> nm().getNotification(CheckoutReminders.notificationId(visitId)) }

    @Test fun checkInSchedulesExactlyOneReminder20MinutesLater() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store") // duplicate event: ignored
        val p = pending("v1")
        assertEquals(1, p.size)
        val delay = p.single().second.initialDelayMillis
        assertTrue("delay=$delay", delay in (19 * 60_000L)..(20 * 60_000L))
        assertEquals(1, store.all().size)
    }

    @Test fun dueReminderPostsOneNotificationShowsPromptAndSchedulesNext() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        fire("v1")
        val n = notificationsFor("v1")
        assertNotNull(n)
        assertEquals("Are you still at Sharma Store?", shadowOf(n).contentTitle)
        val s = store.get("v1")!!
        assertEquals(1, s.seq)
        assertNotNull(s.notifiedAtMs)
        assertEquals("v1", CheckoutPromptCoordinator.prompt.value?.visitId)
        // next reminder queued in the other slot, ~20 min away
        val next = pending("v1").single()
        assertEquals(1, next.first)
        assertTrue(next.second.initialDelayMillis in (19 * 60_000L)..(20 * 60_000L))
    }

    @Test fun noResponseRemindsAgain_sameNotificationIdNeverDuplicates() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        fire("v1"); fire("v1"); fire("v1")
        assertEquals(3, store.get("v1")!!.seq)
        assertEquals(1, nm().allNotifications.size)
        assertEquals(1, pending("v1").size)
    }

    @Test fun yesClearsPromptAuditsAnswerAndSchedulesNextIn20Minutes() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        fire("v1")
        val prompt = CheckoutPromptCoordinator.prompt.value!!
        CheckoutReminders.answer(ctx, "v1", "YES", prompt.source, prompt.promptedAtMs)
        CheckoutPromptCoordinator.resolved("v1")
        val s = store.get("v1")!!
        assertEquals("YES", s.lastAnswer)
        assertNull(s.notifiedAtMs)
        assertNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
        assertNull(CheckoutPromptCoordinator.prompt.value)
        val p = pending("v1").single()
        assertTrue(p.second.initialDelayMillis in (19 * 60_000L)..(20 * 60_000L))
        val answers = wm.getWorkInfosByTag("presence-answer").get()
        assertEquals(1, answers.size) // audit queued (waits for network)
        CheckoutPromptCoordinator.evaluate(ctx)
        assertNull(CheckoutPromptCoordinator.prompt.value) // not due again yet
    }

    @Test fun noRecordsAnswerAndCheckoutStopsEverything() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        fire("v1")
        CheckoutReminders.answer(ctx, "v1", "NO", "APP_OPEN", System.currentTimeMillis())
        assertEquals("NO", store.get("v1")!!.lastAnswer)
        // the check-out screen completes (or queues) the check-out
        CheckoutReminders.onCheckedOut(ctx, "v1")
        assertTrue(pending("v1").isEmpty())
        assertNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
        assertTrue(store.get("v1")!!.checkoutPending)
        CheckoutPromptCoordinator.evaluate(ctx)
        assertNull(CheckoutPromptCoordinator.prompt.value)
    }

    @Test fun alreadyCheckedOutOnServerNeverReminds() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        probeStatus["v1"] = "COMPLETED"
        fire("v1")
        assertNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
        assertNull(store.get("v1"))
        assertTrue(pending("v1").isEmpty())
        assertNull(CheckoutPromptCoordinator.prompt.value)
    }

    @Test fun offlineServerUnknownStillReminds() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        probeStatus["v1"] = null // offline
        fire("v1")
        assertNotNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
    }

    @Test fun notificationPermissionDenied_popupStillShownWhenAppOpens() {
        nm().setNotificationsEnabled(false)
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        fire("v1")
        assertTrue(nm().allNotifications.isEmpty())
        CheckoutPromptCoordinator.clearAll()      // e.g. the app process was not running
        CheckoutPromptCoordinator.evaluate(ctx)    // app opened
        assertEquals("v1", CheckoutPromptCoordinator.prompt.value?.visitId)
        assertEquals("APP_OPEN", CheckoutPromptCoordinator.prompt.value?.source)
        assertEquals(1, pending("v1").size)        // and it keeps reminding
    }

    @Test fun notificationTapOpensThatVisitsPrompt() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "One")
        CheckoutReminders.onCheckedIn(ctx, "v2", "c2", "Two")
        fire("v1"); fire("v2")
        CheckoutPromptCoordinator.clearAll()
        CheckoutPromptCoordinator.onNotificationTapped(ctx, "v2")
        assertEquals("v2", CheckoutPromptCoordinator.prompt.value?.visitId)
        assertEquals("NOTIFICATION", CheckoutPromptCoordinator.prompt.value?.source)
        assertEquals("v2", CheckoutPromptCoordinator.openVisit.value)
        // tapping a checked-out visit's stale notification shows nothing
        CheckoutReminders.onCheckedOut(ctx, "v1")
        CheckoutPromptCoordinator.clearAll()
        CheckoutPromptCoordinator.onNotificationTapped(ctx, "v1")
        assertNull(CheckoutPromptCoordinator.prompt.value)
    }

    @Test fun multipleVisitsAreIndependent_onePromptAtATime() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "One")
        CheckoutReminders.onCheckedIn(ctx, "v2", "c2", "Two")
        assertEquals(1, pending("v1").size)
        assertEquals(1, pending("v2").size)
        fire("v1"); fire("v2")
        assertEquals(2, nm().allNotifications.size)
        assertEquals("v1", CheckoutPromptCoordinator.prompt.value?.visitId) // the first raised stays; no second popup
        CheckoutReminders.onCheckedOut(ctx, "v1")
        CheckoutPromptCoordinator.evaluate(ctx)
        assertEquals("v2", CheckoutPromptCoordinator.prompt.value?.visitId)
        assertEquals(1, pending("v2").size)
    }

    @Test fun processDeath_stateSurvivesAndWorkerContinues() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "Sharma Store")
        // "process death": a fresh store instance over the same persisted prefs, fresh coordinator
        CheckoutReminderStore.installForTests(CheckoutReminderStore.forTests(prefs))
        CheckoutPromptCoordinator.clearAll()
        assertNotNull(store.get("v1"))
        fire("v1")
        assertNotNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
    }

    @Test fun timezoneChangeDoesNotMoveReminder() {
        val original = TimeZone.getDefault()
        try {
            CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "X")
            val due = store.get("v1")!!.nextDueAtMs
            TimeZone.setDefault(TimeZone.getTimeZone("America/New_York"))
            CheckoutPromptCoordinator.evaluate(ctx)
            assertNull(CheckoutPromptCoordinator.prompt.value)
            assertEquals(due, store.get("v1")!!.nextDueAtMs)
        } finally {
            TimeZone.setDefault(original)
        }
    }

    @Test fun reconcileAddsOpenServerVisitsAndDropsClosedOnes() {
        CheckoutReminders.onCheckedIn(ctx, "closed", "c", "Closed")
        store.update { m -> m + ("closed" to m["closed"]!!.copy(createdAtMs = System.currentTimeMillis() - 3_600_000)) }
        val old = VisitDto(id = "stale", customerId = "c9", employeeId = "e", scheduledAt = "2026-11-22T05:00:00Z",
            status = "IN_PROGRESS", checkInAt = "2026-11-22T05:30:00Z", customerName = "Stale Shop")
        CheckoutReminders.reconcile(ctx, listOf(old))
        assertNull(store.get("closed"))
        assertTrue(pending("closed").isEmpty())
        assertEquals("Stale Shop", store.get("stale")!!.outletName)
        CheckoutPromptCoordinator.evaluate(ctx)
        assertEquals("stale", CheckoutPromptCoordinator.prompt.value?.visitId) // 3 days old: asked at once
    }

    @Test fun queuedOfflineCheckInKeepsItsReminderUntilSynced() {
        CheckoutReminders.onCheckedIn(ctx, "q1", null, null)
        store.update { m -> m + ("q1" to m["q1"]!!.copy(createdAtMs = System.currentTimeMillis() - 3_600_000)) }
        queue.enqueueAction(PendingAction(userId = "u1", visitId = "q1", actionType = "CHECK_IN", latitude = 1.0, longitude = 1.0))
        CheckoutReminders.reconcile(ctx, emptyList())
        assertNotNull(store.get("q1"))
    }

    @Test fun logoutClearsEverything() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "One")
        fire("v1")
        CheckoutReminders.clearAll(ctx)
        assertTrue(store.all().isEmpty())
        assertTrue(pending("v1").isEmpty())
        assertNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
        assertNull(CheckoutPromptCoordinator.prompt.value)
    }

    @Test fun anotherUsersReminderNeverFires() {
        CheckoutReminders.onCheckedIn(ctx, "v1", "c1", "One")
        tm.saveUserProfile(name = "B", email = null, role = "EMPLOYEE", id = "u2")
        fire("v1")
        assertNull(nm().getNotification(CheckoutReminders.notificationId("v1")))
    }
}
