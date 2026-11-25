package com.fieldtrackpro.android.ui.components

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fieldtrackpro.android.reminders.CheckoutPromptCoordinator
import com.fieldtrackpro.android.ui.theme.BrandNavy
import com.fieldtrackpro.android.ui.theme.BrandWhite
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** "Are you still at the outlet?" - YES keeps the visit open, NO starts check-out. */
@Composable
fun CheckoutReminderDialog(
    prompt: CheckoutPromptCoordinator.Prompt,
    nowMs: Long = System.currentTimeMillis(),
    onYes: () -> Unit,
    onNo: () -> Unit,
    onDismiss: () -> Unit
) {
    val outlet = prompt.outletName?.takeIf { it.isNotBlank() } ?: "the outlet"
    val since = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date(prompt.checkedInAtMs))
    AlertDialog(
        onDismissRequest = onDismiss,
        modifier = Modifier.testTag("checkout_reminder_dialog"),
        title = { Text("Are you still at $outlet?", fontWeight = FontWeight.Bold, color = BrandNavy) },
        text = {
            Column {
                Text("You checked in at $since (${durationText(nowMs - prompt.checkedInAtMs)} ago) and have not checked out.")
                Spacer(Modifier.height(8.dp))
                Text(
                    "If you have left, check out now. You can check out from anywhere; your current location is recorded.",
                    fontSize = 13.sp
                )
            }
        },
        confirmButton = {
            Button(
                onClick = onYes,
                modifier = Modifier.testTag("checkout_reminder_yes"),
                colors = ButtonDefaults.buttonColors(containerColor = BrandNavy, contentColor = BrandWhite)
            ) { Text("Yes, still here") }
        },
        dismissButton = {
            OutlinedButton(onClick = onNo, modifier = Modifier.testTag("checkout_reminder_no")) { Text("No, I have left") }
        }
    )
}

internal fun durationText(ms: Long): String {
    val minutes = (ms.coerceAtLeast(0L) / 60_000L).toInt()
    return when {
        minutes < 60 -> "$minutes min"
        minutes < 48 * 60 -> "${minutes / 60} h ${minutes % 60} min"
        else -> "${minutes / (24 * 60)} days"
    }
}
