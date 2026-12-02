package com.fieldtrackpro.android.data.model

import com.google.gson.annotations.SerializedName

/**
 * Release 3.5: the field officer's own Target vs Achievement for a month (GET /api/v1/targets/summary).
 * Amounts are decimal strings, exactly as the API sends them. The FOS splits his own target across outlets
 * (see the outlet-plan models below); the target itself is set by his Team Leader / the admin.
 */
data class TargetTotalsDto(
    @SerializedName("targets") val targets: Int = 0,
    @SerializedName("outlets") val outlets: Int = 0,
    @SerializedName("sales_target") val salesTarget: String = "0",
    @SerializedName("sales_achieved") val salesAchieved: String = "0",
    @SerializedName("sales_remaining") val salesRemaining: String = "0",
    @SerializedName("sales_pct") val salesPct: Double? = null,
    @SerializedName("current_collection_target") val currentCollectionTarget: String = "0",
    @SerializedName("old_outstanding_collection_target") val oldOutstandingCollectionTarget: String = "0",
    @SerializedName("collection_target") val collectionTarget: String = "0",
    @SerializedName("collection_achieved") val collectionAchieved: String = "0",
    @SerializedName("collection_remaining") val collectionRemaining: String = "0",
    @SerializedName("collection_pct") val collectionPct: Double? = null,
    @SerializedName("current_collection_achieved") val currentCollectionAchieved: String = "0",
    @SerializedName("old_outstanding_collection_achieved") val oldOutstandingCollectionAchieved: String = "0"
)

data class TargetSummaryDto(
    @SerializedName("period") val period: String,
    @SerializedName("locked") val locked: Boolean = false,
    @SerializedName("scope") val scope: String = "FOS",
    @SerializedName("totals") val totals: TargetTotalsDto = TargetTotalsDto(),
    /** The month goal set by the Team Leader / admin (null on an older server). */
    @SerializedName("goals") val goals: GoalTotalsDto? = null
)

data class GoalTotalsDto(
    @SerializedName("fos_with_goal") val fosWithGoal: Int = 0,
    @SerializedName("sales_goal") val salesGoal: String = "0",
    @SerializedName("sales_achieved") val salesAchieved: String = "0",
    @SerializedName("sales_pct") val salesPct: Double? = null,
    @SerializedName("collection_goal") val collectionGoal: String = "0",
    @SerializedName("collection_achieved") val collectionAchieved: String = "0",
    @SerializedName("collection_pct") val collectionPct: Double? = null
)


/* ---------------------------------------------------------------------------------------------------------------
 * Release 3.5: the FOS splits HIS OWN monthly target across his outlets (GET /targets/plan, GET /targets,
 * GET /targets/suggest-outlets, POST /targets/bulk, DELETE /targets/{id}). The server enforces every rule
 * (own outlets only, total <= his target, past / closed months read-only); the phone only shows and submits.
 * ------------------------------------------------------------------------------------------------------------- */

data class PlanTargetDto(
    @SerializedName("set") val set: Boolean = false,
    @SerializedName("sales_goal") val salesGoal: String = "0",
    @SerializedName("current_collection_goal") val currentCollectionGoal: String = "0",
    @SerializedName("old_outstanding_collection_goal") val oldOutstandingCollectionGoal: String = "0",
    @SerializedName("collection_goal") val collectionGoal: String = "0"
)

data class PlanActualDto(
    @SerializedName("sales_achieved") val salesAchieved: String = "0",
    @SerializedName("collection_achieved") val collectionAchieved: String = "0",
    @SerializedName("current_collection_achieved") val currentCollectionAchieved: String = "0",
    @SerializedName("old_outstanding_collection_achieved") val oldOutstandingCollectionAchieved: String = "0"
)

data class PlanOutletPlanningDto(
    @SerializedName("planned_sales") val plannedSales: String = "0",
    @SerializedName("planned_collection") val plannedCollection: String = "0",
    @SerializedName("still_to_plan_sales") val stillToPlanSales: String = "0",
    @SerializedName("still_to_plan_collection") val stillToPlanCollection: String = "0",
    @SerializedName("complete") val complete: Boolean = false,
    @SerializedName("over_planned") val overPlanned: Boolean = false
)

data class PlanFosDto(
    @SerializedName("employee_id") val employeeId: String,
    @SerializedName("employee_name") val employeeName: String? = null,
    @SerializedName("target") val target: PlanTargetDto = PlanTargetDto(),
    @SerializedName("actual") val actual: PlanActualDto = PlanActualDto(),
    @SerializedName("sales_pct") val salesPct: Double? = null,
    @SerializedName("collection_pct") val collectionPct: Double? = null,
    @SerializedName("sales_remaining") val salesRemaining: String = "0",
    @SerializedName("collection_remaining") val collectionRemaining: String = "0",
    @SerializedName("outlet_planning") val outletPlanning: PlanOutletPlanningDto = PlanOutletPlanningDto()
)

/** Amounts of one level (Team Leader target) still free to give to field officers. */
data class PlanAmountsDto(
    @SerializedName("sales_target") val salesTarget: String = "0",
    @SerializedName("current_collection_target") val currentCollectionTarget: String = "0",
    @SerializedName("old_outstanding_collection_target") val oldOutstandingCollectionTarget: String = "0"
)

/** A Team Leader's team for the month (GET /targets/plan as a Team Leader): his target, actuals and his FOS. */
data class PlanTeamDto(
    @SerializedName("team_leader_id") val teamLeaderId: String,
    @SerializedName("team_leader_name") val teamLeaderName: String? = null,
    @SerializedName("set") val set: Boolean = false,
    @SerializedName("sales_target") val salesTarget: String = "0",
    @SerializedName("current_collection_target") val currentCollectionTarget: String = "0",
    @SerializedName("old_outstanding_collection_target") val oldOutstandingCollectionTarget: String = "0",
    @SerializedName("collection_target") val collectionTarget: String = "0",
    @SerializedName("sales_achieved") val salesAchieved: String = "0",
    @SerializedName("collection_achieved") val collectionAchieved: String = "0",
    @SerializedName("sales_pct") val salesPct: Double? = null,
    @SerializedName("collection_pct") val collectionPct: Double? = null,
    @SerializedName("allocated") val allocated: PlanAmountsDto? = null,
    @SerializedName("unallocated") val unallocated: PlanAmountsDto? = null,
    @SerializedName("fos") val fos: List<PlanFosDto> = emptyList()
)

/** GET /targets/plan as seen by a FOS: his own target and whether he may plan outlets this month. */
data class MyTargetPlanDto(
    @SerializedName("period") val period: String,
    @SerializedName("viewer") val viewer: String = "FOS",
    @SerializedName("locked") val locked: Boolean = false,
    @SerializedName("past_month") val pastMonth: Boolean = false,
    @SerializedName("me") val me: PlanFosDto? = null,
    @SerializedName("can_plan_outlets") val canPlanOutlets: Boolean = false,
    /** Team Leader viewer: his own team. */
    @SerializedName("teams") val teams: List<PlanTeamDto> = emptyList()
)

/** One outlet target row (GET /targets). */
data class OutletTargetDto(
    @SerializedName("id") val id: String,
    @SerializedName("employee_id") val employeeId: String,
    @SerializedName("customer_id") val customerId: String,
    @SerializedName("outlet_name") val outletName: String? = null,
    @SerializedName("outlet_code") val outletCode: String? = null,
    @SerializedName("sales_target") val salesTarget: String = "0",
    @SerializedName("sales_achieved") val salesAchieved: String = "0",
    @SerializedName("sales_remaining") val salesRemaining: String = "0",
    @SerializedName("sales_pct") val salesPct: Double? = null,
    @SerializedName("current_collection_target") val currentCollectionTarget: String = "0",
    @SerializedName("old_outstanding_collection_target") val oldOutstandingCollectionTarget: String = "0",
    @SerializedName("total_collection_target") val totalCollectionTarget: String = "0",
    @SerializedName("collection_achieved") val collectionAchieved: String = "0",
    @SerializedName("current_collection_achieved") val currentCollectionAchieved: String = "0",
    @SerializedName("old_outstanding_collection_achieved") val oldOutstandingCollectionAchieved: String = "0",
    @SerializedName("collection_remaining") val collectionRemaining: String = "0",
    @SerializedName("collection_pct") val collectionPct: Double? = null
)

data class OutletTargetListDto(
    @SerializedName("period") val period: String,
    @SerializedName("locked") val locked: Boolean = false,
    @SerializedName("can_edit") val canEdit: Boolean = false,
    @SerializedName("rows") val rows: List<OutletTargetDto> = emptyList()
)

/** An assigned outlet with last month's sales, offered when planning (GET /targets/suggest-outlets). */
data class SuggestedOutletDto(
    @SerializedName("customer_id") val customerId: String,
    @SerializedName("outlet_name") val outletName: String,
    @SerializedName("outlet_code") val outletCode: String? = null,
    @SerializedName("last_month_sales") val lastMonthSales: String = "0"
)

data class OutletTargetInputDto(
    @SerializedName("month") val month: String,
    @SerializedName("employee_id") val employeeId: String,
    @SerializedName("customer_id") val customerId: String,
    @SerializedName("sales_target") val salesTarget: String,
    @SerializedName("current_collection_target") val currentCollectionTarget: String,
    @SerializedName("old_outstanding_collection_target") val oldOutstandingCollectionTarget: String
)

data class OutletTargetBulkRequest(@SerializedName("targets") val targets: List<OutletTargetInputDto>)

data class OutletTargetBulkResponse(@SerializedName("saved") val saved: Int = 0)

data class OutletTargetSavedDto(@SerializedName("id") val id: String? = null)
