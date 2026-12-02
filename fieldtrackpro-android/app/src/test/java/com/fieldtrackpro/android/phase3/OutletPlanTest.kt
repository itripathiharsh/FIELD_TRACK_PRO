package com.fieldtrackpro.android.phase3

import com.fieldtrackpro.android.data.api.VisitPlanningApi
import com.fieldtrackpro.android.data.model.MyTargetPlanDto
import com.fieldtrackpro.android.data.model.OutletTargetBulkRequest
import com.fieldtrackpro.android.data.model.OutletTargetBulkResponse
import com.fieldtrackpro.android.data.model.OutletTargetDto
import com.fieldtrackpro.android.data.model.OutletTargetListDto
import com.fieldtrackpro.android.data.model.PlanFosDto
import com.fieldtrackpro.android.data.model.PlanTargetDto
import com.fieldtrackpro.android.data.model.SuggestedOutletDto
import com.fieldtrackpro.android.data.repository.VisitPlanningRepository
import com.fieldtrackpro.android.ui.viewmodel.OutletDraft
import com.fieldtrackpro.android.ui.viewmodel.OutletPlanMath
import com.fieldtrackpro.android.ui.viewmodel.OutletPlanViewModel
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

/** Release 3.5: the FOS splits his own target across his outlets on the phone. */
@OptIn(ExperimentalCoroutinesApi::class)
class OutletPlanTest {
    private val dispatcher = StandardTestDispatcher()
    private val target = PlanTargetDto(set = true, salesGoal = "2500000.00", currentCollectionGoal = "1000000.00",
        oldOutstandingCollectionGoal = "500000.00", collectionGoal = "1500000.00")
    private var canPlan = true
    private var targetSet = true
    private var saveCode: Int? = null
    private val saved = mutableListOf<OutletTargetBulkRequest>()
    private val deleted = mutableListOf<String>()
    private var rows = listOf(
        OutletTargetDto(id = "t1", employeeId = "e1", customerId = "c1", outletName = "Gupta Electronics",
            salesTarget = "1000000.00", currentCollectionTarget = "400000.00", oldOutstandingCollectionTarget = "200000.00",
            salesAchieved = "300000.00", salesPct = 30.0, salesRemaining = "700000.00")
    )

    private val api: VisitPlanningApi = stub { name, args ->
        when (name) {
            "getMyTargetPlan" -> Response.success(MyTargetPlanDto(period = args!![0] as String, canPlanOutlets = canPlan,
                me = PlanFosDto(employeeId = "e1", employeeName = "Rahul", target = if (targetSet) target else PlanTargetDto())))
            "getMyOutletTargets" -> Response.success(OutletTargetListDto(period = args!![0] as String, canEdit = canPlan, rows = rows))
            "suggestOutlets" -> Response.success(listOf(
                SuggestedOutletDto(customerId = "c1", outletName = "Gupta Electronics", lastMonthSales = "1"),
                SuggestedOutletDto(customerId = "c2", outletName = "Sharma Traders", outletCode = "SGRG2", lastMonthSales = "45000.00")))
            "saveOutletTargets" -> {
                saved += args!![0] as OutletTargetBulkRequest
                saveCode?.let { code ->
                    return@stub Response.error<OutletTargetBulkResponse>(code,
                        """{"error":{"code":"EXCEEDS_ASSIGNED_TARGET","message":"Outlet sales target would exceed the FOS's assigned monthly target"}}"""
                            .toResponseBody("application/json".toMediaTypeOrNull()))
                }
                Response.success(OutletTargetBulkResponse(saved = (args[0] as OutletTargetBulkRequest).targets.size))
            }
            "deleteOutletTarget" -> { deleted += args!![0] as String; Response.success(Unit) }
            else -> throw IllegalStateException(name)
        }
    }

    private fun vm() = OutletPlanViewModel(customRepository = VisitPlanningRepository(api))

    @Before fun setUp() = Dispatchers.setMain(dispatcher)
    @After fun tearDown() = Dispatchers.resetMain()

    @Test fun mathKeepsSalesCurrentAndOldSeparate() {
        val left = OutletPlanMath.left(target, listOf(
            OutletDraft("a", "A", sales = "1000000", current = "400000", old = "200000"),
            OutletDraft("b", "B", sales = "1500000", current = "600000", old = "300000.50")))
        assertEquals(BigDecimal.ZERO.compareTo(left.sales), 0)
        assertEquals(BigDecimal.ZERO.compareTo(left.current), 0)
        assertTrue(left.old.signum() < 0 && left.over)                    // 50 paise over on old outstanding only
        assertEquals("123.45", OutletPlanMath.sanitize("1a2,3.4.5x6"))   // digits, one dot, two decimals
        assertEquals("25000", OutletPlanMath.plain("25000.00"))
    }

    @Test fun loadsTargetAndSavedOutletsThenStillToPlanFollowsTyping() = runTest(dispatcher) {
        val v = vm()
        v.load(2026, 12); advanceUntilIdle()
        val s = v.uiState.value
        assertTrue(s.canEdit)
        assertEquals(1, s.rows.size)
        assertEquals(0, BigDecimal("1500000").compareTo(s.left!!.sales))  // 25 L - 10 L planned
        assertFalse(s.hasChanges)
        v.edit("c1", "sales", "2500000")
        assertTrue(v.uiState.value.left!!.sales.signum() == 0 && v.uiState.value.hasChanges)
        v.edit("c1", "sales", "2600000")
        assertTrue(v.uiState.value.left!!.over)
        v.save(); advanceUntilIdle()                                      // over the target: never sent
        assertTrue(saved.isEmpty())
        assertTrue(v.uiState.value.errorMessage!!.contains("more than your target"))
    }

    @Test fun addMyOutletsAddsOnlyNewOnesWithLastMonthHint_andSaveSendsOwnPlan() = runTest(dispatcher) {
        val v = vm()
        v.load(2026, 12); advanceUntilIdle()
        v.addAssignedOutlets(); advanceUntilIdle()
        val rows = v.uiState.value.rows
        assertEquals(listOf("c1", "c2"), rows.map { it.customerId })
        assertEquals("Last month ₹45,000", rows[1].hint)
        v.edit("c2", "sales", "1500000"); v.edit("c2", "current", "600000"); v.edit("c2", "old", "300000")
        assertTrue(v.uiState.value.left!!.done)
        v.save(); advanceUntilIdle()
        val body = saved.single().targets
        assertEquals(setOf("c1", "c2"), body.map { it.customerId }.toSet())
        assertTrue(body.all { it.employeeId == "e1" && it.month == "2026-12" })
        assertEquals("1500000", body.first { it.customerId == "c2" }.salesTarget)
    }

    @Test fun serverRefusalShowsItsOwnMessage_andSavedLineIsDeletedOnServer() = runTest(dispatcher) {
        saveCode = 422
        val v = vm()
        v.load(2026, 12); advanceUntilIdle()
        v.edit("c1", "sales", "900000")
        v.save(); advanceUntilIdle()
        assertEquals("Outlet sales target would exceed the FOS's assigned monthly target", v.uiState.value.errorMessage)
        v.remove(v.uiState.value.rows.first()); advanceUntilIdle()
        assertEquals(listOf("t1"), deleted)
    }

    @Test fun readOnlyWithoutTargetOrInAPastMonth() = runTest(dispatcher) {
        targetSet = false
        val v = vm()
        v.load(2026, 12); advanceUntilIdle()
        assertFalse(v.uiState.value.canEdit)
        assertTrue(v.uiState.value.readOnlyReason!!.contains("not assigned your target"))
        targetSet = true; canPlan = false
        v.load(2026, 10); advanceUntilIdle()
        assertFalse(v.uiState.value.canEdit)
        assertNull(v.uiState.value.left?.takeIf { it.over })
        v.save(); advanceUntilIdle()
        assertTrue(saved.isEmpty())
    }

    @Test fun monthlyPlanSuggestsOutletsWithMostLeftAndNoPlannedVisit() {
        fun t(id: String, left: String) = OutletTargetDto(id = "t$id", employeeId = "e1", customerId = id, outletName = "Outlet $id",
            salesTarget = "100000.00", salesRemaining = left)
        val visits = listOf(com.fieldtrackpro.android.data.model.PlannedVisitDto(id = "v1", monthlyPlanId = "p", employeeId = "e1",
            customerId = "a", plannedDate = "2026-12-10", status = "PLANNED"))
        val ui = com.fieldtrackpro.android.ui.viewmodel.MonthlyPlanUiState(
            plan = com.fieldtrackpro.android.data.model.MonthlyVisitPlanDto(id = "p", employeeId = "e1", year = 2026, month = 12, plannedVisits = visits),
            outletTargets = listOf(t("a", "90000.00"), t("b", "20000.00"), t("c", "60000.00"), t("d", "0.00")).associateBy { it.customerId })
        // "a" already has a planned visit, "d" reached its target
        assertEquals(listOf("c", "b"), ui.outletsToVisit.map { it.customerId })
        assertEquals("Target ₹1,00,000 · left ₹60,000",
            com.fieldtrackpro.android.ui.screens.planning.outletTargetLine(t("c", "60000.00")))
        assertEquals("Target ₹1,00,000 · target reached",
            com.fieldtrackpro.android.ui.screens.planning.outletTargetLine(t("d", "0.00")))
    }
}
