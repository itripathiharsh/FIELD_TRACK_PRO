package com.fieldtrackpro.android.data.remote

import com.fieldtrackpro.android.data.local.OutletProofPayload
import com.fieldtrackpro.android.data.model.OutletProofFields
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.Locale

/** Builds the multipart body of POST /customers/outlet-proofs (photo + GPS fix are ONE bundle). */
object OutletProofMultipart {
    private const val FILE_NAME = "outlet_proof.jpg"

    fun build(
        payload: OutletProofPayload,
        jpegBytes: ByteArray,
        onProgress: ((sent: Long, total: Long) -> Unit)? = null
    ): List<MultipartBody.Part> {
        val parts = mutableListOf<MultipartBody.Part>()
        val photo = jpegBytes.toRequestBody("image/jpeg".toMediaType())
        parts += MultipartBody.Part.createFormData(
            OutletProofFields.PHOTO, FILE_NAME, if (onProgress != null) ProgressRequestBody(photo, onProgress) else photo
        )
        payload.latitude?.let { parts += text(OutletProofFields.LATITUDE, fmt(it, 7)) }
        payload.longitude?.let { parts += text(OutletProofFields.LONGITUDE, fmt(it, 7)) }
        payload.accuracyM?.let { parts += text(OutletProofFields.ACCURACY_M, fmt(it, 2)) }
        payload.capturedAt?.let { parts += text(OutletProofFields.CAPTURED_AT, it) }
        parts += text(OutletProofFields.IS_MOCK_LOCATION, if (payload.isMock) "true" else "false")
        payload.idempotencyKey?.let { parts += text(OutletProofFields.IDEMPOTENCY_KEY, it) }
        payload.deviceInfo?.takeIf { it.isNotBlank() }?.let { parts += text(OutletProofFields.DEVICE_INFO, it.take(200)) }
        // OMITTED for a new outlet: the proof is then stored UNATTACHED for 48 h.
        payload.customerId?.takeIf { it.isNotBlank() }?.let { parts += text(OutletProofFields.CUSTOMER_ID, it) }
        return parts
    }

    /** Reports bytes written to the network (the photo part dominates the request size). */
    class ProgressRequestBody(
        private val delegate: okhttp3.RequestBody,
        private val onProgress: (sent: Long, total: Long) -> Unit
    ) : okhttp3.RequestBody() {
        override fun contentType() = delegate.contentType()
        override fun contentLength() = delegate.contentLength()
        override fun writeTo(sink: okio.BufferedSink) {
            // Copy the (small, already compressed) body once, then send it in flushed chunks: each flush blocks on the
            // socket, so the reported progress follows what the network actually accepted, even on a slow link.
            val buffer = okio.Buffer()
            delegate.writeTo(buffer)
            val total = buffer.size
            var sent = 0L
            onProgress(0L, total)
            while (!buffer.exhausted()) {
                val n = minOf(CHUNK_BYTES, buffer.size)
                sink.write(buffer, n)
                sink.flush()
                sent += n
                onProgress(sent, total)
            }
        }

        private companion object {
            const val CHUNK_BYTES = 8L * 1024
        }
    }

    private fun text(name: String, value: String) = MultipartBody.Part.createFormData(name, value)

    private fun fmt(v: Double, decimals: Int) = String.format(Locale.US, "%.${decimals}f", v)
}
