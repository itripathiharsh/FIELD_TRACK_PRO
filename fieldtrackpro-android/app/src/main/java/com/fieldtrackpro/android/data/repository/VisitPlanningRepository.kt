package com.fieldtrackpro.android.data.repository

import com.fieldtrackpro.android.data.api.VisitPlanningApi
import com.fieldtrackpro.android.data.model.EmployeeMonthlyAnalyticsDto
import com.fieldtrackpro.android.data.model.MonthlyVisitPlanDto
import com.fieldtrackpro.android.data.model.PlannedVisitCreateRequest
import com.fieldtrackpro.android.data.model.PlannedVisitDto
import com.fieldtrackpro.android.data.model.PlannedVisitRescheduleRequest
import com.fieldtrackpro.android.data.model.PlannedVisitUpdateRequest
import org.json.JSONObject
import retrofit2.Response

class VisitPlanningRepository(private val visitPlanningApi: VisitPlanningApi) {

    private fun <T> parseError(response: Response<T>, defaultMessage: String): String {
        return try {
            val errorBody = response.errorBody()?.string()
            if (!errorBody.isNullOrBlank()) {
                val json = JSONObject(errorBody)
                val detail = json.optString("detail", "")
                if (detail.isNotBlank()) detail else defaultMessage
            } else {
                defaultMessage
            }
        } catch (_: Exception) {
            defaultMessage
        }
    }

    suspend fun getMyPlan(year: Int? = null, month: Int? = null): Resource<MonthlyVisitPlanDto> {
        return try {
            val response = visitPlanningApi.getMyPlan(year = year, month = month)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to load monthly plan (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun createPlannedVisit(request: PlannedVisitCreateRequest): Resource<PlannedVisitDto> {
        return try {
            val response = visitPlanningApi.createPlannedVisit(request)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to schedule visit (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun updatePlannedVisit(id: String, request: PlannedVisitUpdateRequest): Resource<PlannedVisitDto> {
        return try {
            val response = visitPlanningApi.updatePlannedVisit(id, request)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to update visit (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun reschedulePlannedVisit(id: String, newDate: String): Resource<PlannedVisitDto> {
        return try {
            val response = visitPlanningApi.reschedulePlannedVisit(id, PlannedVisitRescheduleRequest(newDate = newDate))
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to reschedule visit (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    suspend fun deletePlannedVisit(id: String): Resource<Unit> {
        return try {
            val response = visitPlanningApi.deletePlannedVisit(id)
            if (response.isSuccessful) {
                Resource.Success(Unit)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to remove planned visit (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    /** Release 3.5: own monthly targets (read-only on the phone). */
    suspend fun getMyTargetSummary(year: Int, month: Int): Resource<com.fieldtrackpro.android.data.model.TargetSummaryDto> {
        return try {
            val response = visitPlanningApi.getMyTargetSummary(String.format(java.util.Locale.US, "%04d-%02d", year, month))
            if (response.isSuccessful && response.body() != null) Resource.Success(response.body()!!)
            else Resource.Error("Failed to load targets (${response.code()})", response.code())
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }

    // ---- Release 3.5: the FOS's own outlet plan --------------------------------------------------------------
    private fun ym(year: Int, month: Int) = String.format(java.util.Locale.US, "%04d-%02d", year, month)

    /** The server's own message (e.g. "Outlet sales target would exceed ..."), never a bare status code. */
    private fun <R> errorOf(response: retrofit2.Response<*>, what: String): Resource<R> {
        val raw = runCatching { response.errorBody()?.string() }.getOrNull()
        val msg = raw?.let { body ->
            runCatching {
                val o = com.google.gson.JsonParser.parseString(body).asJsonObject
                o.getAsJsonObject("error")?.get("message")?.asString ?: o.get("detail")?.asString
            }.getOrNull()
        }
        return Resource.Error<R>(msg ?: "Could not $what (${response.code()})", response.code())
    }

    suspend fun getMyTargetPlan(year: Int, month: Int): Resource<com.fieldtrackpro.android.data.model.MyTargetPlanDto> = try {
        val r = visitPlanningApi.getMyTargetPlan(ym(year, month))
        if (r.isSuccessful && r.body() != null) Resource.Success(r.body()!!) else errorOf(r, "load your target")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    suspend fun getMyOutletTargets(year: Int, month: Int): Resource<com.fieldtrackpro.android.data.model.OutletTargetListDto> = try {
        val r = visitPlanningApi.getMyOutletTargets(ym(year, month))
        if (r.isSuccessful && r.body() != null) Resource.Success(r.body()!!) else errorOf(r, "load your outlet targets")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    suspend fun suggestOutlets(employeeId: String, year: Int, month: Int): Resource<List<com.fieldtrackpro.android.data.model.SuggestedOutletDto>> = try {
        val r = visitPlanningApi.suggestOutlets(employeeId, ym(year, month))
        if (r.isSuccessful && r.body() != null) Resource.Success(r.body()!!) else errorOf(r, "load your outlets")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    suspend fun saveOutletTargets(rows: List<com.fieldtrackpro.android.data.model.OutletTargetInputDto>): Resource<Int> = try {
        val r = visitPlanningApi.saveOutletTargets(com.fieldtrackpro.android.data.model.OutletTargetBulkRequest(rows))
        if (r.isSuccessful) Resource.Success(r.body()?.saved ?: rows.size) else errorOf(r, "save your outlet targets")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    /** One outlet's target (create or update). The server's refusal message is returned as-is. */
    suspend fun saveOutletTarget(row: com.fieldtrackpro.android.data.model.OutletTargetInputDto): Resource<String?> = try {
        val r = visitPlanningApi.saveOutletTarget(row)
        if (r.isSuccessful) Resource.Success(r.body()?.id) else errorOf(r, "save the outlet target")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    suspend fun deleteOutletTarget(id: String): Resource<Unit> = try {
        val r = visitPlanningApi.deleteOutletTarget(id)
        if (r.isSuccessful) Resource.Success(Unit) else errorOf(r, "remove the outlet target")
    } catch (e: Exception) {
        Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
    }

    suspend fun getMyMonthAnalytics(year: Int? = null, month: Int? = null): Resource<EmployeeMonthlyAnalyticsDto> {
        return try {
            val response = visitPlanningApi.getMyMonthAnalytics(year = year, month = month)
            if (response.isSuccessful && response.body() != null) {
                Resource.Success(response.body()!!)
            } else {
                val errorMsg = parseError(response, com.fieldtrackpro.android.data.remote.HttpErrors.message(response.code(), "Failed to load monthly analytics (${response.code()})"))
                Resource.Error(errorMsg, response.code())
            }
        } catch (e: Exception) {
            Resource.Error(com.fieldtrackpro.android.data.remote.NetworkErrors.friendly(e))
        }
    }
}
