package com.fieldtrackpro.android.ui.screens.visits

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fieldtrackpro.android.BuildConfig
import com.fieldtrackpro.android.ui.components.ErrorBanner
import com.fieldtrackpro.android.ui.components.FieldTrackTopAppBar
import com.fieldtrackpro.android.ui.theme.BrandGold
import com.fieldtrackpro.android.ui.theme.BrandLightGray
import com.fieldtrackpro.android.ui.theme.BrandNavy
import com.fieldtrackpro.android.ui.theme.BrandWhite
import com.fieldtrackpro.android.ui.theme.LeagueSpartanFamily
import com.fieldtrackpro.android.ui.theme.LibreBaskervilleFamily
import com.fieldtrackpro.android.ui.theme.SurfaceSecondary
import com.fieldtrackpro.android.ui.theme.TextPrimary
import com.fieldtrackpro.android.ui.theme.TextSecondary
import com.fieldtrackpro.android.ui.viewmodel.CheckOutGps
import com.fieldtrackpro.android.ui.viewmodel.CheckOutRules
import com.fieldtrackpro.android.ui.viewmodel.CheckOutState
import com.fieldtrackpro.android.ui.viewmodel.CheckOutViewModel

/**
 * Check-out (3.4): works anywhere. The location is captured automatically and shown with the distance from the
 * outlet; the button is never disabled for being outside the outlet area or for weak/missing GPS.
 */
@Composable
fun CheckOutScreen(
    visitId: String,
    customerId: String,
    viewModel: CheckOutViewModel,
    onNavigateBack: () -> Unit,
    onSuccess: () -> Unit,
    source: String? = null
) {
    val state by viewModel.state.collectAsState()
    val gps by viewModel.gps.collectAsState()
    val visit by viewModel.visit.collectAsState()
    var notes by remember { mutableStateOf("") }
    var isOfflineMode by remember { mutableStateOf(false) }

    LaunchedEffect(visitId) { viewModel.start(visitId) }

    if (state is CheckOutState.ActionSuccess) {
        LaunchedEffect(state) {
            viewModel.resetState()
            onSuccess()
        }
    }

    Scaffold(topBar = { FieldTrackTopAppBar(title = "Check-Out & Completion", onBackClick = onNavigateBack) }) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(SurfaceSecondary)
                .padding(innerPadding)
                .padding(16.dp)
                .verticalScroll(rememberScrollState())
        ) {
            Card(
                modifier = Modifier.fillMaxWidth().border(1.dp, BrandLightGray, RoundedCornerShape(14.dp)),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = BrandWhite),
                elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
            ) {
                Column(modifier = Modifier.padding(18.dp)) {
                    Text(
                        text = visit?.customerName?.let { "Check out of $it" } ?: "Complete Visit & Check-Out",
                        fontFamily = LeagueSpartanFamily, fontSize = 18.sp, fontWeight = FontWeight.Bold, color = BrandNavy
                    )
                    Text(
                        text = if (source == "REMINDER_NO") "You said you have left the outlet. Check out now; you do not need to go back."
                        else "You can check out from anywhere. Your current location is recorded with the check-out.",
                        fontFamily = LibreBaskervilleFamily, fontSize = 13.sp, color = TextSecondary
                    )

                    Spacer(Modifier.height(16.dp))

                    // Location status (informative, never blocking)
                    val gpsColor = when (val g = gps) {
                        is CheckOutGps.Fix -> if (g.outside || g.poor) BrandGold else Color(0xFF2E7D32)
                        is CheckOutGps.Unavailable -> BrandGold
                        CheckOutGps.Locating -> TextSecondary
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth()
                            .border(1.dp, gpsColor, RoundedCornerShape(10.dp))
                            .padding(12.dp)
                            .testTag("checkout_gps_status"),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        if (gps is CheckOutGps.Locating) {
                            CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp, color = BrandGold)
                            Spacer(Modifier.width(10.dp))
                        }
                        Text(CheckOutRules.describe(gps), fontSize = 13.sp, color = TextPrimary, modifier = Modifier.weight(1f))
                        if (gps !is CheckOutGps.Locating) {
                            TextButton(onClick = { viewModel.refreshLocation() }) { Text("Refresh") }
                        }
                    }

                    Spacer(Modifier.height(16.dp))

                    when (val s = state) {
                        is CheckOutState.Error -> { ErrorBanner(message = s.message); Spacer(Modifier.height(12.dp)) }
                        is CheckOutState.Conflict -> { ErrorBanner(message = s.message); Spacer(Modifier.height(12.dp)) }
                        is CheckOutState.Queued -> {
                            Card(
                                modifier = Modifier.fillMaxWidth().border(1.dp, BrandGold, RoundedCornerShape(8.dp)),
                                shape = RoundedCornerShape(8.dp),
                                colors = CardDefaults.cardColors(containerColor = BrandGold.copy(alpha = 0.12f))
                            ) {
                                Column(modifier = Modifier.padding(12.dp)) {
                                    Text("SAVED - WILL SYNC", fontFamily = LeagueSpartanFamily, fontSize = 12.sp,
                                        fontWeight = FontWeight.Bold, letterSpacing = 0.5.sp, color = BrandNavy)
                                    Text(s.message, fontFamily = LibreBaskervilleFamily, fontSize = 12.sp, color = TextPrimary)
                                }
                            }
                            Spacer(Modifier.height(8.dp))
                            TextButton(onClick = onSuccess) { Text("Done") }
                            Spacer(Modifier.height(8.dp))
                        }
                        else -> Unit
                    }

                    OutlinedTextField(
                        value = notes,
                        onValueChange = { notes = it },
                        label = { Text("Visit Outcome Notes (Optional)", fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.SemiBold) },
                        placeholder = { Text("Enter discussion summary, follow-up items...", color = TextSecondary) },
                        modifier = Modifier.fillMaxWidth().height(100.dp),
                        maxLines = 4,
                        shape = RoundedCornerShape(10.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedTextColor = TextPrimary, unfocusedTextColor = TextPrimary,
                            focusedBorderColor = BrandGold, unfocusedBorderColor = BrandLightGray,
                            focusedContainerColor = BrandWhite, unfocusedContainerColor = BrandWhite
                        )
                    )

                    if (BuildConfig.DEBUG) {
                        // Developer aid only; never shown in release builds.
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = isOfflineMode, onCheckedChange = { isOfflineMode = it })
                            Text("Debug: simulate offline (queue)", fontSize = 12.sp, color = TextSecondary)
                        }
                    }

                    Spacer(Modifier.height(16.dp))

                    val done = state is CheckOutState.Queued
                    val canSubmit = state !is CheckOutState.Processing && !done
                    Button(
                        onClick = { viewModel.executeCheckOut(visitId, notes.ifBlank { null }, source, isOfflineMode) },
                        modifier = Modifier.fillMaxWidth().height(52.dp).testTag("checkout_submit"),
                        shape = RoundedCornerShape(10.dp),
                        enabled = canSubmit,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = BrandNavy, contentColor = BrandWhite,
                            disabledContainerColor = BrandLightGray, disabledContentColor = TextSecondary
                        )
                    ) {
                        if (state is CheckOutState.Processing) {
                            CircularProgressIndicator(color = BrandGold, modifier = Modifier.size(24.dp))
                        } else {
                            Icon(Icons.Default.CheckCircle, contentDescription = null, tint = BrandGold, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(8.dp))
                            Text(
                                if (gps is CheckOutGps.Locating) "CHECK OUT NOW (without waiting for GPS)" else "COMPLETE VISIT & CHECK-OUT",
                                fontFamily = LeagueSpartanFamily, fontWeight = FontWeight.Bold, fontSize = 14.sp, letterSpacing = 0.5.sp
                            )
                        }
                    }
                }
            }
        }
    }
}
