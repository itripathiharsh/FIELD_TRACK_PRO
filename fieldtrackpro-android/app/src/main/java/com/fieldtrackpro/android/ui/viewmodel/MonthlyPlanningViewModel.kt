package com.fieldtrackpro.android.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.fieldtrackpro.android.data.local.TokenManager
import com.fieldtrackpro.android.data.model.EmployeeMonthlyAnalyticsDto
import com.fieldtrackpro.android.data.model.MonthlyVisitPlanDto
import com.fieldtrackpro.android.data.model.PlannedVisitCreateRequest
import com.fieldtrackpro.android.data.model.PlannedVisitDto
import com.fieldtrackpro.android.data.model.PlannedVisitUpdateRequest
import com.fieldtrackpro.android.data.remote.ApiClient
import com.fieldtrackpro.android.data.repository.CustomerRepository
import com.fieldtrackpro.android.data.repository.Resource
import com.fieldtrackpro.android.data.repository.VisitPlanningRepository
import com.fieldtrackpro.android.search.CustomerPortfolioCache
import com.fieldtrackpro.android.search.CustomerSearchController
import com.fieldtrackpro.android.search.CustomerSources
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.Calendar
import java.util.Locale

/** Why the plan could not be loaded: drives a specific message and recovery action (never fake zeros). */
enum class PlanLoadError { UNAUTHORIZED, FORBIDDEN, NETWORK, SERVER }

data class MonthlyPlanUiState(
    val year: Int = Calendar.getInstance().get(Calendar.YEAR),
    val month: Int = Calendar.getInstance().get(Calendar.MONTH) + 1,
    val isLoading: Boolean = false,
    val isSaving: Boolean = false,
    val plan: MonthlyVisitPlanDto? = null,
    val analytics: EmployeeMonthlyAnalyticsDto? = null,
    /** Release 3.5: own Target vs Achievement for [year]/[month] (null = none set / not loaded). */
    val targets: com.fieldtrackpro.android.data.model.TargetSummaryDto? = null,
    /** Release 3.5: own outlet targets of the month, by outlet id (hints while planning visits). */
    val outletTargets: Map<String, com.fieldtrackpro.android.data.model.OutletTargetDto> = emptyMap(),
    /** Release 3.5: own target and what is still to split across outlets. */
    val myTargetPlan: com.fieldtrackpro.android.data.model.MyTargetPlanDto? = null,
    val selectedFilter: String = "ALL", // ALL, PLANNED, COMPLETED
    val calendarView: Boolean = false,
    val selectedDate: String? = null,
    /** Load failure of the plan for [year]/[month]. When set, metrics are NOT shown. */
    val loadError: PlanLoadError? = null,
    val loadErrorMessage: String? = null,
    /** Failure of an action (add / edit / reschedule / cancel); the plan stays visible. */
    val errorMessage: String? = null,
    val successMessage: String? = null,
    /** User id the current plan belongs to (a different signed-in user must never see it). */
    val loadedForUserId: String? = null,
    /** Release 3.5: "VISITS" or "TARGETS" (the target dashboard of the month). */
    val tab: String = TAB_VISITS,
    /** Target vs achieved of the 3 months before [year]/[month] and this one, oldest first. */
    val history: List<TargetMonthPoint> = emptyList(),
    val historyLoading: Boolean = false,
    /** The FOS's assigned outlets with last month's sales (searchable in the Targets tab). */
    val myOutlets: List<com.fieldtrackpro.android.data.model.SuggestedOutletDto> = emptyList(),
    val myOutletsLoading: Boolean = false,
    /** Saving / removing one outlet target from the Targets tab. */
    val targetSaving: Boolean = false
) {
    /** The FOS's own monthly target when one is set (null for a Team Leader or when not assigned yet). */
    val myTarget: com.fieldtrackpro.android.data.model.PlanTargetDto?
        get() = myTargetPlan?.me?.target?.takeIf { it.set }

    /** He may set outlet targets for this month (own target set, month open, not in the past). */
    val canEditTargets: Boolean get() = myTargetPlan?.canPlanOutlets == true && myTarget != null

    val isTeamLeader: Boolean get() = myTargetPlan?.viewer == "TEAM_LEADER"

    /** What is still to split across outlets with the saved outlet targets. */
    val planLeft: PlanLeft? get() = myTarget?.let { TargetMath.leftWith(it, outletTargets.values, null, null) }

    /** Last month's sales by outlet id (planning hint). */
    val lastMonthSales: Map<String, String> get() = myOutlets.associate { it.customerId to it.lastMonthSales }

    /** Why outlet targets cannot be changed (null = they can). */
    val targetsReadOnlyReason: String?
        get() = when {
            myTargetPlan == null -> null
            isTeamLeader -> "Your field officers set their own outlet targets."
            myTarget == null -> "Your Team Leader has not assigned your target for this month yet."
            myTargetPlan.locked -> "This month is closed: targets are locked."
            myTargetPlan.pastMonth -> "This month is over: only an admin can change it."
            !myTargetPlan.canPlanOutlets -> "You cannot change targets for this month."
            else -> null
        }

    val visibleVisits: List<PlannedVisitDto>
        get() = (plan?.plannedVisits ?: emptyList()).filter { it.status != "CANCELLED" }

    val filteredVisits: List<PlannedVisitDto>
        get() = visibleVisits.filter { visit ->
            when (selectedFilter) {
                "PLANNED" -> visit.status == "PLANNED"
                "COMPLETED" -> visit.status == "COMPLETED"
                else -> true
            }
        }

    /** Outlets with a target and something left to sell, without an upcoming planned visit this month (most left first). */
    val outletsToVisit: List<com.fieldtrackpro.android.data.model.OutletTargetDto>
        get() {
            val planned = visibleVisits.filter { it.status == "PLANNED" }.map { it.customerId }.toSet()
            return outletTargets.values
                .filter { it.customerId !in planned && (it.salesRemaining.toBigDecimalOrNull()?.signum() ?: 0) > 0 }
                .sortedByDescending { it.salesRemaining.toBigDecimalOrNull() ?: java.math.BigDecimal.ZERO }
                .take(5)
        }

    /** Metrics are only meaningful when the plan for this month actually loaded. */
    val hasLoadedPlan: Boolean
        get() = plan != null && loadError == null && plan.year == year && plan.month == month
}

/** Monthly numbers derived from the loaded plan (and analytics when available). Pure; unit tested. */
const val TAB_VISITS = "VISITS"
const val TAB_TARGETS = "TARGETS"

data class PlanSummary(val planned: Int, val completed: Int, val remaining: Int, val activeDays: Int, val completionPercent: Int)

fun summarize(plan: MonthlyVisitPlanDto, analytics: EmployeeMonthlyAnalyticsDto?): PlanSummary {
    val visits = plan.plannedVisits.filter { it.status != "CANCELLED" }
    val planned = visits.size
    val completed = visits.count { it.status == "COMPLETED" }
    val remaining = visits.count { it.status == "PLANNED" }
    val activeDays = if (plan.activeDaysCount > 0) plan.activeDaysCount else visits.map { it.plannedDate }.distinct().size
    val pct = if (planned == 0) 0 else Math.round(completed * 100.0 / planned).toInt()
    return PlanSummary(planned, completed, remaining, activeDays, pct)
}

class MonthlyPlanningViewModel(
    private val tokenManager: TokenManager? = null,
    customPlanningRepository: VisitPlanningRepository? = null,
    customCustomerRepository: CustomerRepository? = null,
    private val currentUserId: () -> String? = { tokenManager?.getUserId() },
    private val isSignedIn: () -> Boolean = { tokenManager?.isLoggedIn() == true }
) : ViewModel() {

    private val planningRepository: VisitPlanningRepository = customPlanningRepository ?: VisitPlanningRepository(
        ApiClient.createVisitPlanningApi(tokenManager ?: throw IllegalArgumentException("TokenManager must not be null"))
    )

    private val customerRepository: CustomerRepository = customCustomerRepository ?: CustomerRepository(
        ApiClient.createCustomerApi(tokenManager ?: throw IllegalArgumentException("TokenManager must not be null"))
    )

    private val _uiState = MutableStateFlow(MonthlyPlanUiState())
    val uiState: StateFlow<MonthlyPlanUiState> = _uiState.asStateFlow()

    /** Ranked customer search shared with the Off-Beat picker (portfolio + directory, stale-safe). */
    val customerSearch = CustomerSearchController(
        scope = viewModelScope,
        currentUserId = currentUserId,
        loadPortfolio = { CustomerSources.loadPortfolio(customerRepository) },
        searchDirectory = { q -> CustomerSources.searchDirectory(customerRepository, q) }
    )

    private var loadJob: Job? = null

    // NOTE: no init{} network call. This ViewModel is created by MainActivity when the navigation graph is first
    // composed - on the splash/login screen, BEFORE sign-in. It used to load the plan and the customer list right
    // there: those requests carried no bearer token, the backend answered 401, TokenAuthenticator (correctly) does
    // not try to refresh a request that never had a session, and the screen kept "Failed to load monthly plan (401)"
    // with zero counts and an empty customer list. Loading now starts when a signed-in user opens the screen.

    /** Called every time the Monthly Plan screen is shown. */
    fun onScreenOpened() {
        if (!isSignedIn()) {
            _uiState.update {
                it.copy(plan = null, analytics = null, loadError = PlanLoadError.UNAUTHORIZED,
                    loadErrorMessage = "Your session has ended. Sign in again to see your plan.")
            }
            return
        }
        val s = _uiState.value
        if (s.loadedForUserId != null && s.loadedForUserId != currentUserId()) resetState()
        val now = _uiState.value
        if (now.loadedForUserId != currentUserId() || !now.hasLoadedPlan) loadMonthlyPlan()
        else refreshTargets()          // e.g. back from "Split my target": show the new outlet plan
        customerSearch.start()
    }

    private fun getDefaultDateForMonth(year: Int, month: Int): String {
        val todayCal = Calendar.getInstance()
        val currentYear = todayCal.get(Calendar.YEAR)
        val currentMonth = todayCal.get(Calendar.MONTH) + 1
        return if (year == currentYear && month == currentMonth) {
            String.format(Locale.US, "%04d-%02d-%02d", year, month, todayCal.get(Calendar.DAY_OF_MONTH))
        } else {
            String.format(Locale.US, "%04d-%02d-%02d", year, month, 1)
        }
    }

    fun loadMonthlyPlan(year: Int = _uiState.value.year, month: Int = _uiState.value.month) {
        loadJob?.cancel()
        _uiState.update {
            val sameMonth = it.plan?.year == year && it.plan.month == month
            it.copy(
                isLoading = true, loadError = null, loadErrorMessage = null, year = year, month = month,
                // Never show another month's plan (or its numbers) while this one loads or after it fails.
                plan = if (sameMonth) it.plan else null,
                analytics = if (sameMonth) it.analytics else null,
                targets = if (sameMonth) it.targets else null,
                outletTargets = if (sameMonth) it.outletTargets else emptyMap(),
                myTargetPlan = if (sameMonth) it.myTargetPlan else null,
                history = if (sameMonth) it.history else emptyList(),
                myOutlets = if (sameMonth) it.myOutlets else emptyList()
            )
        }
        loadJob = viewModelScope.launch {
            val planDeferred = async { planningRepository.getMyPlan(year = year, month = month) }
            val analyticsDeferred = async { planningRepository.getMyMonthAnalytics(year = year, month = month) }
            val targetsDeferred = async { planningRepository.getMyTargetSummary(year = year, month = month) }
            val outletDeferred = async { planningRepository.getMyOutletTargets(year, month) }
            val myPlanDeferred = async { planningRepository.getMyTargetPlan(year, month) }
            val planRes = planDeferred.await()
            val analyticsRes = analyticsDeferred.await()
            val targetsRes = targetsDeferred.await()
            val outletRes = outletDeferred.await()
            val myPlanRes = myPlanDeferred.await()

            when (planRes) {
                is Resource.Success -> _uiState.update {
                    it.copy(
                        isLoading = false,
                        plan = planRes.data,
                        analytics = (analyticsRes as? Resource.Success)?.data,
                        targets = (targetsRes as? Resource.Success)?.data,
                        outletTargets = (outletRes as? Resource.Success)?.data?.rows?.associateBy { r -> r.customerId } ?: emptyMap(),
                        myTargetPlan = (myPlanRes as? Resource.Success)?.data,
                        loadError = null,
                        loadErrorMessage = null,
                        loadedForUserId = currentUserId()
                    )
                }.also { if (_uiState.value.tab == TAB_TARGETS) loadTargetExtras() }
                is Resource.Error -> {
                    val kind = classify(planRes.code)
                    _uiState.update {
                        it.copy(isLoading = false, plan = null, analytics = null, loadError = kind,
                            loadErrorMessage = messageFor(kind, planRes.message))
                    }
                }
                is Resource.Loading -> {}
            }
        }
    }

    internal fun classify(code: Int?): PlanLoadError = when (code) {
        401 -> PlanLoadError.UNAUTHORIZED
        403 -> PlanLoadError.FORBIDDEN
        null -> PlanLoadError.NETWORK
        else -> PlanLoadError.SERVER
    }

    private fun messageFor(kind: PlanLoadError, raw: String): String = when (kind) {
        PlanLoadError.UNAUTHORIZED -> "Your session has ended. Sign in again to see your plan."
        PlanLoadError.FORBIDDEN -> "Your account is not allowed to view a monthly plan. Ask your administrator."
        PlanLoadError.NETWORK -> "Can't reach the server. Check your internet connection and try again."
        PlanLoadError.SERVER -> "The plan could not be loaded ($raw). Try again."
    }

    /** Release 3.5: reload only the target parts (cheap; never hides the plan). */
    fun refreshTargets() {
        val s = _uiState.value
        viewModelScope.launch {
            val summary = planningRepository.getMyTargetSummary(year = s.year, month = s.month)
            val outlets = planningRepository.getMyOutletTargets(s.year, s.month)
            val mine = planningRepository.getMyTargetPlan(s.year, s.month)
            _uiState.update { st ->
                if (st.year != s.year || st.month != s.month) st else st.copy(
                    targets = (summary as? Resource.Success)?.data ?: st.targets,
                    outletTargets = (outlets as? Resource.Success)?.data?.rows?.associateBy { r -> r.customerId } ?: st.outletTargets,
                    myTargetPlan = (mine as? Resource.Success)?.data ?: st.myTargetPlan
                )
            }
        }
    }

    // ---- Release 3.5: Targets tab ---------------------------------------------------------------------------

    fun setTab(tab: String) {
        _uiState.update { it.copy(tab = tab) }
        if (tab == TAB_TARGETS && _uiState.value.hasLoadedPlan) loadTargetExtras()
    }

    /** History (3 months before + this one) and the FOS's outlets; each loaded once per month. */
    fun loadTargetExtras(force: Boolean = false) {
        val s = _uiState.value
        if (force || (s.history.isEmpty() && !s.historyLoading)) loadHistory()
        if (force || (s.myOutlets.isEmpty() && !s.myOutletsLoading)) loadMyOutlets()
    }

    private fun pointOf(year: Int, month: Int, p: com.fieldtrackpro.android.data.model.MyTargetPlanDto?): TargetMonthPoint {
        val me = p?.me
        val team = p?.teams?.firstOrNull()
        val zero = java.math.BigDecimal.ZERO
        return when {
            me != null -> TargetMonthPoint(year, month, me.target.set,
                TargetMath.amount(me.target.salesGoal), TargetMath.amount(me.actual.salesAchieved),
                TargetMath.amount(me.target.collectionGoal), TargetMath.amount(me.actual.collectionAchieved))
            team != null -> TargetMonthPoint(year, month, team.set,
                TargetMath.amount(team.salesTarget), TargetMath.amount(team.salesAchieved),
                TargetMath.amount(team.collectionTarget), TargetMath.amount(team.collectionAchieved))
            else -> TargetMonthPoint(year, month, false, zero, zero, zero, zero)
        }
    }

    private fun loadHistory() {
        val s = _uiState.value
        val y0 = s.year
        val m0 = s.month
        _uiState.update { it.copy(historyLoading = true) }
        viewModelScope.launch {
            val months = (3 downTo 1).map { back ->
                val idx = y0 * 12 + (m0 - 1) - back
                Pair(idx / 12, idx % 12 + 1)
            }
            val calls = months.map { (y, m) -> async { Triple(y, m, planningRepository.getMyTargetPlan(y, m)) } }
            val points = calls.map { it.await() }.map { (y, m, r) -> pointOf(y, m, (r as? Resource.Success)?.data) }
            _uiState.update { st ->
                if (st.year != y0 || st.month != m0) st
                else st.copy(historyLoading = false, history = points + pointOf(y0, m0, st.myTargetPlan))
            }
        }
    }

    private fun loadMyOutlets() {
        val s = _uiState.value
        val me = s.myTargetPlan?.me ?: return
        val y0 = s.year
        val m0 = s.month
        _uiState.update { it.copy(myOutletsLoading = true) }
        viewModelScope.launch {
            val r = planningRepository.suggestOutlets(me.employeeId, y0, m0)
            _uiState.update { st ->
                if (st.year != y0 || st.month != m0) st
                else st.copy(myOutletsLoading = false, myOutlets = (r as? Resource.Success)?.data ?: st.myOutlets,
                    errorMessage = (r as? Resource.Error)?.message ?: st.errorMessage)
            }
        }
    }

    /** Checks an outlet target before sending it; returns the reason it cannot be saved (null = fine). */
    internal fun targetProblem(s: MonthlyPlanUiState, customerId: String, entry: TargetEntry): String? {
        if (!s.canEditTargets) return s.targetsReadOnlyReason ?: "No target is set for this month."
        val target = s.myTarget ?: return "No target is set for this month."
        val left = TargetMath.leftWith(target, s.outletTargets.values, customerId, entry)
        if (left.over) {
            val parts = listOfNotNull(
                ("sales by " + TargetMath.inr(left.sales.negate())).takeIf { left.sales.signum() < 0 },
                ("current collection by " + TargetMath.inr(left.current.negate())).takeIf { left.current.signum() < 0 },
                ("old outstanding by " + TargetMath.inr(left.old.negate())).takeIf { left.old.signum() < 0 })
            return "This is more than your monthly target: over on " + parts.joinToString(", ") + "."
        }
        return null
    }

    private fun inputOf(s: MonthlyPlanUiState, customerId: String, entry: TargetEntry) =
        com.fieldtrackpro.android.data.model.OutletTargetInputDto(
            month = TargetMath.ym(s.year, s.month), employeeId = s.myTargetPlan!!.me!!.employeeId, customerId = customerId,
            salesTarget = TargetMath.amount(entry.sales).toPlainString(),
            currentCollectionTarget = TargetMath.amount(entry.current).toPlainString(),
            oldOutstandingCollectionTarget = TargetMath.amount(entry.old).toPlainString())

    /** Saves one outlet's target for the shown month (Targets tab). */
    fun saveOutletTarget(customerId: String, outletName: String, entry: TargetEntry, onResult: (Boolean) -> Unit = {}) {
        val s = _uiState.value
        if (s.targetSaving) return
        val problem = targetProblem(s, customerId, entry)
        if (problem != null) {
            _uiState.update { it.copy(errorMessage = problem) }
            onResult(false)
            return
        }
        _uiState.update { it.copy(targetSaving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val r = planningRepository.saveOutletTarget(inputOf(s, customerId, entry))) {
                is Resource.Success -> {
                    reloadTargetsNow(s.year, s.month)
                    _uiState.update { it.copy(targetSaving = false, successMessage = "Target saved for $outletName") }
                    onResult(true)
                }
                is Resource.Error -> {
                    _uiState.update { it.copy(targetSaving = false, errorMessage = r.message) }
                    onResult(false)
                }
                else -> {
                    _uiState.update { it.copy(targetSaving = false) }
                    onResult(false)
                }
            }
        }
    }

    fun removeOutletTarget(t: com.fieldtrackpro.android.data.model.OutletTargetDto, onResult: (Boolean) -> Unit = {}) {
        val s = _uiState.value
        if (s.targetSaving || !s.canEditTargets) return
        _uiState.update { it.copy(targetSaving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val r = planningRepository.deleteOutletTarget(t.id)) {
                is Resource.Success -> {
                    reloadTargetsNow(s.year, s.month)
                    _uiState.update { it.copy(targetSaving = false, successMessage = "Target removed for ${t.outletName ?: "the outlet"}") }
                    onResult(true)
                }
                is Resource.Error -> {
                    _uiState.update { it.copy(targetSaving = false, errorMessage = r.message) }
                    onResult(false)
                }
                else -> {
                    _uiState.update { it.copy(targetSaving = false) }
                    onResult(false)
                }
            }
        }
    }

    /** Re-reads the outlet targets and own plan (achievement, still to split) and refreshes this month's history point. */
    private suspend fun reloadTargetsNow(year: Int, month: Int) {
        val outlets = planningRepository.getMyOutletTargets(year, month)
        val mine = planningRepository.getMyTargetPlan(year, month)
        val summary = planningRepository.getMyTargetSummary(year = year, month = month)
        _uiState.update { st ->
            if (st.year != year || st.month != month) st else {
                val plan = (mine as? Resource.Success)?.data ?: st.myTargetPlan
                st.copy(
                    outletTargets = (outlets as? Resource.Success)?.data?.rows?.associateBy { r -> r.customerId } ?: st.outletTargets,
                    myTargetPlan = plan,
                    targets = (summary as? Resource.Success)?.data ?: st.targets,
                    history = if (st.history.isEmpty()) st.history else st.history.dropLast(1) + pointOf(year, month, plan)
                )
            }
        }
    }

    fun refresh() {
        loadMonthlyPlan()
        customerSearch.start(force = true)
    }

    private fun goToMonth(year: Int, month: Int) {
        val defaultDate = if (_uiState.value.calendarView) getDefaultDateForMonth(year, month) else null
        _uiState.update { it.copy(year = year, month = month, selectedDate = defaultDate) }
        loadMonthlyPlan(year, month)
    }

    fun previousMonth() {
        val s = _uiState.value
        if (s.month == 1) goToMonth(s.year - 1, 12) else goToMonth(s.year, s.month - 1)
    }

    fun nextMonth() {
        val s = _uiState.value
        if (s.month == 12) goToMonth(s.year + 1, 1) else goToMonth(s.year, s.month + 1)
    }

    fun selectMonth(year: Int, month: Int) = goToMonth(year, month)

    fun setFilter(filter: String) {
        _uiState.update { it.copy(selectedFilter = filter) }
    }

    fun setCalendarView(enabled: Boolean) {
        _uiState.update { state ->
            state.copy(
                calendarView = enabled,
                selectedDate = if (enabled && state.selectedDate == null) getDefaultDateForMonth(state.year, state.month) else state.selectedDate
            )
        }
    }

    fun selectDate(date: String?) {
        _uiState.update { it.copy(selectedDate = date) }
    }

    fun clearMessages() {
        _uiState.update { it.copy(errorMessage = null, successMessage = null) }
    }

    private fun runAction(
        success: (PlannedVisitDto?) -> String,
        onResult: (Boolean, String?) -> Unit,
        block: suspend () -> Resource<*>
    ) {
        if (_uiState.value.isSaving) return // duplicate-submission guard
        _uiState.update { it.copy(isSaving = true, errorMessage = null) }
        viewModelScope.launch {
            val res = block()
            _uiState.update { it.copy(isSaving = false) }
            when (res) {
                is Resource.Success -> {
                    _uiState.update { it.copy(successMessage = success(res.data as? PlannedVisitDto)) }
                    loadMonthlyPlan()
                    onResult(true, null)
                }
                is Resource.Error -> {
                    _uiState.update { it.copy(errorMessage = res.message) }
                    onResult(false, res.message)
                }
                else -> onResult(false, null)
            }
        }
    }

    /**
     * True when [entry] should be saved as the outlet's target together with a visit on [plannedDate]: the visit is
     * in the shown month, he may set targets, and the amounts differ from what is saved (a new outlet with all
     * boxes empty / 0 saves no target - the target part is optional).
     */
    internal fun wantsTarget(s: MonthlyPlanUiState, customerId: String, plannedDate: String, entry: TargetEntry?): Boolean {
        if (entry == null || !s.canEditTargets) return false
        if (TargetMath.monthOf(plannedDate) != Pair(s.year, s.month)) return false
        val saved = s.outletTargets[customerId]
        if (saved == null && entry.isZero) return false
        return TargetMath.changed(saved, entry)
    }

    fun createPlannedVisit(
        customerId: String,
        plannedDate: String,
        priority: String = "MEDIUM",
        visitType: String = "PLANNED",
        notes: String? = null,
        target: TargetEntry? = null,
        onResult: (Boolean, String?) -> Unit = { _, _ -> }
    ) {
        val s = _uiState.value
        val withTarget = wantsTarget(s, customerId, plannedDate, target)
        if (withTarget) {
            val problem = targetProblem(s, customerId, target!!)
            if (problem != null) {
                _uiState.update { it.copy(errorMessage = problem) }
                onResult(false, problem)
                return
            }
        }
        runAction({ "Visit planned for ${it?.customerName ?: "the customer"}" + if (withTarget) " · target saved" else "" }, onResult) {
            // The target first: if the server refuses it, no visit is created and his amounts stay in the form.
            val refused = if (withTarget) planningRepository.saveOutletTarget(inputOf(s, customerId, target!!)) as? Resource.Error else null
            refused ?: createVisitOnly(customerId, plannedDate, priority, visitType, notes)
        }
    }

    private suspend fun createVisitOnly(customerId: String, plannedDate: String, priority: String, visitType: String, notes: String?) =
        planningRepository.createPlannedVisit(
            PlannedVisitCreateRequest(
                customerId = customerId,
                plannedDate = plannedDate,
                priority = priority,
                visitType = visitType,
                notes = notes?.trim()?.ifBlank { null }
            )
        )

    fun updatePlannedVisit(
        visitId: String,
        priority: String? = null,
        visitType: String? = null,
        notes: String? = null,
        onResult: (Boolean, String?) -> Unit = { _, _ -> }
    ) = runAction({ "Planned visit updated" }, onResult) {
        planningRepository.updatePlannedVisit(visitId, PlannedVisitUpdateRequest(priority = priority, notes = notes, visitType = visitType))
    }

    fun reschedulePlannedVisit(
        visitId: String,
        newDate: String,
        onResult: (Boolean, String?) -> Unit = { _, _ -> }
    ) = runAction({ "Visit moved to $newDate" }, onResult) {
        planningRepository.reschedulePlannedVisit(visitId, newDate)
    }

    fun cancelPlannedVisit(
        visitId: String,
        onResult: (Boolean, String?) -> Unit = { _, _ -> }
    ) = runAction({ "Planned visit cancelled" }, onResult) {
        planningRepository.deletePlannedVisit(visitId)
    }

    fun resetState() {
        loadJob?.cancel()
        _uiState.value = MonthlyPlanUiState()
        customerSearch.clear()
        CustomerPortfolioCache.clear()
    }
}
