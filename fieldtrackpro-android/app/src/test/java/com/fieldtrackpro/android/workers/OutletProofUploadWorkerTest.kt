package com.fieldtrackpro.android.workers

import android.app.Application
import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.work.ListenableWorker
import androidx.work.WorkInfo
import androidx.work.testing.TestListenableWorkerBuilder
import androidx.work.workDataOf
import com.fieldtrackpro.android.data.local.InMemorySharedPreferences
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.OutletProofPayload
import com.fieldtrackpro.android.data.local.PendingAction
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.outletproof.FakeOutletProofApi
import com.fieldtrackpro.android.data.repository.OutletProofOutcome
import com.fieldtrackpro.android.data.repository.OutletProofQueueProcessor
import com.fieldtrackpro.android.data.repository.OutletProofReplayOutcome
import com.fieldtrackpro.android.data.repository.OutletProofSubmitter
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.net.SocketTimeoutException
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [34])
class OutletProofUploadWorkerTest {
    private lateinit var ctx: Context
    private lateinit var queue: OfflineQueueManager
    private lateinit var api: FakeOutletProofApi
    private lateinit var photo: File
    private lateinit var original: File

    @Before fun setUp() {
        ctx = ApplicationProvider.getApplicationContext()
        val tm = TokenManager(null, InMemorySharedPreferences())
        tm.saveTokens("a", "r")
        tm.saveUserProfile(name = "QA", email = null, role = "EMPLOYEE", id = "u1")
        TokenManager.installForTests(tm)
        queue = OfflineQueueManager(InMemorySharedPreferences())
        OfflineQueueManager.installForTests(queue)
        api = FakeOutletProofApi()
        OutletProofUploadWorker.apiFactory = { api }
        photo = File(ctx.filesDir, "proof_${UUID.randomUUID()}.jpg").apply { writeBytes(ByteArray(200_000) { (it % 251).toByte() }) }
        original = File(ctx.filesDir, "orig_${UUID.randomUUID()}.jpg").apply { writeBytes(ByteArray(3_000_000) { 7 }) }
    }

    @After fun tearDown() {
        OutletProofUploadWorker.apiFactory = { com.fieldtrackpro.android.data.remote.ApiClient.createOutletProofApi(it) }
        TokenManager.installForTests(null)
        OfflineQueueManager.installForTests(null)
    }

    private fun action(key: String = "key-${UUID.randomUUID()}") = PendingAction(
        userId = "u1", visitId = "c1", actionType = PendingAction.TYPE_OUTLET_PROOF, latitude = 28.0, longitude = 77.0,
        outletProofPayload = OutletProofPayload(
            idempotencyKey = key, customerId = "c1", outletName = "Sharma Store",
            photoPath = photo.absolutePath, originalPath = original.absolutePath,
            latitude = 28.0, longitude = 77.0, accuracyM = 9.0,
            capturedAt = "2026-11-25T10:00:00.000+05:30", capturedAtEpochMs = System.currentTimeMillis()
        )
    )

    private fun worker(a: PendingAction, attempt: Int = 0) =
        TestListenableWorkerBuilder<OutletProofUploadWorker>(ctx)
            .setInputData(workDataOf(OutletProofUploadWorker.KEY_ACTION_ID to a.id))
            .setRunAttemptCount(attempt)
            .build()

    @Test fun timeoutRetries_thenSucceeds_oneProof_filesFreedOnlyAfterSuccess() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        api.throwsOnUpload = SocketTimeoutException("timeout")
        assertTrue(worker(a).doWork() is ListenableWorker.Result.Retry)
        assertTrue(photo.exists() && original.exists())       // nothing discarded on failure
        assertEquals(1, queue.getQueue().size)

        api.throwsOnUpload = null
        api.behavior = { api.err(503) }
        assertTrue(worker(a, 1).doWork() is ListenableWorker.Result.Retry)
        api.behavior = { null }

        val ok = worker(a, 2).doWork()
        assertTrue(ok is ListenableWorker.Result.Success)
        assertNotNull(OutletProofUploadWorker.proofFrom((ok as ListenableWorker.Result.Success).outputData))
        assertTrue(queue.getQueue().isEmpty())
        assertFalse(photo.exists())
        assertFalse(original.exists())
        // every attempt carried the same idempotency key -> the backend stored one proof
        assertEquals(1, api.uploads.map { it.fields["idempotency_key"] }.toSet().size)
        assertEquals(1, api.stored.size)
    }

    @Test fun lostResponseReplayDoesNotDuplicate() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        // 1st attempt: the server STORES the proof but the response never arrives (connection cut)
        var calls = 0
        val flaky = object : com.fieldtrackpro.android.data.api.OutletProofApi by api {
            override suspend fun uploadOutletProof(parts: List<okhttp3.MultipartBody.Part>): retrofit2.Response<com.fieldtrackpro.android.data.model.OutletProofRead> {
                val r = api.uploadOutletProof(parts)
                if (++calls == 1) throw java.io.IOException("connection reset after upload")
                return r
            }
        }
        OutletProofUploadWorker.apiFactory = { flaky }
        assertTrue(worker(a).doWork() is ListenableWorker.Result.Retry)
        assertTrue(photo.exists())                       // kept: the phone does not know it was stored
        val again = worker(a, 1).doWork()                // retry with the same key -> the stored proof comes back
        assertTrue(again is ListenableWorker.Result.Success)
        assertEquals(2, api.uploads.size)
        assertEquals(1, api.stored.size)                 // ONE proof on the server
        assertTrue(queue.getQueue().isEmpty())
    }

    @Test fun definitiveRejectionFailsVisiblyAsConflict() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        api.behavior = { api.errCode(422, "OUTLET_PROOF_DUPLICATE_IMAGE", "dup") }
        val r = worker(a).doWork()
        assertTrue(r is ListenableWorker.Result.Failure)
        val out = (r as ListenableWorker.Result.Failure).outputData
        assertTrue(out.getString(OutletProofUploadWorker.OUT_ERROR)!!.contains("already used"))
        assertTrue(out.getBoolean(OutletProofUploadWorker.OUT_RETAKE, false))
        assertEquals(1, queue.getConflicts().size) // the employee sees it in Sync
        assertTrue(queue.getQueue().isEmpty())
    }

    @Test fun processDeath_queuedActionIsPickedUpByANewWorker() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        // new process: a new queue manager over the same persisted data is what getInstance returns; here the same
        val r = worker(a).doWork()
        assertTrue(r is ListenableWorker.Result.Success)
    }

    @Test fun alreadyUploadedActionIsANoOp() = runBlocking {
        val a = action()
        val r = worker(a).doWork() // not in the queue any more
        assertTrue(r is ListenableWorker.Result.Success)
        assertTrue(api.uploads.isEmpty())
    }

    @Test fun parallelUploadsOfTheSameCaptureSendOnce() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        val gate = CompletableDeferred<Unit>()
        api.behavior = { null }
        val slowApi = object : com.fieldtrackpro.android.data.api.OutletProofApi by api {
            override suspend fun uploadOutletProof(parts: List<okhttp3.MultipartBody.Part>) = run {
                gate.await(); api.uploadOutletProof(parts)
            }
        }
        val p1 = async { OutletProofQueueProcessor(slowApi, queue).replay(a) }
        kotlinx.coroutines.yield()
        val p2 = OutletProofQueueProcessor(slowApi, queue).replay(a)
        gate.complete(Unit)
        val r1 = p1.await()
        assertTrue(p2 is OutletProofReplayOutcome.Skipped)
        assertTrue(r1 is OutletProofReplayOutcome.Synced)
        assertEquals(1, api.uploads.size)
    }

    @Test fun progressIsReportedWhileBytesAreWritten() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        val events = mutableListOf<Pair<Long, Long>>()
        OutletProofQueueProcessor(api, queue).replay(a) { s, t -> events += s to t }
        assertTrue(events.size >= 10)
        assertEquals(events.last().first, events.last().second)
        assertEquals(200_000L, events.last().second)
    }

    @Test fun missingCompressedFileFallsBackToPreservedOriginal() = runBlocking {
        val a = action()
        queue.enqueueAction(a)
        photo.delete()
        val r = worker(a).doWork()
        assertTrue(r is ListenableWorker.Result.Success)
        assertEquals(3_000_000, api.uploads.single().photoBytes!!.size)
    }

    @Test fun submitterWithWorkManager_persistsFirstThenSchedules() = runBlocking {
        val scheduled = mutableListOf<PendingAction>()
        val sub = OutletProofSubmitter(api, queue, scheduleUpload = { scheduled += it })
        val payload = action().outletProofPayload!!
        val out = sub.submit("u1", payload)
        assertTrue(out is OutletProofOutcome.Enqueued)
        assertEquals(1, queue.getQueue().size)                // persisted before any network call
        assertEquals(queue.getQueue().single().id, scheduled.single().id)
        assertTrue(api.uploads.isEmpty())
        // a missing photo is never queued
        val gone = sub.submit("u1", payload.copy(idempotencyKey = "k2", photoPath = "/nope.jpg"))
        assertTrue(gone is OutletProofOutcome.Rejected)
    }

    @Test fun workInfoMapsToClearStatuses() {
        val id = UUID.randomUUID()
        fun info(state: WorkInfo.State, attempts: Int = 0, out: androidx.work.Data = androidx.work.Data.EMPTY,
                 progress: androidx.work.Data = androidx.work.Data.EMPTY) =
            WorkInfo(id, state, setOf(OutletProofUploadWorker.TAG), out, progress, attempts, 0)
        assertEquals(ProofUploadStatus.Pending, ProofUploadStatus.from(info(WorkInfo.State.ENQUEUED)))
        assertEquals(ProofUploadStatus.Retrying(2), ProofUploadStatus.from(info(WorkInfo.State.ENQUEUED, 2)))
        assertEquals(ProofUploadStatus.Uploading(50), ProofUploadStatus.from(info(WorkInfo.State.RUNNING,
            progress = workDataOf(OutletProofUploadWorker.PROGRESS_SENT to 50L, OutletProofUploadWorker.PROGRESS_TOTAL to 100L))))
        val failed = ProofUploadStatus.from(info(WorkInfo.State.FAILED, out = workDataOf(OutletProofUploadWorker.OUT_ERROR to "no")))
        assertEquals(ProofUploadStatus.Failed("no", false), failed)
        assertTrue(ProofUploadStatus.from(info(WorkInfo.State.SUCCEEDED)) is ProofUploadStatus.Done)
    }
}
