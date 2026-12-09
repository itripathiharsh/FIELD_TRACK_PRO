package com.fieldtrackpro.android

import com.fieldtrackpro.android.data.remote.NetworkErrors
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

/** Field staff never see a server address, port or timeout: connection failures read in plain words. */
class NetworkErrorsTest {
    @Test
    fun connectionFailuresSayCannotReachTheServer() {
        val raw = "failed to connect to /192.168.1.40 (port 8000) from /10.0.0.5 (port 51234) after 10000ms"
        for (e in listOf(java.net.ConnectException(raw), java.net.SocketTimeoutException(raw),
                         java.net.UnknownHostException("api.example.com"), java.io.IOException(raw))) {
            val msg = NetworkErrors.friendly(e)
            assertEquals(NetworkErrors.NO_CONNECTION, msg)
            assertFalse(msg.contains("192.168") || msg.contains("port") || msg.contains("ms"))
        }
    }

    @Test
    fun anythingElseAsksToRetryWithoutTechnicalDetail() {
        assertEquals(NetworkErrors.GENERIC, NetworkErrors.friendly(IllegalStateException("Expected BEGIN_OBJECT")))
    }
}
