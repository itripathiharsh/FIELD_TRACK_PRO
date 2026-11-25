package com.fieldtrackpro.android.workers

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.fieldtrackpro.android.data.local.OfflineQueueManager
import com.fieldtrackpro.android.data.local.PendingAction
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.OutletProofRead
import com.fieldtrackpro.android.data.remote.ApiClient
import com.fieldtrackpro.android.data.repository.OutletProofQueueProcessor
import com.fieldtrackpro.android.data.repository.OutletProofReplayOutcome
import com.google.gson.Gson
import java.util.concurrent.TimeUnit

/**
 * Uploads ONE queued outlet photo (3.4 reliable uploads).
 *
 * - The photo is first persisted in the offline queue (it owns the file), then this unique job is enqueued; the job
 *   survives process death and reboots and only runs with network connectivity.
 * - Transient failures (no network, timeout, 5xx, 408, 429, expired token) retry with exponential backoff, forever
 *   (WorkManager caps the delay at 5 h); a captured photo is never thrown away silently.
 * - The idempotency key generated at the shutter is sent on every attempt, so the server stores ONE proof.
 * - Progress (bytes sent) is published for the UI; a definitive rejection becomes a visible sync conflict.
 */
class OutletProofUploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    companion object {
        const val KEY_ACTION_ID = "action_id"
        const val PROGRESS_SENT = "sent"
        const val PROGRESS_TOTAL = "total"
        const val OUT_PROOF_JSON = "proof_json"
        const val OUT_ERROR = "error"
        const val OUT_RETAKE = "retake_required"
        const val TAG = "outlet-proof-upload"
        private val gson = Gson()

        /** Replaceable in tests (fake backend). */
        @androidx.annotation.VisibleForTesting
        internal var apiFactory: (TokenManager) -> com.fieldtrackpro.android.data.api.OutletProofApi =
            { ApiClient.createOutletProofApi(it) }

        fun uniqueName(idempotencyKey: String) = "outlet-proof-$idempotencyKey"

        fun enqueue(context: Context, action: PendingAction) {
            val key = action.outletProofPayload?.idempotencyKey ?: action.id
            val req = OneTimeWorkRequestBuilder<OutletProofUploadWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 20, TimeUnit.SECONDS)
                .setInputData(workDataOf(KEY_ACTION_ID to action.id))
                .addTag(TAG)
                .build()
            // KEEP: a second enqueue for the same capture (sync, reopened screen) never starts a parallel upload.
            WorkManager.getInstance(context).enqueueUniqueWork(uniqueName(key), ExistingWorkPolicy.KEEP, req)
        }

        fun proofFrom(data: Data): OutletProofRead? =
            data.getString(OUT_PROOF_JSON)?.let { runCatching { gson.fromJson(it, OutletProofRead::class.java) }.getOrNull() }
    }

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val actionId = inputData.getString(KEY_ACTION_ID) ?: return Result.failure()
        val queue = OfflineQueueManager.getInstance(ctx)
        val action = queue.getQueue().firstOrNull { it.id == actionId }
            ?: return Result.success() // already uploaded by the sync job (or removed): nothing left to do
        val tm = TokenManager.getInstance(ctx)
        if (!tm.isLoggedIn() || (action.userId != null && action.userId != tm.getUserId())) return Result.retry()

        val processor = OutletProofQueueProcessor(apiFactory(tm), queue)
        val outcome = processor.replay(action) { sent, total ->
            setProgressAsync(workDataOf(PROGRESS_SENT to sent, PROGRESS_TOTAL to total))
        }
        return when (outcome) {
            is OutletProofReplayOutcome.Synced -> Result.success(workDataOf(OUT_PROOF_JSON to gson.toJson(outcome.proof)))
            is OutletProofReplayOutcome.Skipped ->
                // The sync job is uploading the same capture right now: check again shortly.
                if (queue.getQueue().any { it.id == actionId }) Result.retry() else Result.success()
            OutletProofReplayOutcome.Retry, OutletProofReplayOutcome.AuthExpired -> Result.retry()
            is OutletProofReplayOutcome.Conflict -> {
                queue.moveToConflict(outcome.conflict)
                Result.failure(
                    workDataOf(
                        OUT_ERROR to outcome.conflict.message,
                        OUT_RETAKE to com.fieldtrackpro.android.data.repository.OutletProofMessages
                            .requiresRetake(outcome.conflict.serverStatus, null)
                    )
                )
            }
        }
    }
}

/** UI view of one capture's upload job. */
sealed class ProofUploadStatus {
    object Pending : ProofUploadStatus()                                   // queued, waiting to start / for network
    data class Uploading(val percent: Int) : ProofUploadStatus()
    data class Retrying(val attempt: Int) : ProofUploadStatus()            // failed transiently, will retry
    data class Done(val proof: OutletProofRead?) : ProofUploadStatus()
    data class Failed(val message: String, val retakeRequired: Boolean) : ProofUploadStatus()

    companion object {
        /** Pure mapping, unit tested. */
        fun from(info: WorkInfo?): ProofUploadStatus? {
            info ?: return null
            return when (info.state) {
                WorkInfo.State.SUCCEEDED -> Done(OutletProofUploadWorker.proofFrom(info.outputData))
                WorkInfo.State.FAILED -> Failed(
                    info.outputData.getString(OutletProofUploadWorker.OUT_ERROR) ?: "The photo could not be uploaded.",
                    info.outputData.getBoolean(OutletProofUploadWorker.OUT_RETAKE, false)
                )
                WorkInfo.State.CANCELLED -> null
                WorkInfo.State.RUNNING -> {
                    val sent = info.progress.getLong(OutletProofUploadWorker.PROGRESS_SENT, -1L)
                    val total = info.progress.getLong(OutletProofUploadWorker.PROGRESS_TOTAL, -1L)
                    Uploading(if (sent >= 0 && total > 0) ((sent * 100) / total).toInt().coerceIn(0, 100) else 0)
                }
                WorkInfo.State.ENQUEUED, WorkInfo.State.BLOCKED ->
                    if (info.runAttemptCount > 0) Retrying(info.runAttemptCount) else Pending
            }
        }
    }
}
