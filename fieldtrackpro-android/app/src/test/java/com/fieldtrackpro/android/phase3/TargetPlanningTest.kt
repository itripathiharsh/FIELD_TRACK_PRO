package com.fieldtrackpro.android.phase3

import com.fieldtrackpro.android.data.api.VisitPlanningApi
import com.fieldtrackpro.android.data.model.EmployeeMonthlyAnalyticsDto
import com.fieldtrackpro.android.data.model.MonthlyVisitPlanDto
import com.fieldtrackpro.android.data.model.MyTargetPlanDto
import com.fieldtrackpro.android.data.model.OutletTargetDto
import com.fieldtrackpro.android.data.model.OutletTargetInputDto
import com.fieldtrackpro.android.data.model.OutletTargetListDto
import com.fieldtrackpro.android.data.model.OutletTargetSavedDto
import com.fieldtrackpro.android.data.model.PlanActualDto
import com.fieldtrackpro.android.data.model.PlanFosDto
import com.fieldtrackpro.android.data.model.PlanTargetDto
import com.fieldtrackpro.android.data.model.PlanTeamDto
import com.fieldtrackpro.android.data.model.PlannedVisitCreateRequest
import com.fieldtrackpro.android.data.model.PlannedVisitDto
import com.fieldtrackpro.android.data.model.SuggestedOutletDto
import com.fieldtrackpro.android.data.model.TargetSummaryDto
import com.fieldtrackpro.android.data.repository.CustomerRepository
import com.fieldtrackpro.android.data.repository.VisitPlanningRepository
import com.fieldtrackpro.android.search.CustomerPortfolioCache
import com.fieldtrackpro.android.ui.screens.planning.addVisitTargetsOf
import com.fieldtrackpro.android.ui.screens.planning.outletRows
import com.fieldtrackpro.android.ui.screens.planning.paceLine
import com.fieldtrackpro.android.ui.viewmodel.MonthlyPlanningViewModel
import com.fieldtrackpro.android.ui.viewmodel.TAB_TARGETS
import com.fieldtrackpro.android.ui.viewmodel.TargetEntry
import com.fieldtrackpro.android.ui.viewmodel.TargetMath
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import retrofit2.Response
import java.math.BigDecimal
import java.util.Calendar

/**
 * Release 3.5: the FOS sets an outlet's target while adding a visit (optional) or from the Targets tab of the monthly
 * plan; the Targets tab also shows his target vs achieved, the split, the last months and his outlets.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class TargetPlanningTest {
    private val dispatcher = StandardTestDispatcher()
    private val target = PlanTargetDto(set = true, salesGoal = "1500000.00", currentCollectionGoal = "600000.00",
        oldOutstandingCollectionGoal = "300000.00", collectionGoal = "900000.00")
    private var viewer = "FOS"
    private var canPlan = true
    private var targetRefusal: String? = null
    private val events = mutableListOf<String>()
    private val savedTargets = mutableListOf<OutletTargetInputDto>()
    private val createdVisits = mutableListOf<PlannedVisitCreateRequest>()
    private var rows = listOf(
        OutletTargetDto(id = "t1", employeeId = "e1", customerId = "c1", outletName = "Gupta Electronics",
            salesTarget = "1000000.00", currentCollectionTarget = "400000.00", oldOutstandingCollectionTarget = "200000.00",
            salesAchieved = "300000.00", salesPct = 30.0, salesRemaining = "700000.00", totalCollectionTarget = "600000.00")
    )

    private fun planOf(month: String): MyTargetPlanDto {
        val past = month < "2026-12"
        return if (viewer == "TEAM_LEADER") MyTargetPlanDto(period = month, viewer = viewer, teams = listOf(
            PlanTeamDto(teamLeaderId = "tl", set = true, salesTarget = "5000000.00", salesAchieved = if (past) "4000000.00" else "100000.00",
                collectionTarget = "3000000.00", fos = listOf(PlanFosDto(employeeId = "e1", employeeName = "Yogesh", target = target)))))
        else MyTargetPlanDto(period = month, viewer = "FOS", canPlanOutlets = canPlan && !past, pastMonth = past,
            me = PlanFosDto(employeeId = "e1", employeeName = "Yogesh", target = target,
                actual = PlanActualDto(salesAchieved = if (past) "1200000.00" else "300000.00", collectionAchieved = "100000.00"),
                salesPct = 20.0, salesRemaining = "1200000.00"))
    }

    private val api: VisitPlanningApi = stub { name, args ->
        when (name) {
            "getMyPlan" -> Response.success(MonthlyVisitPlanDto(id = "p", employeeId = "e1", year = args!![0] as Int, month = args[1] as Int))
            "getMyMonthAnalytics" -> Response.success(EmployeeMonthlyAnalyticsDto(employeeId = "e1", employeeName = "Y", year = 2026, month = 12))
            "getMyTargetSummary" -> Response.success(TargetSummaryDto(period = args!![0] as String))
            "getMyTargetPlan" -> { events += "plan:${args!![0]}"; Response.success(planOf(args[0] as String)) }
            "getMyOutletTargets" -> Response.success(OutletTargetListDto(period = args!![0] as String, canEdit = canPlan, rows = rows))
            "suggestOutlets" -> Response.success(listOf(
                SuggestedOutletDto(customerId = "c1", outletName = "Gupta Electronics", lastMonthSales = "800000.00"),
                SuggestedOutletDto(customerId = "c2", outletName = "Sharma Traders", outletCode = "SGRG2", lastMonthSales = "45000.00"),
                SuggestedOutletDto(customerId = "c3", outletName = "Verma Radio", lastMonthSales = "90000.00")))
            "saveOutletTarget" -> {
                events += "target"
                savedTargets += args!![0] as OutletTargetInputDto
                targetRefusal?.let { msg ->
                    return@stub Response.error<OutletTargetSavedDto>(422,
                        """{"error":{"code":"EXCEEDS_ASSIGNED_TARGET","message":"$msg"}}""".toResponseBody("application/json".toMediaTypeOrNull()))
                }
                Response.success(OutletTargetSavedDto(id = "new"))
            }
            "deleteOutletTarget" -> { events += "delete:${args!![0]}"; Response.success(Unit) }
            "createPlannedVisit" -> {
                events += "visit"
                val req = args!![0] as PlannedVisitCreateRequest
                createdVisits += req
                Response.success(PlannedVisitDto(id = "v9", monthlyPlanId = "p", employeeId = "e1", customerId = req.customerId,
                    plannedDate = req.plannedDate, status = "PLANNED", customerName = "Outlet"))
            }
            else -> throw IllegalStateException(name)
        }
    }

    private fun vm() = MonthlyPlanningViewModel(
        tokenManager = null,
        customPlanningRepository = VisitPlanningRepository(api),
        customCustomerRepository = CustomerRepository(FakeCustomerApi(listOf(cust("c1", "Gupta Electronics"))).api),
        currentUserId = { "u1" }, isSignedIn = { true }
    )

    @Before fun setUp() { Dispatchers.setMain(dispatcher); CustomerPortfolioCache.clear() }
    @After fun tearDown() = Dispatchers.resetMain()

    private fun kotlinx.coroutines.test.TestScope.loaded(): MonthlyPlanningViewModel {
        val v = vm()
        v.loadMonthlyPlan(2026, 12); advanceUntilIdle()
        events.clear()
        return v
    }

    // ---- math -----------------------------------------------------------------------------------------------

    @Test fun leftKeepsFieldsSeparateAndReplacesTheOutletsOwnSavedTarget() {
        // c1 already has 10 L / 4 L / 2 L. Changing c1 to 15 L sales uses the whole sales target, not 25 L.
        val left = TargetMath.leftWith(target, rows, "c1", TargetEntry(sales = "1500000", current = "600000", old = "300000.50"))
        assertEquals(0, left.sales.signum())
        assertEquals(0, left.current.signum())
        assertTrue(left.old.signum() < 0 && left.over)                      // 50 paise over on old outstanding only
        // A new outlet with 5 L sales on top of c1's 10 L: 0 left.
        assertEquals(0, TargetMath.leftWith(target, rows, "c2", TargetEntry(sales = "500000")).sales.signum())
        assertEquals("123.45", TargetMath.sanitize("1a2,3.4.5x6"))
        assertEquals("", TargetMath.plain("0.00"))                          // an empty box, not "0"
        assertEquals("25000", TargetMath.plain("25000.00"))
        assertEquals("₹25 L", TargetMath.compact("2500000"))
        assertEquals("₹1.5 Cr", TargetMath.compact("15000000"))
        assertEquals("₹45K", TargetMath.compact("45000"))
        assertTrue(TargetEntry(" ", "0", "0.00").isZero)
        assertFalse(TargetMath.changed(rows[0], TargetMath.entryOf(rows[0])))
        assertEquals(Pair(2026, 12), TargetMath.monthOf("2026-12-05"))
    }

    @Test fun paceLineOnlyForTheRunningMonth() {
        val now = Calendar.getInstance().apply { set(2026, Calendar.DECEMBER, 22) }       // 10 days left incl. today
        assertEquals("₹1,20,000 a day to reach your sales target (10 days left)", paceLine(2026, 12, "1200000", now))
        assertNull(paceLine(2026, 11, "1200000", now))
        assertEquals("Sales target reached this month.", paceLine(2026, 12, "0", now))
    }

    // ---- add visit with an optional target ------------------------------------------------------------------

    @Test fun addVisitSavesTheTargetFirstThenTheVisit() = runTest(dispatcher) {
        val v = loaded()
        v.createPlannedVisit("c2", "2026-12-10", target = TargetEntry(sales = "300000", current = "100000", old = "")); advanceUntilIdle()
        assertEquals(listOf("target", "visit"), events.filter { it == "target" || it == "visit" })
        val t = savedTargets.single()
        assertEquals(listOf("2026-12", "e1", "c2", "300000", "100000", "0"),
            listOf(t.month, t.employeeId, t.customerId, t.salesTarget, t.currentCollectionTarget, t.oldOutstandingCollectionTarget))
        assertTrue(v.uiState.value.successMessage!!.endsWith("· target saved"))
    }

    @Test fun emptyTargetBoxesAddOnlyTheVisit() = runTest(dispatcher) {
        val v = loaded()
        v.createPlannedVisit("c2", "2026-12-10", target = TargetEntry()); advanceUntilIdle()
        assertTrue(savedTargets.isEmpty())
        assertEquals("c2", createdVisits.single().customerId)
        // An unchanged saved target is not re-sent either.
        v.createPlannedVisit("c1", "2026-12-11", target = TargetMath.entryOf(rows[0])); advanceUntilIdle()
        assertTrue(savedTargets.isEmpty())
        assertEquals(2, createdVisits.size)
    }

    @Test fun overTheMonthlyTargetNothingIsSent() = runTest(dispatcher) {
        val v = loaded()
        v.createPlannedVisit("c2", "2026-12-10", target = TargetEntry(sales = "600000")); advanceUntilIdle()   // 10 L + 6 L > 15 L
        assertTrue(savedTargets.isEmpty() && createdVisits.isEmpty())
        assertTrue(v.uiState.value.errorMessage!!.contains("over on sales by ₹1,00,000"))
    }

    @Test fun serverRefusalKeepsTheVisitUncreatedAndShowsItsMessage() = runTest(dispatcher) {
        targetRefusal = "Outlet sales target would exceed the FOS's assigned monthly target"
        val v = loaded()
        var result: Boolean? = null
        v.createPlannedVisit("c2", "2026-12-10", target = TargetEntry(sales = "100000")) { ok, _ -> result = ok }; advanceUntilIdle()
        assertEquals(false, result)
        assertTrue(createdVisits.isEmpty())
        assertEquals(targetRefusal, v.uiState.value.errorMessage)
    }

    @Test fun visitInAnotherMonthIgnoresTheTargetBoxes() = runTest(dispatcher) {
        val v = loaded()
        v.createPlannedVisit("c2", "2027-01-04", target = TargetEntry(sales = "100000")); advanceUntilIdle()
        assertTrue(savedTargets.isEmpty())
        assertEquals(1, createdVisits.size)
    }

    // ---- Targets tab ----------------------------------------------------------------------------------------

    @Test fun targetsTabLoadsHistoryAndOutletsAndSavesOneOutlet() = runTest(dispatcher) {
        val v = loaded()
        v.setTab(TAB_TARGETS); advanceUntilIdle()
        val s = v.uiState.value
        assertEquals(listOf(9, 10, 11, 12), s.history.map { it.month })
        assertEquals(80, s.history[0].salesPct)                           // 12 L of 15 L in a past month
        assertTrue(events.containsAll(listOf("plan:2026-09", "plan:2026-10", "plan:2026-11")))
        // Saved targets first, then the other outlets by last month's sales.
        assertEquals(listOf("c1", "c3", "c2"), outletRows(s).map { it.customerId })
        assertEquals(BigDecimal("500000.00"), s.planLeft!!.sales)
        events.clear()
        v.saveOutletTarget("c3", "Verma Radio", TargetEntry(sales = "200000")); advanceUntilIdle()
        assertEquals("c3", savedTargets.single().customerId)
        assertEquals("Target saved for Verma Radio", v.uiState.value.successMessage)
        v.removeOutletTarget(rows[0]); advanceUntilIdle()
        assertTrue("delete:t1" in events)
    }

    @Test fun pastMonthAndTeamLeaderAreReadOnly() = runTest(dispatcher) {
        canPlan = false
        val v = loaded()
        assertFalse(v.uiState.value.canEditTargets)
        assertTrue(v.uiState.value.targetsReadOnlyReason!!.isNotBlank())
        v.saveOutletTarget("c2", "Sharma Traders", TargetEntry(sales = "1")); advanceUntilIdle()
        assertTrue(savedTargets.isEmpty())
        assertEquals(false, addVisitTargetsOf(v.uiState.value)!!.canEdit)

        viewer = "TEAM_LEADER"; canPlan = true
        val tl = loaded()
        assertTrue(tl.uiState.value.isTeamLeader)
        assertNull(addVisitTargetsOf(tl.uiState.value))                   // no target boxes in his Add visit
        tl.setTab(TAB_TARGETS); advanceUntilIdle()
        assertEquals(80, tl.uiState.value.history[0].salesPct)            // team: 40 L of 50 L
    }
}
