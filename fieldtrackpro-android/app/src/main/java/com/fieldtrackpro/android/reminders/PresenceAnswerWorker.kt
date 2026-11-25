package com.fieldtrackpro.android.reminders

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.PresenceConfirmationRequest
import com.fieldtrackpro.android.data.remote.ApiClient
import kotlinx.coroutines.CancellationException
import java.util.concurrent.TimeUnit

/**
 * Sends one YES/NO answer to the server for the audit trail. Persisted by WorkManager, so an answer given offline or
 * just before the app is killed is delivered later; the idempotency key makes replays harmless.
 */
class PresenceAnswerWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    companion object {
        private const val K_VISIT = "visit_id"
        private const val K_RESPONSE = "response"
        private const val K_SOURCE = "source"
        private const val K_SEQ = "seq"
        private const val K_PROMPTED = "prompted_at"
        private const val K_RESPONDED = "responded_at"
        private const val K_KEY = "idempotency_key"
        private const val MAX_ATTEMPTS = 25

        fun enqueue(
            context: Context, visitId: String, response: String, source: String, seq: Int,
            promptedAtIso: String?, respondedAtIso: String, idempotencyKey: String
        ) {
            runCatching {
                val req = OneTimeWorkRequestBuilder<PresenceAnswerWorker>()
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                    .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                    .setInputData(
                        workDataOf(
                            K_VISIT to visitId, K_RESPONSE to response, K_SOURCE to source, K_SEQ to seq,
                            K_PROMPTED to promptedAtIso, K_RESPONDED to respondedAtIso, K_KEY to idempotencyKey
                        )
                    )
                    .addTag("presence-answer")
                    .build()
                WorkManager.getInstance(context).enqueueUniqueWork("presence-$idempotencyKey", ExistingWorkPolicy.KEEP, req)
            }
        }
    }

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val tm = TokenManager.getInstance(ctx)
        if (!tm.isLoggedIn()) return Result.failure()
        val visitId = inputData.getString(K_VISIT) ?: return Result.failure()
        val body = PresenceConfirmationRequest(
            response = inputData.getString(K_RESPONSE) ?: return Result.failure(),
            respondedAt = inputData.getString(K_RESPONDED) ?: return Result.failure(),
            promptedAt = inputData.getString(K_PROMPTED),
            source = inputData.getString(K_SOURCE),
            reminderSeq = inputData.getInt(K_SEQ, 0),
            idempotencyKey = inputData.getString(K_KEY) ?: return Result.failure()
        )
        return try {
            val r = ApiClient.createVisitApi(tm).answerPresence(visitId, body)
            when {
                r.isSuccessful -> {
                    if (r.body()?.remindersActive == false) CheckoutReminders.onServerClosed(ctx, visitId)
                    Result.success()
                }
                r.code() == 401 || r.code() == 408 || r.code() == 429 || r.code() >= 500 ->
                    if (runAttemptCount >= MAX_ATTEMPTS) Result.failure() else Result.retry()
                else -> Result.failure() // 403/404/422: will never succeed (visit gone / not ours)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (runAttemptCount >= MAX_ATTEMPTS) Result.failure() else Result.retry()
        }
    }
}
