package com.fieldtrackpro.android.ui.screens.planning

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fieldtrackpro.android.data.model.OutletTargetDto
import com.fieldtrackpro.android.data.model.PlanFosDto
import com.fieldtrackpro.android.data.model.PlanTeamDto
import com.fieldtrackpro.android.ui.components.OutlineButton
import com.fieldtrackpro.android.ui.components.PrimaryButton
import com.fieldtrackpro.android.ui.components.SkeletonBlock
import com.fieldtrackpro.android.ui.components.StatusChip
import com.fieldtrackpro.android.ui.theme.BrandGold
import com.fieldtrackpro.android.ui.theme.BrandGoldDark
import com.fieldtrackpro.android.ui.theme.BrandLightGray
import com.fieldtrackpro.android.ui.theme.BrandNavy
import com.fieldtrackpro.android.ui.theme.BrandWhite
import com.fieldtrackpro.android.ui.theme.ErrorRed
import com.fieldtrackpro.android.ui.theme.ErrorRedBg
import com.fieldtrackpro.android.ui.theme.KpiNumber
import com.fieldtrackpro.android.ui.theme.LabelCaps
import com.fieldtrackpro.android.ui.theme.LeagueSpartanFamily
import com.fieldtrackpro.android.ui.theme.Navy100
import com.fieldtrackpro.android.ui.theme.Navy50
import com.fieldtrackpro.android.ui.theme.SuccessGreen
import com.fieldtrackpro.android.ui.theme.SuccessGreenBg
import com.fieldtrackpro.android.ui.theme.SuccessGreenText
import com.fieldtrackpro.android.ui.theme.TextPrimary
import com.fieldtrackpro.android.ui.theme.TextSecondary
import com.fieldtrackpro.android.ui.theme.TextSubtle
import com.fieldtrackpro.android.ui.theme.WarningGold
import com.fieldtrackpro.android.ui.theme.WarningGoldBg
import com.fieldtrackpro.android.ui.viewmodel.MonthlyPlanUiState
import com.fieldtrackpro.android.ui.viewmodel.PlanLeft
import com.fieldtrackpro.android.ui.viewmodel.TAB_TARGETS
import com.fieldtrackpro.android.ui.viewmodel.TAB_VISITS
import com.fieldtrackpro.android.ui.viewmodel.TargetEntry
import com.fieldtrackpro.android.ui.viewmodel.TargetMath
import com.fieldtrackpro.android.ui.viewmodel.TargetMonthPoint
import java.math.BigDecimal
import java.util.Calendar

/*
 * Release 3.5: the monthly plan has two tabs. "Visits" is the plan as before; "Targets" is the target dashboard of the
 * shown month: the FOS sees his target vs achieved, how much of it is split across his outlets, the last months, and
 * every assigned outlet (searchable) where he sets or changes the outlet's target. A Team Leader sees his team.
 */

private val Shape16 = RoundedCornerShape(16.dp)
private val SubtleOnNavy = Color(0xFFB4BDD0)

@Composable
internal fun PlanTabs(selected: String, onSelect: (String) -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Navy100).padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        listOf(TAB_VISITS to "Visits", TAB_TARGETS to "Targets").forEach { (key, label) ->
            val on = selected == key
            Box(
                Modifier.weight(1f).clip(RoundedCornerShape(11.dp)).background(if (on) BrandNavy else Color.Transparent)
                    .clickable(role = Role.Tab) { onSelect(key) }.heightIn(min = 44.dp).testTag("tab-$key"),
                contentAlignment = Alignment.Center
            ) {
                Text(label, fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold, fontSize = 15.sp,
                    color = if (on) BrandWhite else BrandNavy)
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------------------------------------------

@Composable
internal fun TargetsDashboard(
    ui: MonthlyPlanUiState,
    onOpenOutlet: (customerId: String, name: String, code: String?) -> Unit,
) {
    val plan = ui.myTargetPlan
    when {
        plan == null -> {
            SkeletonBlock(height = 170.dp); SkeletonBlock(height = 120.dp); SkeletonBlock(height = 160.dp)
        }
        ui.isTeamLeader -> TeamDashboard(ui, plan.teams.firstOrNull())
        else -> FosDashboard(ui, onOpenOutlet)
    }
}

@Composable
private fun FosDashboard(ui: MonthlyPlanUiState, onOpenOutlet: (String, String, String?) -> Unit) {
    val me = ui.myTargetPlan?.me
    val target = ui.myTarget
    Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
        if (me == null || target == null) {
            InfoCard("No target for ${MONTHS[ui.month - 1]} yet",
                "Your Team Leader assigns your monthly target. Once it is set you can split it across your outlets here or while adding a visit.")
        } else {
            MyTargetHero(ui, me)
            SplitCard(ui)
        }
        HistoryCard(ui.history, ui.historyLoading, ui.month, ui.year, title = "Your last months")
        OutletTargetsSection(ui, onOpenOutlet)
    }
}

@Composable
private fun MyTargetHero(ui: MonthlyPlanUiState, me: PlanFosDto) {
    val t = me.target
    val a = me.actual
    Surface(shape = RoundedCornerShape(18.dp), color = BrandNavy, modifier = Modifier.fillMaxWidth().testTag("my-target-hero")) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text("MY TARGET · ${MONTHS[ui.month - 1].uppercase()}", style = LabelCaps, color = SubtleOnNavy)
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                HeroMetric("Sales", a.salesAchieved, t.salesGoal, me.salesPct, Modifier.weight(1f))
                HeroMetric("Collection", a.collectionAchieved, t.collectionGoal, me.collectionPct, Modifier.weight(1f))
            }
            HorizontalDivider(color = Color.White.copy(alpha = 0.12f))
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                SmallOnNavy("Current collection", "${TargetMath.compact(a.currentCollectionAchieved)} of ${TargetMath.compact(t.currentCollectionGoal)}", Modifier.weight(1f))
                SmallOnNavy("Old outstanding", "${TargetMath.compact(a.oldOutstandingCollectionAchieved)} of ${TargetMath.compact(t.oldOutstandingCollectionGoal)}", Modifier.weight(1f))
            }
            paceLine(ui.year, ui.month, me.salesRemaining)?.let {
                Text(it, fontSize = 13.sp, color = Color(0xFFFCC15A), fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

/** "₹40,000 a day to reach your sales target (12 days left)" - only for the running month. */
internal fun paceLine(year: Int, month: Int, salesRemaining: String, now: Calendar = Calendar.getInstance()): String? {
    if (now.get(Calendar.YEAR) != year || now.get(Calendar.MONTH) + 1 != month) return null
    val left = TargetMath.amount(salesRemaining)
    if (left.signum() <= 0) return "Sales target reached this month."
    val daysLeft = now.getActualMaximum(Calendar.DAY_OF_MONTH) - now.get(Calendar.DAY_OF_MONTH) + 1
    val perDay = left.divide(BigDecimal(daysLeft), 0, java.math.RoundingMode.UP)
    return "${TargetMath.inr(perDay)} a day to reach your sales target ($daysLeft day${if (daysLeft == 1) "" else "s"} left)"
}

@Composable
private fun HeroMetric(label: String, achieved: String, target: String, pct: Double?, modifier: Modifier) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(label, fontSize = 13.sp, color = SubtleOnNavy)
        Text(TargetMath.compact(achieved), style = KpiNumber.copy(fontSize = 26.sp), color = BrandWhite)
        Text("of ${TargetMath.compact(target)}", fontSize = 13.sp, color = SubtleOnNavy)
        LinearProgressIndicator(
            progress = { ((pct ?: 0.0) / 100.0).coerceIn(0.0, 1.0).toFloat() },
            color = BrandGold, trackColor = Color.White.copy(alpha = 0.14f),
            modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp))
        )
        Text(pct?.let { "${Math.round(it)}% done" } ?: "-", fontSize = 12.sp, color = BrandWhite, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun SmallOnNavy(label: String, value: String, modifier: Modifier) {
    Column(modifier) {
        Text(label, fontSize = 12.sp, color = SubtleOnNavy, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(value, fontSize = 15.sp, color = BrandWhite, fontWeight = FontWeight.SemiBold)
    }
}

/** How much of the monthly target is split across outlets, per field. */
@Composable
private fun SplitCard(ui: MonthlyPlanUiState) {
    val target = ui.myTarget ?: return
    val left = ui.planLeft ?: return
    val withTarget = ui.outletTargets.size
    Card16(Modifier.testTag("split-card")) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                CardTitle("Split across outlets")
                Text("$withTarget outlet${if (withTarget == 1) "" else "s"} with a target", fontSize = 13.sp, color = TextSecondary)
            }
            when {
                left.over -> StatusChip("Over target", container = ErrorRedBg, content = ErrorRed)
                left.done -> StatusChip("Fully split", container = SuccessGreenBg, content = SuccessGreenText)
                else -> StatusChip("Still to split", container = WarningGoldBg, content = WarningGold)
            }
        }
        SplitRow("Sales", TargetMath.amount(target.salesGoal), left.sales)
        SplitRow("Current collection", TargetMath.amount(target.currentCollectionGoal), left.current)
        SplitRow("Old outstanding", TargetMath.amount(target.oldOutstandingCollectionGoal), left.old)
        ui.targetsReadOnlyReason?.let { Text(it, fontSize = 12.sp, color = TextSubtle) }
            ?: Text("Set an outlet's target below, or while adding a visit.", fontSize = 12.sp, color = TextSubtle)
    }
}

@Composable
private fun SplitRow(label: String, target: BigDecimal, left: BigDecimal) {
    val split = target - left
    val frac = if (target.signum() > 0) (split.toDouble() / target.toDouble()).coerceIn(0.0, 1.0).toFloat() else 0f
    Column(verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.testTag("split-$label")) {
        Row {
            Text(label, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = TextPrimary, modifier = Modifier.weight(1f))
            Text("${TargetMath.compact(split)} of ${TargetMath.compact(target)}", fontSize = 13.sp, color = TextSecondary)
        }
        LinearProgressIndicator(progress = { frac }, color = if (left.signum() < 0) ErrorRed else BrandNavy, trackColor = Navy50,
            modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)))
        Text(leftText(left), fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = leftColor(left))
    }
}

internal fun leftText(left: BigDecimal): String = when {
    left.signum() < 0 -> "Over by ${TargetMath.inr(left.negate())}"
    left.signum() == 0 -> "Fully split"
    else -> "${TargetMath.inr(left)} still to split"
}

internal fun leftColor(left: BigDecimal): Color = when {
    left.signum() < 0 -> ErrorRed
    left.signum() == 0 -> SuccessGreen
    else -> BrandGoldDark
}

/** Target vs achieved for the last months; tap a month to read its numbers. */
@Composable
internal fun HistoryCard(points: List<TargetMonthPoint>, loading: Boolean, month: Int, year: Int, title: String) {
    var metric by rememberSaveable { mutableStateOf("SALES") }
    var picked by remember(points) { mutableIntStateOf(points.lastIndex) }
    Card16(Modifier.testTag("history-card")) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CardTitle(title, Modifier.weight(1f))
            listOf("SALES" to "Sales", "COLLECTION" to "Collection").forEach { (k, l) ->
                val on = metric == k
                Text(l, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = if (on) BrandWhite else BrandNavy,
                    modifier = Modifier.padding(start = 6.dp).clip(RoundedCornerShape(10.dp)).background(if (on) BrandNavy else Navy100)
                        .clickable(role = Role.Tab) { metric = k }.padding(horizontal = 10.dp, vertical = 6.dp))
            }
        }
        if (loading && points.isEmpty()) { SkeletonBlock(height = 130.dp); return@Card16 }
        if (points.isEmpty()) { Text("No history yet.", fontSize = 13.sp, color = TextSecondary); return@Card16 }
        val vals = points.map { p -> if (metric == "SALES") p.salesTarget to p.salesAchieved else p.collectionTarget to p.collectionAchieved }
        val max = vals.maxOf { maxOf(it.first, it.second) }.takeIf { it.signum() > 0 } ?: BigDecimal.ONE
        Row(Modifier.fillMaxWidth().height(130.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Bottom) {
            points.forEachIndexed { i, p ->
                val (tgt, ach) = vals[i]
                val sel = i == picked
                Column(
                    Modifier.weight(1f).fillMaxHeight().clip(RoundedCornerShape(10.dp)).background(if (sel) Navy50 else Color.Transparent)
                        .clickable { picked = i }.padding(horizontal = 4.dp, vertical = 4.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Bottom
                ) {
                    Row(Modifier.weight(1f), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(3.dp)) {
                        Bar(tgt, max, Navy100)
                        Bar(ach, max, if (tgt.signum() > 0 && ach >= tgt) SuccessGreen else BrandGold)
                    }
                    Spacer(Modifier.height(4.dp))
                    Text(MONTHS[p.month - 1].take(3), fontSize = 12.sp, fontWeight = if (sel) FontWeight.Bold else FontWeight.Medium,
                        color = if (p.month == month && p.year == year) BrandNavy else TextSecondary)
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Legend(Navy100, "Target"); Legend(BrandGold, "Achieved"); Legend(SuccessGreen, "Target reached")
        }
        points.getOrNull(picked)?.let { p ->
            val (tgt, ach) = vals[picked]
            val pct = TargetMath.pct(ach, tgt)
            Text(
                "${MONTHS[p.month - 1]} ${p.year}: " + if (!p.set && tgt.signum() == 0) "no target · achieved ${TargetMath.inr(ach)}"
                else "${TargetMath.inr(ach)} of ${TargetMath.inr(tgt)}" + (pct?.let { " · $it%" } ?: ""),
                fontSize = 13.sp, color = TextPrimary, fontWeight = FontWeight.SemiBold, modifier = Modifier.testTag("history-picked")
            )
        }
    }
}

@Composable
private fun Bar(v: BigDecimal, max: BigDecimal, color: Color) {
    val frac = (v.toDouble() / max.toDouble()).coerceIn(0.0, 1.0).toFloat()
    Box(Modifier.width(12.dp).fillMaxHeight(frac.coerceAtLeast(0.02f)).clip(RoundedCornerShape(topStart = 4.dp, topEnd = 4.dp)).background(color))
}

@Composable
private fun Legend(color: Color, label: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(4.dp))
        Text(label, fontSize = 11.sp, color = TextSecondary)
    }
}

/** Every assigned outlet, searchable; tap one to set or change its target. */
@Composable
private fun OutletTargetsSection(ui: MonthlyPlanUiState, onOpenOutlet: (String, String, String?) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable { mutableStateOf("TARGET") }
    var shown by rememberSaveable { mutableIntStateOf(30) }
    val rows = remember(ui.myOutlets, ui.outletTargets) { outletRows(ui) }
    val withTarget = rows.count { it.target != null }
    if (filter == "TARGET" && withTarget == 0 && rows.isNotEmpty() && query.isBlank()) filter = "ALL"
    val q = query.trim().lowercase()
    val visible = rows.filter { (filter == "ALL" || it.target != null) && (q.isEmpty() || it.name.lowercase().contains(q) || (it.code ?: "").lowercase().contains(q)) }
    Card16(Modifier.testTag("outlet-targets")) {
        CardTitle("Outlet targets")
        OutlinedTextField(
            value = query, onValueChange = { query = it; shown = 30 }, singleLine = true,
            placeholder = { Text("Search your outlets by name or code") },
            leadingIcon = { Icon(Icons.Default.Search, contentDescription = null, tint = TextSecondary) },
            trailingIcon = { if (query.isNotEmpty()) IconButton(onClick = { query = "" }) { Icon(Icons.Default.Close, contentDescription = "Clear search") } },
            shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().testTag("outlet-search"),
            colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = BrandGold, unfocusedBorderColor = BrandLightGray)
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterPill("With a target ($withTarget)", filter == "TARGET") { filter = "TARGET"; shown = 30 }
            FilterPill("All my outlets (${rows.size})", filter == "ALL") { filter = "ALL"; shown = 30 }
        }
        when {
            ui.myOutletsLoading && rows.isEmpty() -> repeat(3) { SkeletonBlock(height = 58.dp) }
            visible.isEmpty() -> Text(
                if (q.isNotEmpty()) "No outlet matches \"$query\"." else if (filter == "TARGET") "No outlet has a target yet. Switch to All my outlets to set one."
                else "No outlets are assigned to you.", fontSize = 13.sp, color = TextSecondary)
            else -> {
                visible.take(shown).forEachIndexed { i, r ->
                    if (i > 0) HorizontalDivider(color = BrandLightGray)
                    OutletTargetRow(r) { onOpenOutlet(r.customerId, r.name, r.code) }
                }
                if (visible.size > shown) TextButton(onClick = { shown += 50 }, modifier = Modifier.align(Alignment.CenterHorizontally)) {
                    Text("Show more (${visible.size - shown} left)", color = BrandNavy, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

internal data class OutletRow(val customerId: String, val name: String, val code: String?, val target: OutletTargetDto?, val lastMonth: String?)

/** Saved targets first (most left to sell first), then the other assigned outlets by last month's sales. */
internal fun outletRows(ui: MonthlyPlanUiState): List<OutletRow> {
    val byId = LinkedHashMap<String, OutletRow>()
    ui.outletTargets.values.sortedByDescending { TargetMath.amount(it.salesRemaining) }.forEach { t ->
        byId[t.customerId] = OutletRow(t.customerId, t.outletName ?: "Outlet", t.outletCode, t, ui.lastMonthSales[t.customerId])
    }
    ui.myOutlets.sortedByDescending { TargetMath.amount(it.lastMonthSales) }.forEach { o ->
        if (o.customerId !in byId) byId[o.customerId] = OutletRow(o.customerId, o.outletName, o.outletCode, null, o.lastMonthSales)
    }
    return byId.values.toList()
}

@Composable
private fun OutletTargetRow(r: OutletRow, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 10.dp).testTag("outlet-row-${r.customerId}"),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(r.name, fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, color = BrandNavy,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            val t = r.target
            if (t == null) {
                Text(listOfNotNull(r.code, "No target", r.lastMonth?.let { "Last month ${TargetMath.compact(it)}" }).joinToString(" · "),
                    fontSize = 12.sp, color = TextSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            } else {
                val pct = t.salesPct
                Row(verticalAlignment = Alignment.CenterVertically) {
                    LinearProgressIndicator(
                        progress = { ((pct ?: 0.0) / 100.0).coerceIn(0.0, 1.0).toFloat() },
                        color = if ((pct ?: 0.0) >= 100.0) SuccessGreen else BrandNavy, trackColor = Navy50,
                        modifier = Modifier.weight(1f).height(5.dp).clip(RoundedCornerShape(3.dp))
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(pct?.let { "${Math.round(it)}%" } ?: "-", fontSize = 12.sp, fontWeight = FontWeight.Bold, color = BrandNavy)
                }
                Text("Sales ${TargetMath.compact(t.salesAchieved)} / ${TargetMath.compact(t.salesTarget)} · " +
                    "Collection ${TargetMath.compact(t.collectionAchieved)} / ${TargetMath.compact(t.totalCollectionTarget)}",
                    fontSize = 12.sp, color = TextSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Spacer(Modifier.width(8.dp))
        Text(if (r.target == null) "Set" else "Edit", fontSize = 14.sp, fontWeight = FontWeight.Bold, color = BrandGoldDark)
    }
}

@Composable
private fun FilterPill(label: String, on: Boolean, onClick: () -> Unit) {
    Text(label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = if (on) BrandWhite else BrandNavy,
        modifier = Modifier.clip(RoundedCornerShape(20.dp)).background(if (on) BrandNavy else Navy100)
            .clickable(role = Role.Tab, onClick = onClick).padding(horizontal = 12.dp, vertical = 8.dp))
}

// ---------------------------------------------------------------------------------------------------------------
// Team Leader view (read-only: he splits the team target on the web)
// ---------------------------------------------------------------------------------------------------------------

@Composable
private fun TeamDashboard(ui: MonthlyPlanUiState, team: PlanTeamDto?) {
    Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
        if (team == null || !team.set) {
            InfoCard("No team target for ${MONTHS[ui.month - 1]} yet", "The admin assigns your team's monthly target.")
        } else {
            Surface(shape = RoundedCornerShape(18.dp), color = BrandNavy, modifier = Modifier.fillMaxWidth().testTag("team-target-hero")) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    Text("TEAM TARGET · ${MONTHS[ui.month - 1].uppercase()}", style = LabelCaps, color = SubtleOnNavy)
                    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        HeroMetric("Sales", team.salesAchieved, team.salesTarget, team.salesPct, Modifier.weight(1f))
                        HeroMetric("Collection", team.collectionAchieved, team.collectionTarget, team.collectionPct, Modifier.weight(1f))
                    }
                }
            }
            team.unallocated?.let { u ->
                Card16 {
                    CardTitle("Given to field officers")
                    SplitRow("Sales", TargetMath.amount(team.salesTarget), TargetMath.amount(u.salesTarget))
                    SplitRow("Current collection", TargetMath.amount(team.currentCollectionTarget), TargetMath.amount(u.currentCollectionTarget))
                    SplitRow("Old outstanding", TargetMath.amount(team.oldOutstandingCollectionTarget), TargetMath.amount(u.oldOutstandingCollectionTarget))
                    Text("Split the team target among your field officers on the web: Monthly Targets.", fontSize = 12.sp, color = TextSubtle)
                }
            }
        }
        HistoryCard(ui.history, ui.historyLoading, ui.month, ui.year, title = "Team, last months")
        if (team != null && team.fos.isNotEmpty()) {
            Card16(Modifier.testTag("team-fos")) {
                CardTitle("Field officers")
                team.fos.sortedByDescending { it.salesPct ?: -1.0 }.forEachIndexed { i, f ->
                    if (i > 0) HorizontalDivider(color = BrandLightGray)
                    FosRow(f)
                }
            }
        }
    }
}

@Composable
private fun FosRow(f: PlanFosDto) {
    Column(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(f.employeeName ?: "Field officer", fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.SemiBold, fontSize = 15.sp,
                color = BrandNavy, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
            val op = f.outletPlanning
            when {
                !f.target.set -> StatusChip("No target", container = Navy100, content = TextSecondary)
                op.overPlanned -> StatusChip("Over-split", container = ErrorRedBg, content = ErrorRed)
                op.complete -> StatusChip("Split done", container = SuccessGreenBg, content = SuccessGreenText)
                else -> StatusChip("${TargetMath.compact(op.stillToPlanSales)} to split", container = WarningGoldBg, content = WarningGold)
            }
        }
        if (f.target.set) {
            Text("Sales ${TargetMath.compact(f.actual.salesAchieved)} / ${TargetMath.compact(f.target.salesGoal)}" +
                (f.salesPct?.let { " · ${Math.round(it)}%" } ?: "") +
                "  ·  Collection ${TargetMath.compact(f.actual.collectionAchieved)} / ${TargetMath.compact(f.target.collectionGoal)}",
                fontSize = 12.sp, color = TextSecondary)
        } else {
            Text("Sales so far ${TargetMath.compact(f.actual.salesAchieved)}", fontSize = 12.sp, color = TextSecondary)
        }
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Target boxes (shared by the outlet sheet and Add visit) and the outlet sheet
// ---------------------------------------------------------------------------------------------------------------

/**
 * The three amounts of one outlet's target with the live "still to split" of the month. Empty boxes are 0, and every
 * box is optional. [left] = what remains of the monthly target if this outlet gets [entry].
 */
@Composable
internal fun TargetFields(entry: TargetEntry, onChange: (TargetEntry) -> Unit, left: PlanLeft?, enabled: Boolean = true) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        MoneyBox("Sales", entry.sales, enabled, Modifier.fillMaxWidth().testTag("target-sales")) { onChange(entry.copy(sales = it)) }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            MoneyBox("Current collection", entry.current, enabled, Modifier.weight(1f).testTag("target-current")) { onChange(entry.copy(current = it)) }
            MoneyBox("Old outstanding", entry.old, enabled, Modifier.weight(1f).testTag("target-old")) { onChange(entry.copy(old = it)) }
        }
        left?.let { l ->
            Surface(shape = RoundedCornerShape(12.dp), color = if (l.over) ErrorRedBg else Navy50, modifier = Modifier.fillMaxWidth().testTag("target-left")) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(if (l.over) "More than your monthly target" else "Left of your monthly target after this",
                        fontSize = 12.sp, fontWeight = FontWeight.Bold, color = if (l.over) ErrorRed else BrandNavy)
                    LeftLine("Sales", l.sales); LeftLine("Current collection", l.current); LeftLine("Old outstanding", l.old)
                }
            }
        }
    }
}

@Composable
private fun LeftLine(label: String, v: BigDecimal) {
    Row {
        Text(label, fontSize = 12.sp, color = TextSecondary, modifier = Modifier.weight(1f))
        Text(if (v.signum() < 0) "over by ${TargetMath.inr(v.negate())}" else TargetMath.inr(v),
            fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = if (v.signum() < 0) ErrorRed else TextPrimary)
    }
}

@Composable
private fun MoneyBox(label: String, value: String, enabled: Boolean, modifier: Modifier, onValue: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = { onValue(TargetMath.sanitize(it)) }, enabled = enabled, singleLine = true,
        label = { Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis) }, placeholder = { Text("0") },
        prefix = { Text("₹ ") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        shape = RoundedCornerShape(12.dp), modifier = modifier,
        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = BrandGold, unfocusedBorderColor = BrandLightGray)
    )
}

/** Set / change / remove one outlet's target for the shown month (Targets tab). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun OutletTargetSheet(
    ui: MonthlyPlanUiState,
    customerId: String,
    name: String,
    code: String?,
    onDismiss: () -> Unit,
    onSave: (TargetEntry) -> Unit,
    onRemove: (OutletTargetDto) -> Unit,
    onPlanVisit: () -> Unit,
) {
    val saved = ui.outletTargets[customerId]
    var entry by remember(customerId, saved) { mutableStateOf(TargetMath.entryOf(saved)) }
    var confirmRemove by remember { mutableStateOf(false) }
    val target = ui.myTarget
    val editable = ui.canEditTargets
    ModalBottomSheet(
        onDismissRequest = { if (!ui.targetSaving) onDismiss() },
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = BrandWhite, shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp)
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).imePadding().navigationBarsPadding()
                .padding(horizontal = 20.dp).padding(bottom = 20.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            SheetHeader(name, listOfNotNull(code, "Target for ${MONTHS[ui.month - 1]} ${ui.year}").joinToString(" · "))
            OutletFacts(saved, ui.lastMonthSales[customerId])
            if (!editable) {
                Text(ui.targetsReadOnlyReason ?: "Targets cannot be changed.", fontSize = 14.sp, color = TextSecondary)
            } else {
                TargetFields(entry, { entry = it }, target?.let { TargetMath.leftWith(it, ui.outletTargets.values, customerId, entry) })
                ui.errorMessage?.let { com.fieldtrackpro.android.ui.components.InlineErrorCard(message = it) }
                PrimaryButton(if (saved == null) "Save target" else "Save changes", onClick = { onSave(entry) },
                    loading = ui.targetSaving, enabled = saved != null || !entry.isZero, modifier = Modifier.fillMaxWidth().testTag("save-outlet-target"))
            }
            OutlineButton("Plan a visit here", onClick = onPlanVisit, enabled = !ui.targetSaving, modifier = Modifier.fillMaxWidth())
            if (editable && saved != null) TextButton(onClick = { confirmRemove = true }, enabled = !ui.targetSaving,
                modifier = Modifier.align(Alignment.CenterHorizontally)) {
                Text("Remove this outlet's target", color = ErrorRed, fontWeight = FontWeight.SemiBold)
            }
        }
    }
    if (confirmRemove && saved != null) AlertDialog(
        onDismissRequest = { confirmRemove = false },
        title = { Text("Remove the target?", fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold) },
        text = { Text("${saved.outletName ?: "This outlet"} will have no target for ${MONTHS[ui.month - 1]}. Its amount goes back to \"still to split\".") },
        confirmButton = { TextButton(onClick = { confirmRemove = false; onRemove(saved) }) { Text("Remove", color = ErrorRed, fontWeight = FontWeight.Bold) } },
        dismissButton = { TextButton(onClick = { confirmRemove = false }) { Text("Keep") } }
    )
}

/** What the outlet did: achieved so far this month (when it has a target) and last month's sales. */
@Composable
internal fun OutletFacts(saved: OutletTargetDto?, lastMonth: String?) {
    val facts = listOfNotNull(
        lastMonth?.let { "Last month sales" to TargetMath.inr(it) },
        saved?.let { "Sales this month" to "${TargetMath.inr(it.salesAchieved)}" + (it.salesPct?.let { p -> " (${Math.round(p)}%)" } ?: "") },
        saved?.let { "Collected this month" to TargetMath.inr(it.collectionAchieved) },
    )
    if (facts.isEmpty()) return
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        facts.forEach { (l, v) ->
            Surface(shape = RoundedCornerShape(12.dp), color = Navy50, modifier = Modifier.weight(1f)) {
                Column(Modifier.padding(10.dp)) {
                    Text(l, fontSize = 11.sp, color = TextSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(v, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = BrandNavy, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------------------------

@Composable
private fun Card16(modifier: Modifier = Modifier, content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    Surface(shape = Shape16, color = BrandWhite, modifier = modifier.fillMaxWidth().border(1.dp, BrandLightGray, Shape16)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
    }
}

@Composable
private fun CardTitle(text: String, modifier: Modifier = Modifier) =
    Text(text, fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = BrandNavy, modifier = modifier)

@Composable
private fun InfoCard(title: String, body: String) {
    Card16 {
        Row(verticalAlignment = Alignment.Top) {
            Icon(Icons.Default.Info, contentDescription = null, tint = BrandNavy, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(10.dp))
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(title, fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold, fontSize = 16.sp, color = BrandNavy)
                Text(body, fontSize = 13.sp, color = TextSecondary, textAlign = TextAlign.Start)
            }
        }
    }
}
