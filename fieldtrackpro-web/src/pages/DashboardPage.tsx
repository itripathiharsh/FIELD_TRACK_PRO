import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Users, Building2, CalendarCheck, ShieldCheck, AlertOctagon, ArrowUpRight, Plus, RefreshCw, TrendingUp, IndianRupee,
  AlertTriangle, FileSpreadsheet, Download, Filter, CheckCircle2, Check, X, Eye, Calendar, Lock, Settings2,
} from 'lucide-react';
import { StatusBadge } from '../components/ui/StatusBadge';
import { PageHeader } from '../components/ui/PageHeader';
import { Button } from '../components/ui/Button';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { useAuth } from '../context/AuthContext';
import { canViewAdmin as isAdminRole } from '../utils/roles';  // admin VIEW (accountant included); writes are enforced server-side
import { apiClient } from '../api/client';
import {
  Customer,
  Employee,
  Visit,
  MonthlyReportingPeriod,
  MonthlyPeriodReviewSummary,
  DashboardHistoryPeriod,
  Territory,
  Area,
  DashboardSummaryResponse,
  EmployeeDayDashboardResponse,
  FieldException,
  BusinessSummaryRow,
  TodayFieldActivityOverview,
  Brand,
  EmployeeMonthlyAnalytics,
  TallyIntegrationStatus,
} from '../types';
import type { SystemAlert, TargetPlan, TargetRow, TargetSummary } from '../types';
import { generatePDFContent } from '../utils/pdf-report';
import { formatMoney as formatCurrency } from '../utils/money';
import { formatIstDate, formatIstDateTime, istToday } from '../utils/ist';
import { MultiSelectFilter } from '../components/filters/MultiSelectFilter';
import { BrandScopeToggle } from '../components/filters/BrandScopeToggle';
import { TargetOverview } from '../components/targets/TargetOverview';
import { CustomisePanel, DashSection, KpiTile } from '../components/dashboard/parts';
import { useAttention } from '../context/AttentionContext';
import type { AttentionItem } from '../context/AttentionContext';
import type { DashRole } from '../components/dashboard/registry';
import { useDashboardLayout } from '../components/dashboard/useDashboardLayout';
import { tallyState } from '../components/dashboard/tallyState';
import { joinMulti, splitMulti } from '../utils/multiValue';
import {
  AGEING_BUCKETS,
  AGEING_EXPLAINER,
  BrandFilterOption,
  ageingLabel,
  isBrandOptionList,
  biFiltersFromSearch,
  brandOptions,
  fosOptions,
  periodOptions,
  writeBiFiltersToSearch,
  brandScopeNote,
  includeInactiveFromSearch,
  writeBrandScopeToSearch,
} from '../utils/biFilters';

const SELECT =
  'w-full h-9 bg-surface border border-outline-variant rounded-lg px-2.5 py-1.5 text-xs text-on-surface focus:outline-none focus:border-primary-container focus:ring-2 focus:ring-primary-container/20';

/**
 * Release 3.5 dashboard: a pinned "Needs attention" strip (monthly close, Tally status, collections awaiting Tally,
 * approvals) that cannot be hidden, one compact filter bar, then the KPI cards and sections the user chose
 * (Customise Dashboard; saved per user). Content follows the role: Admin / Accountant = company, Team Leader =
 * own team + own day, FOS = own day, targets and outlets. Every figure comes from the existing APIs.
 */
export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { publish: publishAttention } = useAttention();
  const { user, isLoading: isAuthLoading } = useAuth();
  const isAdmin = isAdminRole(user);

  // Master & Filter States. Brand, Period and FOS are multi-select (comma-joined, 'ALL' = none selected);
  // the filters live in the URL (?period=&brand=&fos=&zone=&area=&ageing=) so a view can be shared / reloaded.
  const [searchParams, setSearchParams] = useSearchParams();
  const [initialBi] = useState(() => biFiltersFromSearch(searchParams));
  const [selectedMonth, setSelectedMonth] = useState<string>(initialBi.month);
  const [selectedBrand, setSelectedBrand] = useState<string>(initialBi.brand);
  const [selectedZoneId, setSelectedZoneId] = useState<string>(initialBi.zoneId);
  const [selectedAreaId, setSelectedAreaId] = useState<string>(initialBi.areaId);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string>(initialBi.employeeId);
  const [selectedAgeingBucket, setSelectedAgeingBucket] = useState<string>(initialBi.ageingBucket);
  // 3.5: active brands only by default; ?brands=all = include discontinued brands (history).
  const [includeInactiveBrands, setIncludeInactiveBrands] = useState<boolean>(() => includeInactiveFromSearch(searchParams));
  const [brandFilterOptions, setBrandFilterOptions] = useState<BrandFilterOption[] | null>(null);
  // 3.5: Target vs Achievement for one month: the single month selected in the Period filter, else this month (IST).
  const [targetSummary, setTargetSummary] = useState<TargetSummary | null>(null);
  const [targetLoaded, setTargetLoaded] = useState(false);
  const [teamPlan, setTeamPlan] = useState<TargetPlan | null>(null);
  const [systemAlerts, setSystemAlerts] = useState<SystemAlert[]>([]);
  const [outletRows, setOutletRows] = useState<TargetRow[]>([]);
  const [showMoreFilters, setShowMoreFilters] = useState(false);
  const [biUnavailable, setBiUnavailable] = useState(false);

  // Reference filter options
  const [territories, setTerritories] = useState<Territory[]>([]);
  const [areas, setAreas] = useState<Area[]>([]);
  const [employeeOptions, setEmployeeOptions] = useState<Employee[]>([]);
  const [monthlyPeriods, setMonthlyPeriods] = useState<MonthlyReportingPeriod[]>([]);
  // Read-only History (past financial years before the reporting floor), kept apart from live periods.
  const [historyPeriods, setHistoryPeriods] = useState<DashboardHistoryPeriod[]>([]);
  const [masterBrands, setMasterBrands] = useState<Brand[]>([]);

  // Core Data States
  const [visits, setVisits] = useState<Visit[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [dashboardBI, setDashboardBI] = useState<DashboardSummaryResponse | null>(null);
  const [dayDashboard, setDayDashboard] = useState<EmployeeDayDashboardResponse | null>(null);
  const [employeeAnalytics, setEmployeeAnalytics] = useState<EmployeeMonthlyAnalytics | null>(null);
  const [fieldOverview, setFieldOverview] = useState<TodayFieldActivityOverview | null>(null);
  const [exceptions, setExceptions] = useState<FieldException[]>([]);
  const [tallyStatus, setTallyStatus] = useState<TallyIntegrationStatus | null>(null);

  const todayStr = useMemo(() => istToday(), []); // 3.5: India calendar day, not UTC
  const [selectedWorkDate, setSelectedWorkDate] = useState<string>(todayStr);

  // Drilldown Modal State
  const [drilldownRow, setDrilldownRow] = useState<BusinessSummaryRow | null>(null);

  // Status & Action States
  const [isLoading, setIsLoading] = useState(true);
  const [isExporting, setIsExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Monthly Period Lifecycle & Review State
  // Authoritative Tally transaction months: only show periods that have real data
  useEffect(() => {
    if (!isAdmin) return;
    apiClient
      .getDashboardHistoryPeriods()
      .then((r) => setHistoryPeriods(r?.periods || []))
      .catch(() => setHistoryPeriods([]));
  }, [isAdmin]);

  /** Label of the selected History period ("FY 2025-26" or "July 2025 · FY 2025-26"), or null when not History. */
  const selectedHistoryLabel = useMemo(() => {
    const labels: string[] = [];
    for (const v of splitMulti(selectedMonth)) {
      for (const fy of historyPeriods) {
        if (fy.value === v) labels.push(`${fy.label} (full year)`);
        const m = fy.months.find((x) => x.value === v);
        if (m) labels.push(`${m.label} · ${fy.label}`);
      }
    }
    return labels.length ? labels.join(', ') : null;
  }, [historyPeriods, selectedMonth]);

  // Keep the URL in step with the filters (admin dashboard only; ?tab= and other params are kept).
  useEffect(() => {
    if (!isAdmin) return;
    const next = writeBrandScopeToSearch(writeBiFiltersToSearch(searchParams, {
      month: selectedMonth, brand: selectedBrand, zoneId: selectedZoneId, areaId: selectedAreaId,
      employeeId: selectedEmployeeId, ageingBucket: selectedAgeingBucket,
    }), includeInactiveBrands);
    if (next.toString() !== searchParams.toString()) setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin, selectedMonth, selectedBrand, selectedZoneId, selectedAreaId, selectedEmployeeId, selectedAgeingBucket, includeInactiveBrands]);

  const periodFilterOptions = useMemo(
    () => periodOptions(monthlyPeriods, historyPeriods),
    [monthlyPeriods, historyPeriods],
  );
  const brandFilterOpts = useMemo(
    () =>
      brandOptions(
        brandFilterOptions ??
          // Older backend without /brands/filter-options: fall back to the brand master list.
          masterBrands.map((b) => ({ name: b.name, records: 0, unattributed: false })),
      ).map((o) => (brandFilterOptions ? o : { ...o, hint: undefined })),
    [brandFilterOptions, masterBrands],
  );
  const fosFilterOptions = useMemo(() => fosOptions(employeeOptions), [employeeOptions]);
  const toggleAgeingBucket = (key: string) => setSelectedAgeingBucket((cur) => (cur === key ? 'ALL' : key));
  const resetBiFilters = () => {
    setSelectedMonth('ALL');
    setSelectedBrand('ALL');
    setSelectedZoneId('ALL');
    setSelectedAreaId('ALL');
    setSelectedEmployeeId('ALL');
    setSelectedAgeingBucket('ALL');
    setIncludeInactiveBrands(false);
  };

  const availablePeriodsWithData = useMemo(() => {
    return monthlyPeriods.filter(
      (p) =>
        Number(p.total_sales) > 0 ||
        Number(p.total_collection) > 0 ||
        (p.snapshot_count ?? 0) > 0 ||
        (p.total_outlets ?? 0) > 0
    );
  }, [monthlyPeriods]);

  // Monthly Period Lifecycle & Review State: Target the latest completed month with real transaction data
  const pendingClosePeriod = useMemo(
    () => availablePeriodsWithData.find((p) => p.status === 'PENDING_CLOSE') || monthlyPeriods.find((p) => p.status === 'PENDING_CLOSE'),
    [availablePeriodsWithData, monthlyPeriods]
  );
  const currentOpenPeriod = useMemo(
    () => monthlyPeriods.find((p) => p.status === 'OPEN'),
    [monthlyPeriods]
  );
  const [reviewPeriod, setReviewPeriod] = useState<MonthlyReportingPeriod | null>(null);
  const [reviewSummary, setReviewSummary] = useState<MonthlyPeriodReviewSummary | null>(null);
  const [isReviewLoading, setIsReviewLoading] = useState<boolean>(false);
  const [isFinalizingPeriod, setIsFinalizingPeriod] = useState<boolean>(false);

  const handleOpenPeriodReview = async (period: MonthlyReportingPeriod) => {
    setReviewPeriod(period);
    setIsReviewLoading(true);
    try {
      const summary = await apiClient.getMonthlyPeriodReview(period.id);
      setReviewSummary(summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load month review summary');
    } finally {
      setIsReviewLoading(false);
    }
  };

  const handleConfirmCloseMonth = async () => {
    if (!reviewPeriod) return;
    setIsFinalizingPeriod(true);
    try {
      const updated = await apiClient.finalizeMonthlyPeriod(reviewPeriod.id);
      setMonthlyPeriods((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setActionSuccess(`Accounting period ${reviewPeriod.period_name} has been closed and locked.`);
      setReviewPeriod(null);
      setReviewSummary(null);
      setTimeout(() => setActionSuccess(null), 4000);
      fetchData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to close monthly period');
    } finally {
      setIsFinalizingPeriod(false);
    }
  };

  const targetMonth = useMemo(() => {
    const picked = splitMulti(selectedMonth);
    return picked.length === 1 && /^\d{4}-\d{2}$/.test(picked[0]) ? picked[0] : istToday().slice(0, 7);
  }, [selectedMonth]);
  useEffect(() => {
    if (isAuthLoading || !user) return;
    let live = true;
    apiClient
      .getTargetSummary(targetMonth, isAdmin && selectedEmployeeId !== 'ALL' && !selectedEmployeeId.includes(',') ? selectedEmployeeId : undefined)
      .then((r) => { if (live) setTargetSummary(r); })
      .catch(() => { if (live) setTargetSummary(null); })
      .finally(() => { if (live) setTargetLoaded(true); });
    return () => {
      live = false;
    };
  }, [isAuthLoading, user, isAdmin, targetMonth, selectedEmployeeId]);

  // Load reference master lists for filtering
  useEffect(() => {
    if (!isAdmin) return;
    Promise.all([
      apiClient.getTerritories().catch(() => [] as Territory[]),
      apiClient.getAreas().catch(() => [] as Area[]),
      apiClient.getEmployees({ limit: 1500 }).catch(() => [] as Employee[]),
      apiClient.getMonthlyPeriods().catch(() => [] as MonthlyReportingPeriod[]),
      apiClient.getBrands(true).catch(() => [] as Brand[]),
      apiClient.getBrandFilterOptions(includeInactiveBrands).catch(() => null),
    ]).then(([tList, aList, eList, pList, bList, bOpts]) => {
      setTerritories(tList || []);
      setAreas(aList || []);
      setEmployeeOptions(eList || []);
      setMonthlyPeriods(pList || []);
      setMasterBrands(bList || []);
      setBrandFilterOptions(isBrandOptionList(bOpts) ? bOpts : null);
    });
  }, [isAdmin, includeInactiveBrands]);

  const availableAreas = useMemo(() => {
    if (selectedZoneId === 'ALL') return areas;
    return areas.filter((a) => a.territory_id === selectedZoneId);
  }, [areas, selectedZoneId]);

  // Only the newest request may update the page: a slower, older request (e.g. the refetch on window focus that
  // starts just before a filter click) must never overwrite the figures of the filters now selected.
  const fetchSeq = useRef(0);
  const fetchData = useCallback(() => {
    if (isAuthLoading || !user) return;
    const seq = ++fetchSeq.current;
    const current = () => seq === fetchSeq.current;

    setIsLoading(true);
    setError(null);

    const brandParam = selectedBrand !== 'ALL' ? selectedBrand : undefined;
    const zoneParam = selectedZoneId !== 'ALL' ? selectedZoneId : undefined;
    const areaParam = selectedAreaId !== 'ALL' ? selectedAreaId : undefined;
    const employeeParam = selectedEmployeeId !== 'ALL' ? selectedEmployeeId : undefined;
    const ageingParam = selectedAgeingBucket !== 'ALL' ? selectedAgeingBucket : undefined;
    const monthParam = selectedMonth !== 'ALL' ? selectedMonth : undefined;

    if (isAdmin) {
      // Admin dashboard uses dashboardBI as authoritative single source of truth for KPIs & exceptions
      const visitsPromise = apiClient.getVisits();

      const biFailure: { message: string | null } = { message: null };
      const biPromise = apiClient
        .getDashboardSummary({
          brand: brandParam,
          zone_id: zoneParam,
          area_id: areaParam,
          employee_id: employeeParam,
          ageing_bucket: ageingParam,
          month: monthParam,
          include_inactive_brands: includeInactiveBrands,
        })
        .catch((err: unknown) => {
          // Surface the failure instead of silently hiding every KPI section.
          biFailure.message = err instanceof Error ? err.message : 'request failed';
          return null;
        });

      // Kept only for fallback in test environments where /dashboard/summary is unmocked
      const customersPromise = apiClient.getCustomers().catch(() => [] as Customer[]);
      const employeesPromise = apiClient.getEmployees({ limit: 1500 }).catch(() => [] as Employee[]);
      const overviewPromise = apiClient
        .getTodayFieldOverview(selectedWorkDate !== todayStr ? selectedWorkDate : undefined)
        .catch(() => null);
      const periodsPromise = apiClient
        .getMonthlyPeriods()
        .catch(() => [] as MonthlyReportingPeriod[]);
      const tallyPromise = apiClient.getTallyStatus().catch(() => null);

      Promise.all([visitsPromise, biPromise, customersPromise, employeesPromise, overviewPromise, periodsPromise, tallyPromise])
        .then(([vList, biData, cList, eList, ovData, pList, tallyData]) => {
          if (!current()) return;
          setVisits(vList || []);
          setDashboardBI(biData);
          setCustomers(cList || []);
          setEmployees(eList || []);
          setFieldOverview(ovData);
          setExceptions(biData?.recent_exceptions || []);
          if (pList && pList.length > 0) {
            setMonthlyPeriods(pList);
          }
          setTallyStatus(tallyData);
          setBiUnavailable(!biData);
          if (!biData && biFailure.message) {
            setError(`Executive dashboard figures could not be loaded: ${biFailure.message}. No figure is shown rather than a wrong 0.`);
          }
        })
        .catch((err: Error) => {
          if (current()) setError(err.message || 'Unable to load dashboard data');
        })
        .finally(() => {
          if (current()) setIsLoading(false);
        });
    } else {
      // Employee dashboard uses employee-scoped "My Day" endpoint with IST boundaries
      const visitsPromise = apiClient.getMyTodayVisits().catch(() => [] as Visit[]);
      const dayPromise = apiClient.getEmployeeDayDashboard().catch(() => null);
      const customersPromise = apiClient.getCustomers().catch(() => [] as Customer[]);
      const tallyPromise = apiClient.getTallyStatus().catch(() => null);
      const now = new Date();
      const analyticsPromise = apiClient
        .getMyMonthAnalytics({ year: now.getFullYear(), month: now.getMonth() + 1 })
        .catch(() => null);

      Promise.all([visitsPromise, dayPromise, customersPromise, analyticsPromise, tallyPromise])
        .then(([vList, dayData, cList, anData, tallyData]) => {
          if (!current()) return;
          setVisits(vList || []);
          setDayDashboard(dayData);
          setCustomers(cList || []);
          setEmployeeAnalytics(anData);
          setTallyStatus(tallyData);
        })
        .catch((err: Error) => {
          if (!current()) return;
          setVisits([]);
          setError(err.message || 'Unable to load dashboard data');
        })
        .finally(() => {
          if (current()) setIsLoading(false);
        });
    }
  }, [
    isAdmin,
    isAuthLoading,
    user,
    selectedBrand,
    selectedZoneId,
    selectedAreaId,
    selectedEmployeeId,
    selectedAgeingBucket,
    selectedMonth,
    selectedWorkDate,
    todayStr,
    includeInactiveBrands,
  ]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Refetch on window focus / visibility change after returning from mutations (WEB-DASH-011)
  useEffect(() => {
    const handleFocus = () => {
      fetchData();
    };
    window.addEventListener('focus', handleFocus);
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') fetchData();
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [fetchData]);

  // Authoritative KPI derivation (Single source of truth)
  const totalVisits = isAdmin
    ? (dashboardBI ? dashboardBI.kpis.total_visits : visits.length)
    : (dayDashboard ? dayDashboard.today_visits_count : visits.length);

  const completedVisits = isAdmin
    ? (dashboardBI ? dashboardBI.kpis.completed_visits : visits.filter((v) => v.status === 'COMPLETED').length)
    : (dayDashboard ? dayDashboard.completed_visits_count : visits.filter((v) => v.status === 'COMPLETED').length);

  const inProgressVisits = isAdmin
    ? (dashboardBI ? dashboardBI.kpis.in_progress_visits ?? 0 : visits.filter((v) => v.status === 'IN_PROGRESS').length)
    : (dayDashboard ? dayDashboard.in_progress_visits_count ?? 0 : visits.filter((v) => v.status === 'IN_PROGRESS').length);

  const flaggedVisits = isAdmin
    ? (dashboardBI ? dashboardBI.kpis.flagged_visits : visits.filter((v) => v.status === 'FLAGGED').length)
    : visits.filter((v) => v.status === 'FLAGGED').length;

  const totalEmployeesCount = dashboardBI ? dashboardBI.kpis.total_employees : employees.length;
  const totalOutletsCount = isAdmin
    ? (dashboardBI ? dashboardBI.kpis.total_outlets : customers.length)
    : (dayDashboard ? dayDashboard.assigned_outlets_count : customers.length);

  // Admin cards come from /dashboard/summary only: while it loads they show '…', if it failed they show '—'
  // (never a 0 that looks like a real figure).
  const biPending = isAdmin && !dashboardBI;
  // "Recent Field Operations": for admins the filtered list from /dashboard/summary (same scope as every card);
  // employees keep their own visits of today.
  const recentOps = (isAdmin && dashboardBI?.recent_visits ? dashboardBI.recent_visits : visits.slice(0, 6)) as Array<
    Pick<Visit, 'id' | 'customer_id' | 'scheduled_at' | 'status'> & { customer_name?: string; check_in_at?: string | null }
  >;
  const shown = (v: number | string) => (biPending ? (isLoading && !biUnavailable ? '…' : '—') : v);
  const geoComplianceRate =
    totalVisits > 0
      ? Math.max(0, Math.min(100, Math.round(((totalVisits - flaggedVisits) / totalVisits) * 100)))
      : null;

  const handleReviewException = async (exceptionId: string, status: 'APPROVED' | 'REJECTED') => {
    const notes = window.prompt(`Enter review notes for ${status.toLowerCase()}:`, '');
    if (notes === null) return;
    try {
      await apiClient.reviewFieldException(exceptionId, { status, admin_notes: notes });
      setActionSuccess(`Exception ${status.toLowerCase()} successfully.`);
      setTimeout(() => setActionSuccess(null), 3000);
      fetchData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to review exception');
    }
  };

  const handleExportExcel = async () => {
    setIsExporting(true);
    try {
      const brandParam = selectedBrand !== 'ALL' ? selectedBrand : undefined;
      const zoneParam = selectedZoneId !== 'ALL' ? selectedZoneId : undefined;
      const areaParam = selectedAreaId !== 'ALL' ? selectedAreaId : undefined;
      const employeeParam = selectedEmployeeId !== 'ALL' ? selectedEmployeeId : undefined;
      const monthParam = selectedMonth !== 'ALL' ? selectedMonth : undefined;

      const objectUrl = await apiClient.exportOverviewExcelObjectUrl({
        brand: brandParam,
        zone_id: zoneParam,
        area_id: areaParam,
        employee_id: employeeParam,
        month: monthParam,
      });

      const dateTag = new Date().toISOString().slice(0, 10);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = `executive-dashboard-summary-${dateTag}.xlsx`;
      link.click();
      URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Excel export failed');
    } finally {
      setIsExporting(false);
    }
  };

  const handleExportPDF = () => {
    setIsExporting(true);
    try {
      const title = 'Executive Dashboard & BI Summary';
      const headers = ['Brand', 'Dimension', 'Outlets', 'Sales', 'Collections', 'Market OS', '>90d Overdue'];
      const rows = (dashboardBI?.brand_breakdown || []).map((r) => [
        r.brand,
        r.dimension_name,
        String(r.outlets_count),
        formatCurrency(r.sales),
        formatCurrency(r.collection),
        formatCurrency(r.market_outstanding),
        formatCurrency(r.bucket_gt_90),
      ]);

      const summaryKPIs: Array<{ label: string; value: string }> = [];
      if (dashboardBI) {
        summaryKPIs.push({ label: 'Total Outlets', value: String(dashboardBI.kpis.total_outlets) });
        summaryKPIs.push({ label: 'Total Sales', value: formatCurrency(dashboardBI.kpis.total_sales) });
        summaryKPIs.push({ label: 'Market OS', value: formatCurrency(dashboardBI.kpis.total_market_outstanding) });
      }

      const pdfBytes = generatePDFContent({
        title,
        headers,
        rows,
        filters: {
          Brand: selectedBrand,
          Month: selectedMonth,
          Period: dashboardBI?.is_historical ? 'Historical Snapshot' : 'Live Data',
        },
        summaryKPIs,
      });

      const blob = new Blob([pdfBytes], { type: 'application/pdf' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `executive-dashboard-report-${new Date().toISOString().slice(0, 10)}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PDF export failed');
    } finally {
      setIsExporting(false);
    }
  };

  // ------------------------------------------------------------------ role + layout
  const role: DashRole | null = isAdmin ? 'ADMIN' : !targetLoaded ? null : targetSummary?.viewer === 'TEAM_LEADER' ? 'TEAM_LEADER' : 'FOS';
  const dash = useDashboardLayout(role);
  const visibleKpis = (dash.layout?.kpis || []).filter((k) => k.visible).map((k) => k.id);
  const visibleSections = (dash.layout?.sections || []).filter((s) => s.visible).map((s) => s.id);

  useEffect(() => {
    if (role !== 'TEAM_LEADER') return;
    let live = true;
    apiClient.getTargetPlan(targetMonth).then((p) => { if (live) setTeamPlan(p); }).catch(() => { if (live) setTeamPlan(null); });
    return () => { live = false; };
  }, [role, targetMonth]);
  useEffect(() => {
    if (role !== 'FOS') return;
    let live = true;
    apiClient.getTargets(targetMonth).then((l) => { if (live) setOutletRows(l.rows || []); }).catch(() => { if (live) setOutletRows([]); });
    return () => { live = false; };
  }, [role, targetMonth]);

  // Open monitoring alerts (admin): shown in the strip below instead of the app-wide banner.
  useEffect(() => {
    if (!isAdmin) return;
    let live = true;
    const load = () => apiClient.getSystemAlerts('active', 50)
      .then((a) => { if (live) setSystemAlerts(a || []); }).catch(() => undefined);
    void load();
    const t = setInterval(load, 120_000);
    return () => { live = false; clearInterval(t); };
  }, [isAdmin]);

  // ------------------------------------------------------------------ needs attention (always shown)
  const tally = tallyState(tallyStatus);
  const attention: AttentionItem[] = [];
  if (isAdmin && pendingClosePeriod) {
    attention.push({
      id: `month-close-${pendingClosePeriod.id}`, tone: 'warn', title: `Monthly close: ${pendingClosePeriod.period_name} is ready to review and lock`,
      detail: currentOpenPeriod ? `${currentOpenPeriod.period_name} is now the open month.` : 'A new accounting month is open.',
      action: { label: `Review ${pendingClosePeriod.period_name}`, to: '/', state: { reviewPeriodId: pendingClosePeriod.id } },
      dismissible: true,
    });
  }
  // Shown once the status has loaded; 'unknown' only when loading it actually failed (never while it is loading).
  if (tallyStatus || (isAdmin && !isLoading)) {
    attention.push({
      id: 'tally', tone: tally.tone, title: tally.title,
      detail: `${tally.detail}${tallyStatus?.tally_company_name ? ` · Company: ${tallyStatus.tally_company_name}` : ''}`,
      action: isAdmin ? { label: 'Details', to: '/system-health' } : undefined,
    });
  }
  // Other open system alerts (the agent-heartbeat alert is exactly what the Tally card above already says).
  const otherAlerts = systemAlerts.filter((a) => a.status !== 'RESOLVED' && a.alert_key !== 'tally_agent_heartbeat');
  if (isAdmin && otherAlerts.length > 0) {
    const urgent = otherAlerts.filter((a) => a.severity === 'CRITICAL').length;
    attention.push({
      id: 'system', tone: urgent ? 'bad' : 'warn',
      title: `System health: ${urgent ? `${urgent} urgent` : ''}${urgent && otherAlerts.length > urgent ? ', ' : ''}${otherAlerts.length > urgent ? `${otherAlerts.length - urgent} warning${otherAlerts.length - urgent === 1 ? '' : 's'}` : ''}`,
      detail: otherAlerts.slice(0, 3).map((a) => a.title).join(' · ') + (otherAlerts.length > 3 ? ` · and ${otherAlerts.length - 3} more` : ''),
      action: { label: 'System Health', to: '/system-health' },
    });
  }
  if (isAdmin && dashboardBI && Number(dashboardBI.kpis.total_collection_verified_awaiting_tally ?? 0) > 0) {
    attention.push({
      id: 'awaiting-tally', tone: 'warn',
      title: `${formatCurrency(dashboardBI.kpis.total_collection_verified_awaiting_tally)} of verified collections not yet in Tally`,
      detail: 'Outstanding goes down only once these receipts are posted in Tally.',
      action: { label: 'See these collections', ariaLabel: 'See the verified collections awaiting Tally', to: '/payments?tally=AWAITING_TALLY' },
    });
  }
  if (isAdmin && fieldOverview) {
    const n = fieldOverview.pending_payments_count + fieldOverview.recent_prospects_count + fieldOverview.pending_location_proposals_count;
    if (n > 0) {
      attention.push({
        id: 'approvals', tone: 'warn', title: `${n} item${n === 1 ? '' : 's'} waiting for your approval`,
        detail: `${fieldOverview.pending_payments_count} payment${fieldOverview.pending_payments_count === 1 ? '' : 's'} · ${fieldOverview.recent_prospects_count} new outlet${fieldOverview.recent_prospects_count === 1 ? '' : 's'} · ${fieldOverview.pending_location_proposals_count} location update${fieldOverview.pending_location_proposals_count === 1 ? '' : 's'}`,
        action: { label: 'Review', to: fieldOverview.pending_payments_count ? '/payments' : '/customers/outlet-verification' },
      });
    }
  }
  if (!isAdmin && employeeAnalytics && employeeAnalytics.missed > 0 && !isLoading) {
    attention.push({
      id: 'missed', tone: 'bad', title: `${employeeAnalytics.missed} planned visit${employeeAnalytics.missed > 1 ? 's' : ''} missed`,
      detail: 'Review and reschedule them in Visit Planning.',
      action: { label: 'Review missed visits', to: '/visit-planning' },
    });
  }
  if (!isAdmin && totalVisits === 0 && !isLoading) {
    attention.push({
      id: 'no-visits', tone: 'none', title: 'No visits planned for today',
      detail: 'That is fine - you can plan your outlet visits in Visit Planning.',
      action: { label: 'Open Visit Planning', to: '/visit-planning' },
    });
  }
  // Shown in the notifications bell (header), not on the dashboard. Published only when something changed.
  const attentionKey = attention
    .map((a) => [a.id, a.tone, a.title, a.detail ?? '', a.action?.to ?? ''].join('|'))
    .join('\n');
  const attentionRef = useRef(attention);
  attentionRef.current = attention;
  useEffect(() => {
    publishAttention(attentionRef.current);
  }, [attentionKey, publishAttention]);
  // "Review <month>" from the bell lands here with the period to open.
  const reviewPeriodId = (location.state as { reviewPeriodId?: string } | null)?.reviewPeriodId;
  useEffect(() => {
    if (!reviewPeriodId) return;
    const period = monthlyPeriods.find((p) => p.id === reviewPeriodId);
    if (!period) return;
    navigate(`${location.pathname}${location.search}`, { replace: true, state: null });
    void handleOpenPeriodReview(period);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reviewPeriodId, monthlyPeriods]);

  // ------------------------------------------------------------------ KPI cards
  const periodLabel = selectedMonth === 'ALL' ? 'all time' : 'selected period';
  const kpiCards: Record<string, () => React.ReactNode> = {
    sales: () => <KpiTile key="sales" title="Sales" icon={TrendingUp} value={dashboardBI ? formatCurrency(dashboardBI.kpis.total_sales) : shown('—')}
                          hint={dashboardBI?.data_source === 'SNAPSHOT' ? 'Monthly snapshot' : 'Tally invoices'} onClick={() => navigate('/reports')} />,
    collection: () => <KpiTile key="collection" title="Collected" icon={IndianRupee} tone="emerald" value={dashboardBI ? formatCurrency(dashboardBI.kpis.total_collection) : shown('—')}
                               hint="Money received" onClick={() => navigate('/reports?tab=collections')} />,
    outstanding: () => <KpiTile key="outstanding" title="Outstanding" icon={AlertTriangle} tone="amber" value={dashboardBI ? formatCurrency(dashboardBI.kpis.total_market_outstanding) : shown('—')}
                                hint={dashboardBI?.as_of_date ? `Unpaid bills as of ${formatIstDate(dashboardBI.as_of_date)}` : 'Unpaid bills'} onClick={() => navigate('/reports?tab=outstanding')} />,
    overdue90: () => <KpiTile key="overdue90" title="Over 90 days" icon={AlertOctagon} tone="rose" value={dashboardBI ? formatCurrency(dashboardBI.kpis.total_overdue_gt_90) : shown('—')}
                              hint={dashboardBI && Number(dashboardBI.kpis.total_market_outstanding) > 0
                                ? `${Math.round((Number(dashboardBI.kpis.total_overdue_gt_90) / Number(dashboardBI.kpis.total_market_outstanding)) * 100)}% of outstanding - hardest to recover`
                                : 'Hardest to recover'} />,
    visits: () => <KpiTile key="visits" title="Visits" icon={CalendarCheck} value={shown(totalVisits)} onClick={() => navigate('/visits')}
                           hint={biPending ? (isLoading ? 'Loading…' : 'Could not be loaded') : `${completedVisits} completed, ${inProgressVisits} active · ${periodLabel}`} />,
    geo: () => <KpiTile key="geo" title="Geo Compliance" icon={ShieldCheck} tone={geoComplianceRate !== null && geoComplianceRate < 85 ? 'amber' : 'primary'}
                        value={biPending ? shown('—') : geoComplianceRate === null ? '—' : `${geoComplianceRate}%`} onClick={() => navigate('/map')}
                        hint={geoComplianceRate === null ? 'No visits recorded yet' : `${flaggedVisits} location anomal${flaggedVisits === 1 ? 'y' : 'ies'} flagged`} />,
    tally_split: () => dashboardBI ? (
      <div key="tally_split" data-testid="collection-tally-split" className="rounded-xl border border-outline-variant/60 bg-surface p-4 shadow-sm">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Collected: Tally status</div>
        <div className="mt-2 flex items-center justify-between text-sm"><span className="text-on-surface-variant">Posted in Tally</span><b className="tabular-nums">{formatCurrency(dashboardBI.kpis.total_collection_posted_in_tally)}</b></div>
        <div className="mt-1 flex items-center justify-between text-sm"><span className="text-on-surface-variant">Verified, awaiting Tally</span><b className="tabular-nums text-amber-700">{formatCurrency(dashboardBI.kpis.total_collection_verified_awaiting_tally)}</b></div>
      </div>
    ) : <KpiTile key="tally_split" title="Collected: Tally status" icon={CheckCircle2} value={shown('—')} />,
    field_team: () => <KpiTile key="field_team" title="Field Representatives" icon={Users} value={shown(totalEmployeesCount)} hint="Field staff registered" onClick={() => navigate('/employees')} />,
    outlets: () => <KpiTile key="outlets" title="Customer Accounts" icon={Building2} tone="slate" value={shown(totalOutletsCount)} hint="Outlets in scope" onClick={() => navigate('/customers')} />,
    my_visits: () => <KpiTile key="my_visits" title="My Visits Today" icon={CalendarCheck} value={totalVisits} hint={`${inProgressVisits} in progress`} onClick={() => navigate('/visits')} />,
    my_completed: () => <KpiTile key="my_completed" title="Completed today" icon={CheckCircle2} tone="emerald" value={completedVisits}
                                 hint={totalVisits ? `${Math.round((completedVisits / totalVisits) * 100)}% of today's visits` : 'No visits today'} />,
    my_collection: () => <KpiTile key="my_collection" title="Collected today" icon={IndianRupee} tone="emerald"
                                  value={dayDashboard ? formatCurrency(dayDashboard.collections_today_amount) : '—'}
                                  hint={dayDashboard ? `${dayDashboard.collections_today_count} collection${dayDashboard.collections_today_count === 1 ? '' : 's'}` : undefined} />,
    my_outlets: () => <KpiTile key="my_outlets" title="My outlets" icon={Building2} tone="slate" value={totalOutletsCount} hint="Outlets assigned to you" />,
  };

  // ------------------------------------------------------------------ sections
  const sectionViews: Record<string, () => React.ReactNode> = {
    targets: () => (
      <div key="targets" data-testid="dashboard-targets">
        <TargetOverview summary={targetSummary} showFosTable={isAdmin} />
        {isAdmin && splitMulti(selectedMonth).length !== 1 && (
          <p className="mt-1 text-[11px] text-on-surface-variant">Showing the current month. Pick one month in Period to see that month&apos;s targets.</p>
        )}
      </div>
    ),
    team_fos: () => {
      const team = teamPlan?.teams?.[0];
      return (
        <DashSection key="team_fos" id="team_fos" title="My team" subtitle={team ? `${team.fos_count} field officer${team.fos_count === 1 ? '' : 's'} · ${team.outlet_planning_complete} have split their whole target across outlets` : 'Loading your team…'}
                     actions={<Button size="sm" variant="outline" onClick={() => navigate('/targets')}>Monthly Targets</Button>}>
          {!team ? <p className="text-sm text-on-surface-variant">Your team will appear here.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs" data-testid="team-fos-table">
                <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                  <tr><th className="px-2 py-2 text-left">Field officer</th><th className="px-2 py-2 text-right">Sales target</th><th className="px-2 py-2 text-right">Sales actual</th>
                    <th className="px-2 py-2 text-right">Collection target</th><th className="px-2 py-2 text-right">Collected</th><th className="px-2 py-2 text-right">Still to plan</th></tr>
                </thead>
                <tbody className="divide-y divide-surface-container-highest">
                  {team.fos.map((f) => (
                    <tr key={f.employee_id}>
                      <td className="px-2 py-2 font-semibold">{f.employee_name}</td>
                      <td className="px-2 py-2 text-right">{f.target.set ? formatCurrency(f.target.sales_goal) : '—'}</td>
                      <td className="px-2 py-2 text-right">{formatCurrency(f.actual.sales_achieved)}{f.sales_pct != null ? <span className="ml-1 text-on-surface-variant">({f.sales_pct}%)</span> : null}</td>
                      <td className="px-2 py-2 text-right">{f.target.set ? formatCurrency(f.target.collection_goal) : '—'}</td>
                      <td className="px-2 py-2 text-right">{formatCurrency(f.actual.collection_achieved)}{f.collection_pct != null ? <span className="ml-1 text-on-surface-variant">({f.collection_pct}%)</span> : null}</td>
                      <td className="px-2 py-2 text-right">{!f.target.set ? 'no target' : f.outlet_planning.over_planned ? <span className="font-semibold text-rose-700" title={f.flags?.map((x) => x.message).join(' ')}>over-planned - fix outlets</span> : f.outlet_planning.complete ? <span className="text-emerald-700">fully planned</span> : formatCurrency(f.outlet_planning.still_to_plan_sales)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </DashSection>
      );
    },
    today_field: () => fieldOverview ? (
      <DashSection key="today_field" id="today_field" title="Today in the field"
                   subtitle={`${fieldOverview.employees_active} active now · ${fieldOverview.employees_started} of ${fieldOverview.total_employees} started their day`}
                   actions={(
                     <>
                       <div className="flex items-center gap-1.5 rounded-lg border border-outline-variant bg-surface px-2.5 py-1">
                         <Calendar className="h-3.5 w-3.5 text-on-surface-variant" />
                         <input type="date" aria-label="Work date" value={selectedWorkDate} onChange={(e) => setSelectedWorkDate(e.target.value)}
                                className="bg-transparent text-xs font-semibold text-on-surface focus:outline-none" />
                         {selectedWorkDate !== todayStr && <button type="button" onClick={() => setSelectedWorkDate(todayStr)} className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-bold text-primary">Today</button>}
                       </div>
                       <Button size="sm" variant="outline" onClick={() => navigate('/daily-logs')}>Daily logs</Button>
                     </>
                   )}>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div className="rounded-xl bg-surface-container-low p-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Field team</div>
            <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
              <span>Started <b className="float-right">{fieldOverview.employees_started}</b></span>
              <span>Active now <b className="float-right text-emerald-700">{fieldOverview.employees_active}</b></span>
              <span>Day ended <b className="float-right">{fieldOverview.employees_completed}</b></span>
              <span>Not started <b className="float-right text-on-surface-variant">{fieldOverview.employees_not_started}</b></span>
            </div>
          </div>
          <button type="button" onClick={() => navigate('/visits')} className="rounded-xl bg-surface-container-low p-3 text-left hover:bg-surface-container">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Visits</div>
            <div className="mt-1 text-xl font-bold">{fieldOverview.completed_visits} <span className="text-sm font-normal text-on-surface-variant">of {fieldOverview.total_visits} done</span></div>
            <div className="mt-1 text-xs text-on-surface-variant">{fieldOverview.planned_visits} planned · {fieldOverview.adhoc_visits} ad-hoc</div>
          </button>
          <button type="button" onClick={() => navigate('/payments')} className="rounded-xl bg-surface-container-low p-3 text-left hover:bg-surface-container">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Collections submitted</div>
            <div className="mt-1 text-xl font-bold">{formatCurrency(fieldOverview.total_collections_amount)}</div>
            <div className="mt-1 text-xs text-on-surface-variant">{formatCurrency(fieldOverview.collections_verified)} verified · {formatCurrency(fieldOverview.collections_pending_verification)} to verify</div>
          </button>
        </div>
      </DashSection>
    ) : null,
    brands: () => dashboardBI ? (
      <DashSection key="brands" id="brands" title="Brand performance" subtitle={brandScopeNote(includeInactiveBrands, dashboardBI.hidden_brands)}
                   actions={<Button size="sm" variant="ghost" onClick={() => navigate('/analytics?tab=brands')}>Brand charts</Button>}>
        {dashboardBI.brand_breakdown.length === 0 ? <p className="text-sm text-on-surface-variant">No brand figures for these filters.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="brand-table">
              <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr><th className="px-2 py-2 text-left">Brand</th><th className="px-2 py-2 text-right">Outlets</th><th className="px-2 py-2 text-left w-1/4">Share of sales</th>
                  <th className="px-2 py-2 text-right">Sales</th><th className="px-2 py-2 text-right">Collected</th><th className="px-2 py-2 text-right">Outstanding</th><th className="px-2 py-2 text-right">Over 90 days</th></tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {(() => {
                  const total = dashboardBI.brand_breakdown.reduce((s, b) => s + Number(b.sales || 0), 0);
                  return dashboardBI.brand_breakdown.map((b) => {
                    const share = total > 0 ? (Number(b.sales || 0) / total) * 100 : 0;
                    return (
                      <tr key={b.brand} className="cursor-pointer hover:bg-surface-container-low" onClick={() => setDrilldownRow(b)}>
                        <td className="px-2 py-2 font-semibold text-primary">{b.brand}</td>
                        <td className="px-2 py-2 text-right">{b.outlets_count}</td>
                        <td className="px-2 py-2"><div className="flex items-center gap-2"><div className="h-1.5 flex-1 rounded-full bg-surface-container-highest"><div className="h-1.5 rounded-full bg-primary" style={{ width: `${share}%` }} /></div><span className="w-10 text-right text-on-surface-variant">{share.toFixed(0)}%</span></div></td>
                        <td className="px-2 py-2 text-right tabular-nums">{formatCurrency(b.sales)}</td>
                        <td className="px-2 py-2 text-right tabular-nums">{formatCurrency(b.collection)}</td>
                        <td className="px-2 py-2 text-right tabular-nums">{formatCurrency(b.market_outstanding)}</td>
                        <td className="px-2 py-2 text-right tabular-nums text-error">{formatCurrency(b.bucket_gt_90)}</td>
                      </tr>
                    );
                  });
                })()}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] text-on-surface-variant">Click a brand for its ageing breakdown.</p>
          </div>
        )}
      </DashSection>
    ) : null,
    ageing: () => dashboardBI ? (
      <DashSection key="ageing" id="ageing" title="Outstanding by age" subtitle="Unpaid money by age of the bill. Click an age to filter the whole dashboard; click again to clear.">
        <p className="mb-3 text-[11px] text-on-surface-variant" data-testid="ageing-explainer">{dashboardBI.ageing_basis || AGEING_EXPLAINER}</p>
        {selectedAgeingBucket !== 'ALL' && (
          <div role="status" className="mb-3 flex items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary-container/30 px-3 py-1.5 text-xs text-on-surface">
            <span>Showing only money aged <strong>{ageingLabel(selectedAgeingBucket)}</strong> on every card, chart and table.</span>
            <button type="button" onClick={() => setSelectedAgeingBucket('ALL')} className="font-semibold text-primary hover:underline">Clear</button>
          </div>
        )}
        <div className="space-y-1.5" role="group" aria-label="Ageing buckets">
          {AGEING_BUCKETS.map(({ key: bucket, label }) => {
            const amount = dashboardBI.ageing_distribution[bucket] ?? '0';
            const totalOS = parseFloat(dashboardBI.kpis.total_market_outstanding || '0');
            const percent = totalOS > 0 ? Math.min(100, Math.round((parseFloat(amount || '0') / totalOS) * 100)) : 0;
            const critical = bucket === '>90' || bucket === '75-90';
            const active = selectedAgeingBucket === bucket;
            const dimmed = selectedAgeingBucket !== 'ALL' && !active;
            return (
              <button type="button" key={bucket} data-testid={`ageing-bucket-${bucket}`} aria-pressed={active}
                      title={active ? 'Click to clear this filter' : `Show only money aged ${label}`} onClick={() => toggleAgeingBucket(bucket)}
                      className={`w-full space-y-1 rounded-lg border px-2 py-1.5 text-left transition-colors focus:outline-none focus:ring-2 focus:ring-primary-container/40 ${active ? 'border-primary bg-primary-container/30' : 'border-transparent hover:bg-surface-container-low'} ${dimmed ? 'opacity-60' : ''}`}>
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-on-surface">{label}</span>
                  <span className={`font-bold tabular-nums ${critical ? 'text-error' : 'text-primary'}`}>{formatCurrency(amount)} ({percent}%)</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-surface-container-highest">
                  <div className={`h-full rounded-full ${bucket === '>90' ? 'bg-error' : bucket === '75-90' ? 'bg-error/70' : bucket === '60-75' || bucket === '45-60' ? 'bg-amber-500' : 'bg-primary'}`} style={{ width: `${percent}%` }} />
                </div>
              </button>
            );
          })}
        </div>
      </DashSection>
    ) : null,
    top_fos: () => dashboardBI ? (
      <DashSection key="top_fos" id="top_fos" title="Top field officers" subtitle="Sales and outstanding of the outlets assigned to each officer"
                   actions={<Button size="sm" variant="ghost" onClick={() => navigate('/analytics?tab=team')}>Compare with last month</Button>}>
        <div className="max-h-[340px] overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface text-[10px] uppercase tracking-wider text-on-surface-variant">
              <tr><th className="px-2 py-2 text-left">Field officer</th><th className="px-2 py-2 text-left">Brand</th><th className="px-2 py-2 text-right">Outlets</th><th className="px-2 py-2 text-right">Sales</th><th className="px-2 py-2 text-right">Outstanding</th></tr>
            </thead>
            <tbody className="divide-y divide-surface-container-highest">
              {dashboardBI.fos_breakdown.slice(0, 8).map((fos, idx) => (
                <tr key={idx} className="cursor-pointer hover:bg-surface-container-low" onClick={() => setDrilldownRow(fos)}>
                  <td className="px-2 py-2 font-semibold text-primary">{fos.dimension_name}</td>
                  <td className="px-2 py-2 text-on-surface-variant">{fos.brand}</td>
                  <td className="px-2 py-2 text-right">{fos.outlets_count}</td>
                  <td className="px-2 py-2 text-right tabular-nums">{formatCurrency(fos.sales)}</td>
                  <td className="px-2 py-2 text-right tabular-nums">{formatCurrency(fos.market_outstanding)}</td>
                </tr>
              ))}
              {dashboardBI.fos_breakdown.length === 0 && <tr><td colSpan={5} className="px-2 py-4 text-center text-on-surface-variant">No field officer figures for these filters.</td></tr>}
            </tbody>
          </table>
        </div>
      </DashSection>
    ) : null,
    exceptions: () => (
      <DashSection key="exceptions" id="exceptions" title="Field exceptions to review" subtitle="GPS, breakdown or closed-outlet reports filed by field staff">
        {exceptions.length === 0 ? <p className="text-sm text-on-surface-variant">Nothing to review.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr><th className="px-2 py-2 text-left">When</th><th className="px-2 py-2 text-left">Employee</th><th className="px-2 py-2 text-left">Outlet</th><th className="px-2 py-2 text-left">Type</th>
                  <th className="px-2 py-2 text-left">Description</th><th className="px-2 py-2 text-center">Status</th><th className="px-2 py-2 text-right">Action</th></tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {exceptions.map((exc) => (
                  <tr key={exc.id} className="hover:bg-surface-container-low">
                    <td className="px-2 py-2 text-on-surface-variant">{formatIstDateTime(exc.created_at)}</td>
                    <td className="px-2 py-2 font-semibold text-primary">{exc.employee_name || '-'}</td>
                    <td className="px-2 py-2">{exc.customer_name || '-'}</td>
                    <td className="px-2 py-2"><span className="rounded bg-surface-container-high px-2 py-0.5 text-[10px] font-semibold">{exc.exception_type}</span></td>
                    <td className="max-w-xs truncate px-2 py-2 text-on-surface-variant">{exc.description}</td>
                    <td className="px-2 py-2 text-center"><StatusBadge status={exc.status} size="sm" /></td>
                    <td className="px-2 py-2 text-right">
                      {exc.status === 'PENDING_REVIEW' && (
                        <div className="flex items-center justify-end gap-1">
                          <button onClick={() => handleReviewException(exc.id, 'APPROVED')} className="rounded bg-primary-container p-1 text-on-primary-container hover:opacity-90" title="Approve Exception"><Check className="h-4 w-4" /></button>
                          <button onClick={() => handleReviewException(exc.id, 'REJECTED')} className="rounded bg-error-container p-1 text-on-error-container hover:opacity-90" title="Reject Exception"><X className="h-4 w-4" /></button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DashSection>
    ),
    recent_visits: () => (
      <DashSection key="recent_visits" id="recent_visits" title={isAdmin ? 'Recent visits' : "Today's Visits"} subtitle="Visit status and check-in time"
                   actions={<Button variant="ghost" size="sm" icon={ArrowUpRight} onClick={() => navigate('/visits')}>View all</Button>}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
              <tr><th className="px-3 py-2">Outlet</th><th className="px-3 py-2">Scheduled</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Check-in</th></tr>
            </thead>
            <tbody className="divide-y divide-surface-container-highest">
              {isLoading ? Array.from({ length: 3 }).map((_, i) => (
                <tr key={i} className="animate-pulse"><td colSpan={4} className="px-3 py-3"><div className="h-4 w-3/4 rounded bg-surface-container-high" /></td></tr>
              )) : recentOps.length === 0 ? (
                <tr><td colSpan={4} className="px-3 py-6 text-center text-xs text-on-surface-variant">{isAdmin ? 'No visit activity recorded.' : 'Nothing scheduled for today. Enjoy the breather.'}</td></tr>
              ) : recentOps.map((visit) => (
                <tr key={visit.id} onClick={() => navigate(`/visits/${visit.id}`)} className="cursor-pointer hover:bg-surface-container-low">
                  <td className="px-3 py-2.5 font-semibold text-primary">{visit.customer_name || customers.find((c) => c.id === visit.customer_id)?.name || `Customer #${visit.customer_id.substring(0, 8)}`}</td>
                  <td className="px-3 py-2.5 text-xs text-on-surface-variant">{formatIstDateTime(visit.scheduled_at)} IST</td>
                  <td className="px-3 py-2.5"><StatusBadge status={visit.status} size="sm" /></td>
                  <td className="px-3 py-2.5 text-xs text-on-surface-variant">{visit.check_in_at ? `${formatIstDateTime(visit.check_in_at)} IST` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </DashSection>
    ),
    my_outlet_targets: () => (
      <DashSection key="my_outlet_targets" id="my_outlet_targets" title="My outlet targets" subtitle="Your outlets this month: target vs actual from Tally"
                   actions={<Button size="sm" variant="outline" onClick={() => navigate('/targets')}>Plan my outlets</Button>}>
        {outletRows.length === 0 ? <p className="text-sm text-on-surface-variant">No outlet targets yet - split your monthly target across your outlets in Monthly Targets.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="my-outlet-targets">
              <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr><th className="px-2 py-2 text-left">Outlet</th><th className="px-2 py-2 text-right">Sales target</th><th className="px-2 py-2 text-right">Sales actual</th><th className="px-2 py-2 text-right">Collection target</th><th className="px-2 py-2 text-right">Collected</th></tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {outletRows.slice(0, 10).map((r) => (
                  <tr key={r.id}>
                    <td className="px-2 py-2 font-semibold">{r.outlet_name}</td>
                    <td className="px-2 py-2 text-right">{formatCurrency(r.sales_target)}</td>
                    <td className="px-2 py-2 text-right">{formatCurrency(r.sales_achieved)}{r.sales_pct != null ? <span className="ml-1 text-on-surface-variant">({r.sales_pct}%)</span> : null}</td>
                    <td className="px-2 py-2 text-right">{formatCurrency(r.total_collection_target)}</td>
                    <td className="px-2 py-2 text-right">{formatCurrency(r.collection_achieved)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DashSection>
    ),
    shortcuts: () => (
      <DashSection key="shortcuts" id="shortcuts" title="Shortcuts">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {(isAdmin
            ? [['Visit dispatch', '/visits'], ['Reports & Collections', '/reports'], ['Statistics & Analytics', '/analytics'], ['Live map', '/map']]
            : [['My visits', '/visits'], ['Visit planning', '/visit-planning'], ['Monthly targets', '/targets']]
          ).map(([label, to]) => (
            <button key={to} type="button" onClick={() => navigate(to)}
                    className="flex items-center justify-between rounded-lg border border-outline-variant bg-surface-container-low px-3 py-2.5 text-left text-sm font-semibold text-primary hover:border-primary">
              {label}<ArrowUpRight className="h-4 w-4" />
            </button>
          ))}
        </div>
      </DashSection>
    ),
  };

  // Sections that read well side by side share a row when both are visible next to each other.
  const PAIRS = new Set(['ageing', 'top_fos', 'brands']);
  const renderSections = () => {
    const out: React.ReactNode[] = [];
    const ids = visibleSections.filter((id) => sectionViews[id]);
    for (let i = 0; i < ids.length; i++) {
      const a = ids[i], b = ids[i + 1];
      if (PAIRS.has(a) && b && PAIRS.has(b) && a !== 'brands' && b !== 'brands') {
        out.push(<div key={`${a}+${b}`} className="grid grid-cols-1 gap-6 xl:grid-cols-2">{sectionViews[a]()}{sectionViews[b]()}</div>);
        i++;
      } else {
        out.push(sectionViews[a]());
      }
    }
    return out;
  };

  const title = isAdmin ? 'Dashboard' : role === 'TEAM_LEADER' ? 'My Team & Day' : 'My Day';

  return (
    <div className="space-y-6">
      <PageHeader
        title={title}
        subtitle={isAdmin ? 'Business performance, money owed and today in the field - at a glance.' : role === 'TEAM_LEADER' ? "Your team's targets and your own visits today." : "Today's visits, collections and your targets."}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {role && (
              <Button variant={dash.editing ? 'secondary' : 'outline'} size="sm" icon={Settings2} onClick={dash.editing ? dash.cancel : dash.start}>
                {dash.editing ? 'Close customise' : 'Customise Dashboard'}
              </Button>
            )}
            <Button variant="outline" size="sm" icon={RefreshCw} onClick={fetchData} isLoading={isLoading}>Refresh</Button>
            {isAdmin && (
              <>
                <Button variant="outline" size="sm" icon={FileSpreadsheet} onClick={handleExportExcel} disabled={isLoading || isExporting}>Export Excel</Button>
                <Button variant="outline" size="sm" icon={Download} onClick={handleExportPDF} disabled={isLoading || isExporting}>Export PDF</Button>
                <Button variant="secondary" size="sm" icon={Plus} onClick={() => navigate('/visits')}>New Dispatch</Button>
              </>
            )}
          </div>
        }
      />

      {error && <ErrorBanner message={error} onRetry={fetchData} onDismiss={() => setError(null)} />}
      {actionSuccess && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
          <CheckCircle2 className="h-5 w-5 text-emerald-600" />{actionSuccess}
        </div>
      )}

      {/* "Needs attention" items are shown in the notifications bell (header), not here. */}

      {dash.editing && role && dash.draft && (
        <CustomisePanel role={role} draft={dash.draft} onChange={dash.setDraft} onSave={() => void dash.save()} onCancel={dash.cancel}
                        onReset={() => void dash.reset()} busy={dash.busy} error={dash.error} />
      )}

      {/* Filters (admin): one compact bar */}
      {isAdmin && (
        <div className="space-y-3 rounded-2xl border border-outline-variant/60 bg-surface-container-lowest p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Filter className="h-4 w-4 text-primary" />
              <span className="text-xs font-bold uppercase tracking-wider text-primary">Filters</span>
              <span className="text-xs text-on-surface-variant" data-testid="data-scope">
                Showing:{' '}
                <span className="font-semibold text-on-surface">
                  {selectedMonth === 'ALL' ? 'Current Live Data' : selectedHistoryLabel ? `History · ${selectedHistoryLabel}`
                    : splitMulti(selectedMonth).map((v) => periodFilterOptions.find((o) => o.value === v)?.label ?? v).join(', ')}
                </span>
                {dashboardBI && (
                  <span className="ml-1">· {dashboardBI.data_source === 'SNAPSHOT'
                    ? `Monthly snapshot${dashboardBI.as_of_date ? ` (as of ${formatIstDate(dashboardBI.as_of_date)})` : ''}`
                    : `Live from Tally, outstanding as of ${formatIstDate(dashboardBI.as_of_date || new Date())} (IST)`}</span>
                )}
              </span>
            </div>
            <div className="flex items-center gap-3">
              <BrandScopeToggle includeInactive={includeInactiveBrands}
                                onChange={(v) => { setIncludeInactiveBrands(v); if (!v) setSelectedBrand('ALL'); }} hiddenBrands={dashboardBI?.hidden_brands} />
              <button type="button" onClick={() => setShowMoreFilters((v) => !v)} className="text-xs font-semibold text-primary hover:underline" aria-expanded={showMoreFilters}>
                {showMoreFilters ? 'Fewer filters' : 'More filters'}
              </button>
              <button type="button" onClick={resetBiFilters} className="flex items-center gap-1 text-xs uppercase tracking-wider text-on-surface-variant hover:text-primary">
                <RefreshCw className="h-3 w-3" /> Reset
              </button>
            </div>
          </div>
          <p data-testid="brand-scope-note" className="text-[11px] text-on-surface-variant">{brandScopeNote(includeInactiveBrands, dashboardBI?.hidden_brands)}</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <MultiSelectFilter testId="filter-period" label="Period / Month" allLabel="Current Live Data" options={periodFilterOptions}
                               value={splitMulti(selectedMonth)} onChange={(v) => setSelectedMonth(joinMulti(v))} />
            <MultiSelectFilter testId="filter-brand" label="Brand" allLabel="All Brands" options={brandFilterOpts}
                               value={splitMulti(selectedBrand)} onChange={(v) => setSelectedBrand(joinMulti(v))} />
            <MultiSelectFilter testId="filter-fos" label="FOS / Field Officer" allLabel={`All Field Officers (${fosFilterOptions.length})`} options={fosFilterOptions}
                               value={splitMulti(selectedEmployeeId)} onChange={(v) => setSelectedEmployeeId(joinMulti(v))} />
          </div>
          {(showMoreFilters || selectedZoneId !== 'ALL' || selectedAreaId !== 'ALL' || selectedAgeingBucket !== 'ALL') && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="dash-zone" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-on-surface">Zone (Territory)</label>
                <select id="dash-zone" className={SELECT} value={selectedZoneId} onChange={(e) => { setSelectedZoneId(e.target.value); setSelectedAreaId('ALL'); }}>
                  <option value="ALL">All Zones ({territories.length})</option>
                  {territories.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="dash-area" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-on-surface">Area</label>
                <select id="dash-area" className={SELECT} value={selectedAreaId} onChange={(e) => setSelectedAreaId(e.target.value)}>
                  <option value="ALL">All Areas ({availableAreas.length})</option>
                  {availableAreas.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="dash-ageing" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-on-surface">Overdue Ageing</label>
                <select id="dash-ageing" className={SELECT} value={selectedAgeingBucket} onChange={(e) => setSelectedAgeingBucket(e.target.value)}>
                  <option value="ALL">All Ageing Buckets</option>
                  {AGEING_BUCKETS.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}
                </select>
              </div>
            </div>
          )}
        </div>
      )}

      {isAdmin && (dashboardBI?.is_history || selectedHistoryLabel) && (
        <div role="status" data-testid="history-banner" className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <span className="font-semibold">📜 History (read-only) · {selectedHistoryLabel || dashboardBI?.period}.</span>{' '}
          Sales, collections and invoices of this past financial year, from Tally. Outstanding and ageing show what is
          still open today from these invoices. Current Live Data, monthly closing and current outstanding / overdue are
          not affected. Choose “Current Live Data” to return.
        </div>
      )}

      {/* Headline cards (customisable) */}
      {visibleKpis.length > 0 && (
        <div className={`grid grid-cols-1 gap-4 sm:grid-cols-2 ${visibleKpis.length >= 4 ? 'lg:grid-cols-4' : (['', 'lg:grid-cols-1', 'lg:grid-cols-2', 'lg:grid-cols-3'][visibleKpis.length] || '')} ${visibleKpis.length >= 6 ? '2xl:grid-cols-6' : ''}`} data-testid="kpi-grid">
          {visibleKpis.map((id) => kpiCards[id]?.())}
        </div>
      )}

      {/* Sections (customisable) */}
      {renderSections()}

      {role && dash.loaded && visibleKpis.length === 0 && visibleSections.length === 0 && (
        <p className="rounded-xl border border-dashed border-outline-variant p-6 text-center text-sm text-on-surface-variant">
          Everything is hidden. Use <b>Customise Dashboard</b> to choose what to show, or reset to the default layout.
        </p>
      )}


      {/* Drilldown Modal */}
      {drilldownRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-on-surface/50 backdrop-blur-xs">
          <div className="bg-surface border border-surface-container-highest rounded-2xl max-w-lg w-full p-6 space-y-4 shadow-2xl text-on-surface">
            <div className="flex items-center justify-between border-b border-surface-container-highest pb-3">
              <h3 className="font-headline-sm text-base font-bold text-primary flex items-center gap-2">
                <Eye className="w-5 h-5 text-secondary-container" />
                {drilldownRow.brand} - {drilldownRow.dimension_name}
              </h3>
              <button
                onClick={() => setDrilldownRow(null)}
                className="p-1 text-on-surface-variant hover:text-on-surface rounded-lg cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded-lg bg-surface-container-low border border-surface-container-highest">
                <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block">Outlets Count</span>
                <span className="font-headline-sm text-base font-bold text-primary">{drilldownRow.outlets_count}</span>
              </div>
              <div className="p-3 rounded-lg bg-surface-container-low border border-surface-container-highest">
                <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block">Sales Amount</span>
                <span className="font-headline-sm text-base font-bold text-primary">{formatCurrency(drilldownRow.sales)}</span>
              </div>
              <div className="p-3 rounded-lg bg-surface-container-low border border-surface-container-highest">
                <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block">Collections Realized</span>
                <span className="font-headline-sm text-base font-bold text-primary">{formatCurrency(drilldownRow.collection)}</span>
              </div>
              <div className="p-3 rounded-lg bg-surface-container-low border border-surface-container-highest">
                <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block">Market Outstanding</span>
                <span className="font-headline-sm text-base font-bold text-primary">{formatCurrency(drilldownRow.market_outstanding)}</span>
              </div>
            </div>

            <div className="pt-2 border-t border-surface-container-highest">
              <span className="font-label-md text-xs uppercase tracking-wider font-semibold text-on-surface-variant block mb-2">Ageing Buckets:</span>
              <div className="grid grid-cols-3 gap-2 text-xs font-mono">
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">&lt;15d: {formatCurrency(drilldownRow.bucket_lt_15)}</div>
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">15-30d: {formatCurrency(drilldownRow.bucket_15_30)}</div>
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">30-45d: {formatCurrency(drilldownRow.bucket_30_45)}</div>
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">45-60d: {formatCurrency(drilldownRow.bucket_45_60)}</div>
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">60-75d: {formatCurrency(drilldownRow.bucket_60_75)}</div>
                <div className="p-2 rounded bg-surface-container-low border border-surface-container-highest">&gt;90d: <span className="text-error font-bold">{formatCurrency(drilldownRow.bucket_gt_90)}</span></div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" size="sm" onClick={() => setDrilldownRow(null)}>
                Close
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setDrilldownRow(null);
                  navigate('/reports');
                }}
              >
                Open Full Report
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Monthly Close Review & Confirmation Modal */}
      {reviewPeriod && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-scrim/60 backdrop-blur-xs animate-in fade-in duration-200">
          <div className="bg-surface rounded-2xl border border-outline-variant/60 shadow-xl max-w-xl w-full p-6 space-y-5 animate-in zoom-in-95 duration-200">
            <div className="flex items-center justify-between pb-3 border-b border-outline-variant/40">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-primary/10 text-primary rounded-lg">
                  <Lock className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-headline-sm text-base font-bold text-on-surface">
                    {reviewPeriod.period_name} — Month Close Review
                  </h3>
                  <span className="font-caption text-xs text-on-surface-variant">
                    Review operational and financial aggregates before locking the accounting period.
                  </span>
                </div>
              </div>
              <button
                onClick={() => {
                  setReviewPeriod(null);
                  setReviewSummary(null);
                }}
                className="p-1 rounded-lg text-on-surface-variant hover:text-on-surface hover:bg-surface-container-high transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {isReviewLoading ? (
              <div className="py-8 text-center text-on-surface-variant text-sm flex items-center justify-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin text-primary" />
                Loading period review summary...
              </div>
            ) : reviewSummary ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  <div className="p-3 bg-surface-container-low rounded-xl border border-outline-variant/30 text-center">
                    <span className="text-[10px] uppercase font-bold tracking-wider text-on-surface-variant block">Completed Visits</span>
                    <p className="text-base font-bold text-primary mt-1">{reviewSummary.visits_completed}</p>
                    <span className="text-[10px] text-on-surface-variant">{reviewSummary.visits_adhoc} ad-hoc</span>
                  </div>
                  <div className="p-3 bg-surface-container-low rounded-xl border border-outline-variant/30 text-center">
                    <span className="text-[10px] uppercase font-bold tracking-wider text-on-surface-variant block">Collections</span>
                    <p className="text-base font-bold text-emerald-600 mt-1">{formatCurrency(reviewSummary.collections_submitted_amount)}</p>
                    <span className="text-[10px] text-on-surface-variant">{formatCurrency(reviewSummary.collections_verified_amount)} verified</span>
                  </div>
                  <div className="p-3 bg-surface-container-low rounded-xl border border-outline-variant/30 text-center">
                    <span className="text-[10px] uppercase font-bold tracking-wider text-on-surface-variant block">Market Outstanding</span>
                    <p className="text-base font-bold text-amber-600 mt-1">{formatCurrency(reviewSummary.total_outstanding)}</p>
                    <span className="text-[10px] text-on-surface-variant">{reviewSummary.total_invoices_count} invoices</span>
                  </div>
                </div>

                <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-on-surface space-y-1.5">
                  <p className="font-bold flex items-center gap-1 text-amber-800 dark:text-amber-300">
                    <AlertTriangle className="w-4 h-4 text-amber-600" />
                    Important Financial Lock Notice:
                  </p>
                  <p className="text-on-surface-variant leading-relaxed">
                    After closing <strong>{reviewPeriod.period_name}</strong>, new financial transactions (collections, invoices) cannot be backdated into this month. Any future payments collected for {reviewPeriod.period_name} invoices will be recorded in the open month.
                  </p>
                </div>
              </div>
            ) : null}

            <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-outline-variant/40">
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setReviewPeriod(null);
                  setReviewSummary(null);
                }}
                disabled={isFinalizingPeriod}
              >
                Cancel
              </Button>
              <Button
                variant="secondary"
                size="sm"
                icon={Lock}
                onClick={handleConfirmCloseMonth}
                isLoading={isFinalizingPeriod}
                disabled={isReviewLoading}
              >
                Close &amp; Lock {reviewPeriod.period_name}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
