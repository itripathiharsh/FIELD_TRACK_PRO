package com.fieldtrackpro.android.data.model

import com.google.gson.annotations.SerializedName

/**
 * Release 3.5: the field officer's own Target vs Achievement for a month (GET /api/v1/targets/summary).
 * Amounts are decimal strings, exactly as the API sends them. Targets are read-only on the phone.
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
