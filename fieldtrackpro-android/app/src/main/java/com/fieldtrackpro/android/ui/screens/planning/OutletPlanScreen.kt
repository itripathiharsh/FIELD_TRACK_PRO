package com.fieldtrackpro.android.ui.screens.planning

import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fieldtrackpro.android.ui.components.FieldTrackTopAppBar
import com.fieldtrackpro.android.ui.components.InlineErrorCard
import com.fieldtrackpro.android.ui.components.OutlineButton
import com.fieldtrackpro.android.ui.components.PrimaryButton
import com.fieldtrackpro.android.ui.components.SkeletonBlock
import com.fieldtrackpro.android.ui.theme.BrandGold
import com.fieldtrackpro.android.ui.theme.BrandLightGray
import com.fieldtrackpro.android.ui.theme.BrandNavy
import com.fieldtrackpro.android.ui.theme.BrandWhite
import com.fieldtrackpro.android.ui.theme.ErrorRed
import com.fieldtrackpro.android.ui.theme.LeagueSpartanFamily
import com.fieldtrackpro.android.ui.theme.Navy50
import com.fieldtrackpro.android.ui.theme.SuccessGreen
import com.fieldtrackpro.android.ui.theme.SurfaceSecondary
import com.fieldtrackpro.android.ui.theme.SystemBarIcons
import com.fieldtrackpro.android.ui.theme.TextPrimary
import com.fieldtrackpro.android.ui.theme.TextSecondary
import com.fieldtrackpro.android.ui.theme.TextSubtle
import com.fieldtrackpro.android.ui.theme.WarningGold
import com.fieldtrackpro.android.ui.viewmodel.OutletDraft
import com.fieldtrackpro.android.ui.viewmodel.OutletPlanMath
import com.fieldtrackpro.android.ui.viewmodel.OutletPlanUiState
import com.fieldtrackpro.android.ui.viewmodel.OutletPlanViewModel
import com.fieldtrackpro.android.utils.MoneyFormat

/** Release 3.5: "Split my target" - the field officer divides his own monthly target across his outlets. */
@Composable
fun OutletPlanScreen(
    year: Int,
    month: Int,
    viewModel: OutletPlanViewModel,
    onNavigateBack: () -> Unit
) {
    val ui by viewModel.uiState.collectAsState()
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(year, month) { viewModel.load(year, month) }
    LaunchedEffect(ui.successMessage) {
        ui.successMessage?.let { snackbar.showSnackbar(it); viewModel.clearMessages() }
    }
    OutletPlanContent(
        ui = ui, snackbar = snackbar, onBack = onNavigateBack, onRetry = viewModel::reload,
        onEdit = viewModel::edit, onRemove = viewModel::remove, onAddOutlets = viewModel::addAssignedOutlets, onSave = viewModel::save
    )
}

/** Stateless body (also used by tests). */
@Composable
fun OutletPlanContent(
    ui: OutletPlanUiState,
    snackbar: SnackbarHostState = remember { SnackbarHostState() },
    onBack: () -> Unit = {},
    onRetry: () -> Unit = {},
    onEdit: (String, String, String) -> Unit = { _, _, _ -> },
    onRemove: (OutletDraft) -> Unit = {},
    onAddOutlets: () -> Unit = {},
    onSave: () -> Unit = {}
) {
    SystemBarIcons(darkIcons = true)
    var confirmRemove by remember { mutableStateOf<OutletDraft?>(null) }
    Scaffold(
        topBar = {
            FieldTrackTopAppBar(title = "Split my target", onBackClick = onBack, actions = {
                IconButton(onClick = onRetry) { Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = BrandNavy) }
            })
        },
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            if (ui.canEdit && ui.plan != null) {
                Surface(color = BrandWhite, shadowElevation = 8.dp) {
                    Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        ui.errorMessage?.let { InlineErrorCard(message = it) }
                        PrimaryButton(
                            text = if (ui.hasChanges) "Save my outlet plan" else "Saved",
                            onClick = onSave,
                            enabled = ui.hasChanges && ui.left?.over != true && !ui.isSaving,
                            loading = ui.isSaving,
                            modifier = Modifier.fillMaxWidth().testTag("save-outlet-plan")
                        )
                    }
                }
            }
        },
        containerColor = SurfaceSecondary
    ) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Text("${MONTHS[(ui.month - 1).coerceIn(0, 11)]} ${ui.year}", fontFamily = LeagueSpartanFamily,
                fontWeight = FontWeight.Bold, fontSize = 20.sp, color = BrandNavy)
            when {
                ui.loadError != null -> InlineErrorCard(message = ui.loadError, onRetry = onRetry)
                ui.isLoading && ui.plan == null -> repeat(3) { SkeletonBlock(height = 90.dp) }
                ui.plan != null -> {
                    val target = ui.target
                    if (target == null) {
                        InfoCard(ui.readOnlyReason ?: "No target yet.")
                    } else {
                        TargetLeftCard(ui)
                        ui.readOnlyReason?.let { InfoCard(it, locked = true) }
                        if (ui.canEdit) {
                            OutlineButton(
                                text = if (ui.isAddingOutlets) "Adding outlets…" else "Add my outlets",
                                onClick = onAddOutlets, enabled = !ui.isAddingOutlets, icon = Icons.Default.Add,
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                        if (ui.rows.isEmpty()) {
                            Text("No outlets in your plan yet. Tap “Add my outlets” to list the outlets assigned to you, then type how much you plan to sell and collect at each.",
                                fontSize = 14.sp, color = TextSecondary)
                        }
                        ui.rows.forEach { row ->
                            OutletRow(row, ui.canEdit, onEdit, onRemove = { if (row.targetId != null) confirmRemove = row else onRemove(row) })
                        }
                        if (!ui.canEdit) ui.errorMessage?.let { InlineErrorCard(message = it) }
                        Spacer(Modifier.height(80.dp))
                    }
                }
            }
        }
    }
    confirmRemove?.let { row ->
        AlertDialog(
            onDismissRequest = { confirmRemove = null },
            title = { Text("Remove ${row.outletName}?") },
            text = { Text("Its target will be removed from your plan. The amount goes back to “still to plan”.") },
            confirmButton = { TextButton(onClick = { confirmRemove = null; onRemove(row) }) { Text("Remove", color = ErrorRed, fontWeight = FontWeight.Bold) } },
            dismissButton = { TextButton(onClick = { confirmRemove = null }) { Text("Keep") } }
        )
    }
}

@Composable
private fun InfoCard(text: String, locked: Boolean = false) {
    Surface(shape = RoundedCornerShape(14.dp), color = Navy50, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            if (locked) { Icon(Icons.Default.Lock, contentDescription = null, tint = BrandNavy); Spacer(Modifier.width(10.dp)) }
            Text(text, fontSize = 14.sp, color = TextPrimary)
        }
    }
}

@Composable
private fun TargetLeftCard(ui: OutletPlanUiState) {
    val t = ui.target ?: return
    val left = ui.left ?: return
    Surface(shape = RoundedCornerShape(16.dp), color = BrandWhite, modifier = Modifier.fillMaxWidth().border(1.dp, BrandLightGray, RoundedCornerShape(16.dp))
        .testTag("target-left-card")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("My target this month", fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = BrandNavy)
            Text("Set by your Team Leader. Split it across your outlets below.", fontSize = 12.sp, color = TextSubtle)
            listOf(
                Triple("Sales", t.salesGoal, left.sales),
                Triple("Current collection", t.currentCollectionGoal, left.current),
                Triple("Old outstanding", t.oldOutstandingCollectionGoal, left.old),
            ).forEach { (label, goal, l) ->
                val g = OutletPlanMath.amount(goal)
                val planned = g - l
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(Modifier.fillMaxWidth()) {
                        Text(label, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = TextPrimary, modifier = Modifier.weight(1f))
                        Text(MoneyFormat.inr(g), fontWeight = FontWeight.Bold, fontSize = 14.sp, color = BrandNavy)
                    }
                    LinearProgressIndicator(
                        progress = { if (g.signum() > 0) planned.divide(g, 4, java.math.RoundingMode.HALF_UP).toFloat().coerceIn(0f, 1f) else 0f },
                        modifier = Modifier.fillMaxWidth().height(6.dp),
                        color = if (l.signum() < 0) ErrorRed else if (l.signum() == 0) SuccessGreen else BrandGold, trackColor = Navy50
                    )
                    Text(
                        when {
                            l.signum() < 0 -> "Over by ${MoneyFormat.inr(l.negate())} - lower an outlet"
                            l.signum() == 0 -> if (g.signum() == 0) "No target for this" else "Fully planned"
                            else -> "Still to plan ${MoneyFormat.inr(l)}"
                        },
                        fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                        color = when { l.signum() < 0 -> ErrorRed; l.signum() == 0 -> SuccessGreen; else -> WarningGold },
                        modifier = Modifier.testTag("left-$label")
                    )
                }
            }
            ui.plan?.me?.actual?.let { a ->
                Text("Achieved so far (Tally): sales ${MoneyFormat.inr(OutletPlanMath.amount(a.salesAchieved))} · collected ${MoneyFormat.inr(OutletPlanMath.amount(a.collectionAchieved))}",
                    fontSize = 12.sp, color = TextSecondary)
            }
        }
    }
}

@Composable
private fun OutletRow(row: OutletDraft, canEdit: Boolean, onEdit: (String, String, String) -> Unit, onRemove: () -> Unit) {
    Surface(shape = RoundedCornerShape(16.dp), color = BrandWhite, modifier = Modifier.fillMaxWidth().border(1.dp, BrandLightGray, RoundedCornerShape(16.dp))) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(row.outletName, fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, color = BrandNavy,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    val sub = listOfNotNull(row.outletCode, row.hint).joinToString(" · ")
                    if (sub.isNotBlank()) Text(sub, fontSize = 12.sp, color = TextSecondary)
                }
                if (canEdit) IconButton(onClick = onRemove) { Icon(Icons.Default.Delete, contentDescription = "Remove ${row.outletName}", tint = TextSubtle) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("sales" to "Sales", "current" to "Current coll.", "old" to "Old outstanding").forEach { (key, label) ->
                    val value = when (key) { "sales" -> row.sales; "current" -> row.current; else -> row.old }
                    if (canEdit) {
                        OutlinedTextField(
                            value = if (value == "0") "" else value,
                            onValueChange = { onEdit(row.customerId, key, it) },
                            label = { Text(label, fontSize = 11.sp) },
                            placeholder = { Text("0") },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            shape = RoundedCornerShape(10.dp),
                            colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = BrandGold, unfocusedBorderColor = BrandLightGray),
                            modifier = Modifier.weight(1f).testTag("$key-${row.customerId}")
                        )
                    } else {
                        Column(Modifier.weight(1f)) {
                            Text(label, fontSize = 11.sp, color = TextSubtle)
                            Text(MoneyFormat.inr(OutletPlanMath.amount(value)), fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = TextPrimary)
                        }
                    }
                }
            }
            if (row.salesAchieved != null) {
                val pct = row.salesPct?.let { String.format(java.util.Locale.US, " (%.0f%%)", it) } ?: ""
                Text("Achieved: sales ${MoneyFormat.inr(OutletPlanMath.amount(row.salesAchieved))}$pct · collected ${MoneyFormat.inr(OutletPlanMath.amount(row.collectionAchieved))}",
                    fontSize = 12.sp, color = TextSecondary)
            }
        }
    }
}

