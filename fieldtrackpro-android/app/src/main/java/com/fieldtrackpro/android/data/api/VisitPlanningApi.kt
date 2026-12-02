package com.fieldtrackpro.android.data.api

import com.fieldtrackpro.android.data.model.EmployeeMonthlyAnalyticsDto
import com.fieldtrackpro.android.data.model.MonthlyVisitPlanDto
import com.fieldtrackpro.android.data.model.PlannedVisitCreateRequest
import com.fieldtrackpro.android.data.model.PlannedVisitDto
import com.fieldtrackpro.android.data.model.PlannedVisitRescheduleRequest
import com.fieldtrackpro.android.data.model.PlannedVisitUpdateRequest
import com.fieldtrackpro.android.data.model.TargetSummaryDto
import com.fieldtrackpro.android.data.model.MyTargetPlanDto
import com.fieldtrackpro.android.data.model.OutletTargetBulkRequest
import com.fieldtrackpro.android.data.model.OutletTargetBulkResponse
import com.fieldtrackpro.android.data.model.OutletTargetListDto
import com.fieldtrackpro.android.data.model.SuggestedOutletDto
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

interface VisitPlanningApi {

    /** Release 3.5: the signed-in FOS's own Target vs Achievement for a month (YYYY-MM). */
    @GET("api/v1/targets/summary")
    suspend fun getMyTargetSummary(@Query("month") month: String): Response<TargetSummaryDto>

    /** Release 3.5: own target, achievement and "still to plan" (the FOS's view of the planning hierarchy). */
    @GET("api/v1/targets/plan")
    suspend fun getMyTargetPlan(@Query("month") month: String): Response<MyTargetPlanDto>

    /** Release 3.5: own outlet targets for the month with achievement from Tally. */
    @GET("api/v1/targets")
    suspend fun getMyOutletTargets(@Query("month") month: String): Response<OutletTargetListDto>

    /** Release 3.5: own assigned outlets with last month's sales (planning hints). */
    @GET("api/v1/targets/suggest-outlets")
    suspend fun suggestOutlets(@Query("employee_id") employeeId: String, @Query("month") month: String): Response<List<SuggestedOutletDto>>

    /** Release 3.5: save the outlet plan in one request (all rows or none; the server checks the total). */
    /** Creates or updates ONE outlet's target for the month; the server checks the FOS's total against his target. */
    @POST("api/v1/targets")
    suspend fun saveOutletTarget(@Body request: com.fieldtrackpro.android.data.model.OutletTargetInputDto): Response<com.fieldtrackpro.android.data.model.OutletTargetSavedDto>

    @POST("api/v1/targets/bulk")
    suspend fun saveOutletTargets(@Body request: OutletTargetBulkRequest): Response<OutletTargetBulkResponse>

    @DELETE("api/v1/targets/{id}")
    suspend fun deleteOutletTarget(@Path("id") id: String): Response<Unit>

    @GET("api/v1/visit-planning/my-plan")
    suspend fun getMyPlan(
        @Query("year") year: Int? = null,
        @Query("month") month: Int? = null
    ): Response<MonthlyVisitPlanDto>

    @POST("api/v1/visit-planning/visits")
    suspend fun createPlannedVisit(
        @Body request: PlannedVisitCreateRequest
    ): Response<PlannedVisitDto>

    @PATCH("api/v1/visit-planning/visits/{id}")
    suspend fun updatePlannedVisit(
        @Path("id") id: String,
        @Body request: PlannedVisitUpdateRequest
    ): Response<PlannedVisitDto>

    @POST("api/v1/visit-planning/visits/{id}/reschedule")
    suspend fun reschedulePlannedVisit(
        @Path("id") id: String,
        @Body request: PlannedVisitRescheduleRequest
    ): Response<PlannedVisitDto>

    @DELETE("api/v1/visit-planning/visits/{id}")
    suspend fun deletePlannedVisit(
        @Path("id") id: String
    ): Response<Unit>

    @GET("api/v1/visit-planning/analytics/my-month")
    suspend fun getMyMonthAnalytics(
        @Query("year") year: Int? = null,
        @Query("month") month: Int? = null
    ): Response<EmployeeMonthlyAnalyticsDto>
}
