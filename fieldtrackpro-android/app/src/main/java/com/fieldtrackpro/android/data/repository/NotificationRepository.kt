package com.fieldtrackpro.android.data.repository

import com.fieldtrackpro.android.data.api.NotificationApi
import com.fieldtrackpro.android.data.model.NotificationDto

class NotificationRepository(private val notificationApi: NotificationApi) {

    suspend fun getMyNotifications(): Resource<List<NotificationDto>> {
        return try {
            val response = notificationApi.getMyNotifications()
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to load notifications (${response.code()})"))
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun markAsRead(notificationId: String): Resource<Unit> {
        return try {
            val response = notificationApi.markAsRead(notificationId)
            if (response.isSuccessful) {
                Resource.Success(Unit)
            } else {
                Resource.Error(com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to mark as read (${response.code()})"))
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }
}
