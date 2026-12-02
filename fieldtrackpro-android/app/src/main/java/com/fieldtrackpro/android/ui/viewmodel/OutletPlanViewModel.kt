package com.fieldtrackpro.android.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.MyTargetPlanDto
import com.fieldtrackpro.android.data.model.OutletTargetDto
import com.fieldtrackpro.android.data.model.OutletTargetInputDto
import com.fieldtrackpro.android.data.model.PlanTargetDto
import com.fieldtrackpro.android.data.remote.ApiClient
import com.fieldtrackpro.android.data.repository.Resource
import com.fieldtrackpro.android.data.repository.VisitPlanningRepository
import com.fieldtrackpro.android.utils.MoneyFormat
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.math.BigDecimal
import java.util.Locale

/**
 * Release 3.5: the field officer splits HIS OWN monthly target (set by his Team Leader / the admin) across his
 * outlets. Same rules as the web page; the server enforces them (own outlets, total <= target, past or closed
 * month read-only) and its message is shown as-is when it refuses.
 */

/** One outlet line being edited. Amounts are the text typed (digits and one dot). */
data class OutletDraft(
    val customerId: String,
    val outletName: String,
    val outletCode: String? = null,
    val sales: String = "0",
    val current: String = "0",
    val old: String = "0",
    /** Saved target id (null = new line, not yet saved). */
    val targetId: String? = null,
    /** Planning hint, e.g. "Last month ₹45,000". */
    val hint: String? = null,
    /** Achievement of a saved line (from Tally). */
    val salesAchieved: String? = null,
    val salesPct: Double? = null,
    val collectionAchieved: String? = null
)

data class PlanLeft(val sales: BigDecimal, val current: BigDecimal, val old: BigDecimal) {
    val over: Boolean get() = sales.signum() < 0 || current.signum() < 0 || old.signum() < 0
    val done: Boolean get() = sales.signum() == 0 && current.signum() == 0 && old.signum() == 0
}

object OutletPlanMath {
    fun amount(text: String?): BigDecimal = MoneyFormat.parse(text)?.takeIf { it.signum() >= 0 } ?: BigDecimal.ZERO

    /** Keeps digits and one dot, at most two decimals (what a rupee amount can be). */
    fun sanitize(input: String): String {
        val cleaned = input.filter { it.isDigit() || it == '.' }
        val dot = cleaned.indexOf('.')
        val noExtraDots = if (dot < 0) cleaned else cleaned.substring(0, dot + 1) + cleaned.substring(dot + 1).replace(".", "")
        val d = noExtraDots.indexOf('.')
        return (if (d >= 0 && noExtraDots.length > d + 3) noExtraDots.substring(0, d + 3) else noExtraDots).take(14)
    }

    /** Target minus what is typed, per field (negative = over the target). */
    fun left(target: PlanTargetDto, rows: List<OutletDraft>): PlanLeft = PlanLeft(
        sales = amount(target.salesGoal) - rows.sumOf { amount(it.sales) },
        current = amount(target.currentCollectionGoal) - rows.sumOf { amount(it.current) },
        old = amount(target.oldOutstandingCollectionGoal) - rows.sumOf { amount(it.old) },
    )

    /** Lines to send: every saved line (so a lowered amount is saved) and every new line with an amount. */
    fun toSave(rows: List<OutletDraft>): List<OutletDraft> = rows.filter {
        it.targetId != null || amount(it.sales).signum() > 0 || amount(it.current).signum() > 0 || amount(it.old).signum() > 0
    }

    fun fromTarget(t: OutletTargetDto): OutletDraft = OutletDraft(
        customerId = t.customerId, outletName = t.outletName ?: "Outlet", outletCode = t.outletCode,
        sales = plain(t.salesTarget), current = plain(t.currentCollectionTarget), old = plain(t.oldOutstandingCollectionTarget),
        targetId = t.id, salesAchieved = t.salesAchieved, salesPct = t.salesPct, collectionAchieved = t.collectionAchieved,
    )

    /** "25000.00" -> "25000" for editing. */
    fun plain(v: String): String = amount(v).stripTrailingZeros().let { if (it.scale() < 0) it.setScale(0) else it }.toPlainString()

    fun ym(year: Int, month: Int) = String.format(Locale.US, "%04d-%02d", year, month)
}

data class OutletPlanUiState(
    val year: Int = 0,
    val month: Int = 0,
    val isLoading: Boolean = false,
    val loadError: String? = null,
    val plan: MyTargetPlanDto? = null,
    val rows: List<OutletDraft> = emptyList(),
    /** Saved state, to know whether anything changed. */
    val savedRows: List<OutletDraft> = emptyList(),
    val isSaving: Boolean = false,
    val isAddingOutlets: Boolean = false,
    val errorMessage: String? = null,
    val successMessage: String? = null,
) {
    val target: PlanTargetDto? get() = plan?.me?.target?.takeIf { it.set }
    val canEdit: Boolean get() = plan?.canPlanOutlets == true && target != null
    val left: PlanLeft? get() = target?.let { OutletPlanMath.left(it, rows) }
    val hasChanges: Boolean get() = rows != savedRows
    val readOnlyReason: String?
        get() = when {
            plan == null -> null
            target == null -> "Your Team Leader has not assigned your target for this month yet."
            plan.locked -> "This month is closed: targets are locked."
            plan.pastMonth -> "This month is over: only an admin can change it."
            !plan.canPlanOutlets -> "You cannot change this plan."
            else -> null
        }
}

class OutletPlanViewModel(
    tokenManager: TokenManager? = null,
    customRepository: VisitPlanningRepository? = null,
) : ViewModel() {

    private val repository: VisitPlanningRepository = customRepository ?: VisitPlanningRepository(
        ApiClient.createVisitPlanningApi(tokenManager ?: throw IllegalArgumentException("TokenManager must not be null"))
    )

    private val _ui = MutableStateFlow(OutletPlanUiState())
    val uiState: StateFlow<OutletPlanUiState> = _ui.asStateFlow()
    private var loadJob: Job? = null

    fun load(year: Int, month: Int) {
        loadJob?.cancel()
        _ui.update { it.copy(year = year, month = month, isLoading = true, loadError = null, errorMessage = null) }
        loadJob = viewModelScope.launch {
            val planD = async { repository.getMyTargetPlan(year, month) }
            val rowsD = async { repository.getMyOutletTargets(year, month) }
            val plan = planD.await()
            val rows = rowsD.await()
            when {
                plan is Resource.Error -> _ui.update { it.copy(isLoading = false, loadError = plan.message) }
                rows is Resource.Error -> _ui.update { it.copy(isLoading = false, loadError = rows.message) }
                plan is Resource.Success && rows is Resource.Success -> {
                    val drafts = rows.data.rows.map(OutletPlanMath::fromTarget).sortedBy { it.outletName }
                    _ui.update { it.copy(isLoading = false, plan = plan.data, rows = drafts, savedRows = drafts) }
                }
                else -> _ui.update { it.copy(isLoading = false) }
            }
        }
    }

    /** Adds the FOS's assigned outlets that are not in the plan yet, with last month's sales as a hint. */
    fun addAssignedOutlets() {
        val s = _ui.value
        val me = s.plan?.me ?: return
        if (s.isAddingOutlets) return
        _ui.update { it.copy(isAddingOutlets = true, errorMessage = null) }
        viewModelScope.launch {
            when (val r = repository.suggestOutlets(me.employeeId, s.year, s.month)) {
                is Resource.Success -> _ui.update { st ->
                    val have = st.rows.map { it.customerId }.toSet()
                    val added = r.data.filter { it.customerId !in have }.map {
                        OutletDraft(customerId = it.customerId, outletName = it.outletName, outletCode = it.outletCode,
                            hint = "Last month " + MoneyFormat.inr(OutletPlanMath.amount(it.lastMonthSales)))
                    }
                    st.copy(isAddingOutlets = false, rows = st.rows + added,
                        successMessage = if (added.isEmpty()) "All your outlets are already in the plan." else "${added.size} outlet${if (added.size == 1) "" else "s"} added.")
                }
                is Resource.Error -> _ui.update { it.copy(isAddingOutlets = false, errorMessage = r.message) }
                else -> _ui.update { it.copy(isAddingOutlets = false) }
            }
        }
    }

    fun edit(customerId: String, field: String, value: String) {
        val v = OutletPlanMath.sanitize(value)
        _ui.update { st ->
            st.copy(rows = st.rows.map {
                if (it.customerId != customerId) it else when (field) {
                    "sales" -> it.copy(sales = v)
                    "current" -> it.copy(current = v)
                    else -> it.copy(old = v)
                }
            })
        }
    }

    /** A new line is just dropped; a saved line is deleted on the server (the screen asks first). */
    fun remove(row: OutletDraft) {
        if (row.targetId == null) {
            _ui.update { st -> st.copy(rows = st.rows.filterNot { it.customerId == row.customerId }) }
            return
        }
        _ui.update { it.copy(isSaving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val r = repository.deleteOutletTarget(row.targetId)) {
                is Resource.Success -> { _ui.update { it.copy(isSaving = false, successMessage = "${row.outletName} removed from your plan.") }; reload() }
                is Resource.Error -> _ui.update { it.copy(isSaving = false, errorMessage = r.message) }
                else -> _ui.update { it.copy(isSaving = false) }
            }
        }
    }

    fun save() {
        val s = _ui.value
        val me = s.plan?.me ?: return
        if (s.isSaving || !s.canEdit) return
        if (s.left?.over == true) {
            _ui.update { it.copy(errorMessage = "Your outlet targets add up to more than your target. Lower them before saving.") }
            return
        }
        val month = OutletPlanMath.ym(s.year, s.month)
        val body = OutletPlanMath.toSave(s.rows).map {
            OutletTargetInputDto(month = month, employeeId = me.employeeId, customerId = it.customerId,
                salesTarget = OutletPlanMath.amount(it.sales).toPlainString(),
                currentCollectionTarget = OutletPlanMath.amount(it.current).toPlainString(),
                oldOutstandingCollectionTarget = OutletPlanMath.amount(it.old).toPlainString())
        }
        if (body.isEmpty()) {
            _ui.update { it.copy(errorMessage = "Type an amount for at least one outlet.") }
            return
        }
        _ui.update { it.copy(isSaving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val r = repository.saveOutletTargets(body)) {
                is Resource.Success -> { _ui.update { it.copy(isSaving = false, successMessage = "Your outlet plan is saved.") }; reload() }
                is Resource.Error -> _ui.update { it.copy(isSaving = false, errorMessage = r.message) }
                else -> _ui.update { it.copy(isSaving = false) }
            }
        }
    }

    fun reload() = _ui.value.let { load(it.year, it.month) }

    fun clearMessages() = _ui.update { it.copy(errorMessage = null, successMessage = null) }
}
