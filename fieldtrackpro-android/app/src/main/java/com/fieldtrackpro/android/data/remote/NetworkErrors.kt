package com.fieldtrackpro.android.data.remote

/**
 * Plain messages for failed requests. Field staff never see technical connection details (server address, port,
 * timeout in milliseconds, exception class): a connection problem says so in words, anything else asks to retry.
 */
object NetworkErrors {
    const val NO_CONNECTION = "Can't reach the server. Check your internet connection and try again."
    const val GENERIC = "Something went wrong. Please try again."

    fun friendly(e: Throwable): String = when (e) {
        is java.io.IOException -> NO_CONNECTION // UnknownHost, Connect, SocketTimeout, SSL, interrupted streams
        else -> GENERIC
    }
}
