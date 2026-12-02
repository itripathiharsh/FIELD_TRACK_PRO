package com.fieldtrackpro.android.ui.navigation

import java.net.URLEncoder

sealed class Screen(val route: String) {
    object Splash : Screen("splash")
    object Login : Screen("login")
    object ChangePassword : Screen("change_password")
    object Dashboard : Screen("dashboard")
    object TodayVisits : Screen("today_visits")
    object VisitDetails : Screen("visit_details/{visitId}") {
        fun createRoute(visitId: String) = "visit_details/$visitId"
    }
    object CheckIn : Screen("check_in/{visitId}/{customerId}") {
        fun createRoute(visitId: String, customerId: String) = "check_in/$visitId/$customerId"
    }
    object CheckOut : Screen("check_out/{visitId}/{customerId}?source={source}") {
        /** [source]: REMINDER_NO when opened from the "No, I have left" reminder answer; null = manual. */
        fun createRoute(visitId: String, customerId: String, source: String? = null) =
            "check_out/$visitId/$customerId" + (source?.let { "?source=$it" } ?: "")
    }
    object MediaUpload : Screen("media_upload/{visitId}") {
        fun createRoute(visitId: String) = "media_upload/$visitId"
    }
    object OrderCapture : Screen("order_capture/{visitId}") {
        fun createRoute(visitId: String) = "order_capture/$visitId"
    }
    object ProfileSettings : Screen("profile_settings")
    object OfflineQueue : Screen("offline_queue")
    object Map : Screen("map/{customerId}") {
        fun createRoute(customerId: String) = "map/$customerId"
    }
    object AttachmentPreview : Screen("attachment_preview/{mediaId}/{fileName}/{isPhoto}") {
        fun createRoute(mediaId: String, fileName: String, isPhoto: Boolean): String {
            val encoded = try {
                URLEncoder.encode(fileName, "UTF-8")
            } catch (e: Exception) {
                fileName
            }
            return "attachment_preview/$mediaId/$encoded/$isPhoto"
        }
    }
    object VisitSummary : Screen("visit_summary/{visitId}") {
        fun createRoute(visitId: String) = "visit_summary/$visitId"
    }
    object SubmissionSuccess : Screen("submission_success/{visitId}") {
        fun createRoute(visitId: String) = "submission_success/$visitId"
    }
    object RequirementForm : Screen("requirement_form/{visitId}") {
        fun createRoute(visitId: String) = "requirement_form/$visitId"
    }
    object Notifications : Screen("notifications")
    object Signature : Screen("signature/{visitId}") {
        fun createRoute(visitId: String) = "signature/$visitId"
    }
    object OutletAccount : Screen("outlet_account/{visitId}/{customerId}") {
        fun createRoute(visitId: String, customerId: String) = "outlet_account/$visitId/$customerId"
    }
    object CollectPayment : Screen("collect_payment/{visitId}/{customerId}") {
        fun createRoute(visitId: String, customerId: String) = "collect_payment/$visitId/$customerId"
    }
    object AddCustomer : Screen("add_customer")
    object MonthlyPlanning : Screen("monthly_planning")
    /** Release 3.5: the FOS splits his own target across his outlets. */
    object OutletPlan : Screen("outlet_plan/{year}/{month}") {
        fun createRoute(year: Int, month: Int) = "outlet_plan/$year/$month"
    }
    object EmployeeDashboard : Screen("employee_dashboard")
}
