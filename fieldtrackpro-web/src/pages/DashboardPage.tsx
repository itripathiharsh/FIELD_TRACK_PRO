import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Users,
  Building2,
  CalendarCheck,
  ShieldCheck,
  AlertOctagon,
  ArrowUpRight,
  Plus,
  RefreshCw,
  TrendingUp,
  DollarSign,
  AlertTriangle,
  FileSpreadsheet,
  Download,
  Filter,
  CheckCircle2,
  Clock,
  Check,
  X,
  ChevronRight,
  Eye,
  Calendar,
  Bell,
  ArrowRight,
  Lock,
} from 'lucide-react';
import { MetricCard } from '../components/ui/MetricCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { PageHeader } from '../components/ui/PageHeader';
import { Card, CardHeader, CardTitle, CardSubtitle } from '../components/ui/Card';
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
import { generatePDFContent } from '../utils/pdf-report';
import { formatMoney as formatCurrency } from '../utils/money';
import { formatIstDate, formatIstDateTime, istToday } from '../utils/ist';
import { MultiSelectFilter } from '../components/filters/MultiSelectFilter';
import { BrandScopeToggle } from '../components/filters/BrandScopeToggle';
import { TargetOverview } from '../components/targets/TargetOverview';
import type { TargetSummary } from '../types';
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

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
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
  const [isMonthAlertDismissed, setIsMonthAlertDismissed] = useState<boolean>(false);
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
      .then((r) => live && setTargetSummary(r))
      .catch(() => live && setTargetSummary(null));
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

  return (
    <div className="space-y-6">
      <PageHeader
        title={isAdmin ? 'Executive Dashboard & BI' : 'My Day'}
        subtitle={
          isAdmin
            ? 'Unified business intelligence, real multi-brand analytics, and live field operations command center.'
            : "Today's assigned visits, collections, and check-in status."
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              icon={RefreshCw}
              onClick={fetchData}
              isLoading={isLoading}
            >
              Sync
            </Button>
            {isAdmin && (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  icon={FileSpreadsheet}
                  onClick={handleExportExcel}
                  disabled={isLoading || isExporting}
                >
                  Export Excel
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  icon={Download}
                  onClick={handleExportPDF}
                  disabled={isLoading || isExporting}
                >
                  Export PDF
                </Button>
                <Button variant="secondary" size="sm" icon={Plus} onClick={() => navigate('/visits')}>
                  New Dispatch
                </Button>
              </>
            )}
          </div>
        }
      />

      {error && <ErrorBanner message={error} onRetry={fetchData} onDismiss={() => setError(null)} />}
      {actionSuccess && (
        <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm flex items-center gap-2">
          <CheckCircle2 className="w-5 h-5 text-emerald-600" />
          {actionSuccess}
        </div>
      )}

      {/* 1st-of-Month Admin Alert Banner */}
      {isAdmin && pendingClosePeriod && !isMonthAlertDismissed && (
        <div className="p-4 rounded-xl bg-gradient-to-r from-amber-500/15 via-primary/10 to-amber-500/5 border border-amber-500/30 dark:border-amber-500/40 shadow-sm flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 animate-in fade-in slide-in-from-top-2 duration-300">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-amber-500/20 text-amber-700 dark:text-amber-300 rounded-lg shrink-0 mt-0.5">
              <Calendar className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-headline-sm text-sm font-bold text-on-surface">
                  Monthly Close Required
                </span>
                <span className="px-2 py-0.5 text-[10px] uppercase font-bold tracking-wider rounded-full bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-300 border border-amber-300 dark:border-amber-700">
                  Action Item
                </span>
              </div>
              <p className="font-caption text-xs text-on-surface-variant mt-0.5">
                {currentOpenPeriod ? `${currentOpenPeriod.period_name} is now active.` : 'New accounting period is open.'}{' '}
                <strong className="text-on-surface">{pendingClosePeriod.period_name}</strong> is ready for review and closing.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 self-end sm:self-auto shrink-0">
            <Button
              size="sm"
              variant="outline"
              onClick={() => handleOpenPeriodReview(pendingClosePeriod)}
              className="text-xs"
            >
              Review {pendingClosePeriod.period_name}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              icon={Lock}
              onClick={() => handleOpenPeriodReview(pendingClosePeriod)}
              className="text-xs"
            >
              Close &amp; Lock
            </Button>
            <button
              onClick={() => setIsMonthAlertDismissed(true)}
              aria-label="Dismiss monthly close alert"
              className="p-1.5 text-on-surface-variant hover:text-on-surface hover:bg-surface-container rounded-lg transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Zero Visits Planned for Today (Phase 2E) - Informational & Neutral */}
      {!isAdmin && totalVisits === 0 && !isLoading && (
        <div className="p-4 rounded-2xl bg-surface-container-low border border-outline-variant/60 shadow-xs flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 animate-in fade-in slide-in-from-top-2 duration-300">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-primary/10 text-primary rounded-xl shrink-0 mt-0.5">
              <Calendar className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-headline-sm text-sm font-bold text-on-surface">
                  No visits planned for today
                </span>
                <span className="px-2 py-0.5 text-[10px] uppercase font-bold tracking-wider rounded-full bg-surface-container-high text-on-surface-variant border border-outline-variant/40">
                  Information
                </span>
              </div>
              <p className="font-caption text-xs text-on-surface-variant mt-0.5">
                Zero planned visits is completely valid. You can leave today open for desk work or organize your customer visits in Visit Planning.
              </p>
            </div>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => navigate('/visit-planning')}
            className="text-xs shrink-0 self-end sm:self-auto"
          >
            Open Visit Planning
          </Button>
        </div>
      )}

      {/* Missed Planned Visits Alert (Phase 2E) - Prompt Employee to Review/Reschedule */}
      {!isAdmin && employeeAnalytics && employeeAnalytics.missed > 0 && !isLoading && (
        <div className="p-4 rounded-2xl bg-rose-50/80 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/50 shadow-xs flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 animate-in fade-in slide-in-from-top-2 duration-300">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-rose-100 dark:bg-rose-900/50 text-rose-700 dark:text-rose-300 rounded-xl shrink-0 mt-0.5">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-headline-sm text-sm font-bold text-rose-950 dark:text-rose-100">
                  Planned visit{employeeAnalytics.missed > 1 ? 's' : ''} missed
                </span>
                <span className="px-2 py-0.5 text-[10px] uppercase font-bold tracking-wider rounded-full bg-rose-200/60 dark:bg-rose-900/60 text-rose-800 dark:text-rose-300 border border-rose-300/50">
                  Attention Required
                </span>
              </div>
              <p className="font-caption text-xs text-rose-800/90 dark:text-rose-300/90 mt-0.5">
                You have {employeeAnalytics.missed} planned visit{employeeAnalytics.missed > 1 ? 's' : ''} that were not completed. Review and reschedule them in Visit Planning to ensure customer coverage.
              </p>
            </div>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => navigate('/visit-planning')}
            className="text-xs shrink-0 self-end sm:self-auto border-rose-300 text-rose-800 hover:bg-rose-100 dark:border-rose-800 dark:text-rose-200"
          >
            Review Missed Visits
          </Button>
        </div>
      )}

      {/* Tally Prime Dynamic Data Integrity & Freshness Banner */}
      {tallyStatus && (
        <div className="p-3.5 rounded-xl bg-surface-container-low border border-outline-variant/60 shadow-xs flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className={`p-2 rounded-lg shrink-0 ${
              tallyStatus.is_connected || tallyStatus.agent_status === 'ONLINE'
                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                : 'bg-amber-500/10 text-amber-600 dark:text-amber-400'
            }`}>
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-headline-sm text-xs font-bold text-on-surface">
                  Financial Source of Truth: Tally Prime
                </span>
                <span className={`px-2 py-0.5 text-[10px] uppercase font-bold tracking-wider rounded-full border flex items-center gap-1 ${
                  tallyStatus.is_connected || tallyStatus.agent_status === 'ONLINE'
                    ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-300 dark:border-emerald-800'
                    : 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-300 dark:border-amber-800'
                }`}>
                  <span className={`w-1.5 h-1.5 rounded-full ${
                    tallyStatus.is_connected || tallyStatus.agent_status === 'ONLINE'
                      ? 'bg-emerald-500 animate-pulse'
                      : 'bg-amber-500'
                  }`} />
                  {tallyStatus.is_connected || tallyStatus.agent_status === 'ONLINE' ? 'Sync Agent Online' : 'Agent Standby'}
                </span>
              </div>
              <p className="font-caption text-[11px] text-on-surface-variant mt-0.5">
                Company: <span className="font-semibold text-primary">{tallyStatus.tally_company_name || 'SGRG SERVICES (OPC) PRIVATE LIMITED'}</span>
                {' • '}Authoritative Invoices: <span className="font-semibold text-primary">{tallyStatus.total_invoices_synced.toLocaleString('en-IN')}</span>
                {' • '}Receipts: <span className="font-semibold text-primary">{tallyStatus.total_payments_synced.toLocaleString('en-IN')}</span>
                {tallyStatus.last_sync_at && (
                  <>
                    {' • '}Last Sync: <span className="font-semibold text-on-surface">{formatIstDateTime(tallyStatus.last_sync_at)} IST</span>
                  </>
                )}
              </p>
            </div>
          </div>
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => navigate('/settings')}
              className="text-xs shrink-0 self-end sm:self-auto"
            >
              Sync Health
            </Button>
          )}
        </div>
      )}

      {/* Global Filter Engine for Admin */}
      {isAdmin && (
        <Card variant="flat">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Filter className="w-4 h-4 text-primary" />
                <span className="font-label-md text-xs uppercase tracking-wider font-bold text-primary">
                  Dashboard BI Filter Engine
                </span>
              </div>
              <div className="flex items-center gap-3">
                <span className="font-caption text-xs text-on-surface-variant" data-testid="data-scope">
                  Data Scope:{' '}
                  <span className="font-semibold text-primary">
                    {selectedMonth === 'ALL'
                      ? 'Current Live Data'
                      : selectedHistoryLabel
                      ? `History · ${selectedHistoryLabel}`
                      : splitMulti(selectedMonth)
                          .map((v) => periodFilterOptions.find((o) => o.value === v)?.label ?? v)
                          .join(', ')}
                  </span>
                  {dashboardBI && (
                    <span className="ml-1">
                      ·{' '}
                      {dashboardBI.data_source === 'SNAPSHOT'
                        ? `Monthly snapshot${dashboardBI.as_of_date ? ` (as of ${formatIstDate(dashboardBI.as_of_date)})` : ''}`
                        : `Live from Tally, outstanding as of ${formatIstDate(dashboardBI.as_of_date || new Date())} (IST)`}
                    </span>
                  )}
                </span>
                <BrandScopeToggle
                  includeInactive={includeInactiveBrands}
                  onChange={(v) => {
                    setIncludeInactiveBrands(v);
                    if (!v) setSelectedBrand('ALL'); // a discontinued brand cannot stay selected in the active view
                  }}
                  hiddenBrands={dashboardBI?.hidden_brands}
                />
                <button
                  type="button"
                  onClick={resetBiFilters}
                  className="font-label-md text-xs uppercase tracking-wider text-on-surface-variant hover:text-primary flex items-center gap-1 transition-colors cursor-pointer"
                >
                  <RefreshCw className="w-3 h-3" /> Reset
                </button>
              </div>
            </div>
            <p data-testid="brand-scope-note" className="text-[11px] text-on-surface-variant">
              {brandScopeNote(includeInactiveBrands, dashboardBI?.hidden_brands)}
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
              {/* Period (multi-select) */}
              <MultiSelectFilter
                testId="filter-period"
                label="Period / Month"
                allLabel="Current Live Data"
                options={periodFilterOptions}
                value={splitMulti(selectedMonth)}
                onChange={(v) => setSelectedMonth(joinMulti(v))}
              />

              {/* Brand (multi-select) */}
              <MultiSelectFilter
                testId="filter-brand"
                label="Brand"
                allLabel="All Brands"
                options={brandFilterOpts}
                value={splitMulti(selectedBrand)}
                onChange={(v) => setSelectedBrand(joinMulti(v))}
              />

              {/* Zone */}
              <div>
                <label className="font-label-md text-xs text-on-surface uppercase tracking-wider block font-semibold mb-1">
                  Zone (Territory)
                </label>
                <select
                  className="w-full h-9 bg-surface border border-outline-variant rounded-lg px-2.5 py-1.5 text-xs text-on-surface font-body-md focus:outline-none focus:border-primary-container focus:ring-2 focus:ring-primary-container/20 transition-all"
                  value={selectedZoneId}
                  onChange={(e) => {
                    setSelectedZoneId(e.target.value);
                    setSelectedAreaId('ALL');
                  }}
                >
                  <option value="ALL">All Zones ({territories.length})</option>
                  {territories.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Area */}
              <div>
                <label className="font-label-md text-xs text-on-surface uppercase tracking-wider block font-semibold mb-1">
                  Area
                </label>
                <select
                  className="w-full h-9 bg-surface border border-outline-variant rounded-lg px-2.5 py-1.5 text-xs text-on-surface font-body-md focus:outline-none focus:border-primary-container focus:ring-2 focus:ring-primary-container/20 transition-all"
                  value={selectedAreaId}
                  onChange={(e) => setSelectedAreaId(e.target.value)}
                >
                  <option value="ALL">All Areas ({availableAreas.length})</option>
                  {availableAreas.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* FOS (multi-select) */}
              <MultiSelectFilter
                testId="filter-fos"
                label="FOS / Field Officer"
                allLabel={`All Field Officers (${fosFilterOptions.length})`}
                options={fosFilterOptions}
                value={splitMulti(selectedEmployeeId)}
                onChange={(v) => setSelectedEmployeeId(joinMulti(v))}
              />

              {/* Ageing */}
              <div>
                <label className="font-label-md text-xs text-on-surface uppercase tracking-wider block font-semibold mb-1">
                  Overdue Ageing
                </label>
                <select
                  className="w-full h-9 bg-surface border border-outline-variant rounded-lg px-2.5 py-1.5 text-xs text-on-surface font-body-md focus:outline-none focus:border-primary-container focus:ring-2 focus:ring-primary-container/20 transition-all"
                  value={selectedAgeingBucket}
                  onChange={(e) => setSelectedAgeingBucket(e.target.value)}
                >
                  <option value="ALL">All Ageing Buckets</option>
                  {AGEING_BUCKETS.map((b) => (
                    <option key={b.key} value={b.key}>
                      {b.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </Card>
      )}

      {isAdmin && (dashboardBI?.is_history || selectedHistoryLabel) && (
        <div
          role="status"
          data-testid="history-banner"
          className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <span className="font-semibold">📜 History (read-only) · {selectedHistoryLabel || dashboardBI?.period}.</span>{' '}
          Sales, collections and invoices of this past financial year, from Tally. Outstanding and ageing show what is
          still open today from these invoices. Current Live Data, monthly closing and current outstanding / overdue are
          not affected. Choose “Current Live Data” to return.
        </div>
      )}

      {/* Primary KPI Cards (Maintained exact compatibility with tests + enhanced BI) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {isAdmin && (
          <MetricCard
            title="Field Representatives"
            value={shown(totalEmployeesCount)}
            subtitle="Registered employee profiles"
            icon={Users}
            color="primary"
            onClick={() => navigate('/employees')}
          />
        )}
        <MetricCard
          title="Customer Accounts"
          value={isAdmin ? shown(totalOutletsCount) : totalOutletsCount}
          subtitle="Monitored geofence zones"
          icon={Building2}
          color="slate"
          onClick={isAdmin ? () => navigate('/customers') : undefined}
        />
        <MetricCard
          title={isAdmin ? 'Visits' : 'My Visits Today'}
          value={isAdmin ? shown(totalVisits) : totalVisits}
          subtitle={biPending ? (isLoading ? 'Loading…' : 'Could not be loaded') : `${completedVisits} completed, ${inProgressVisits} active`}
          icon={CalendarCheck}
          color="primary"
          onClick={() => navigate('/visits')}
        />
        <MetricCard
          title="Geo Compliance"
          value={biPending ? shown('—') : geoComplianceRate === null ? '—' : `${geoComplianceRate}%`}
          subtitle={
            geoComplianceRate === null
              ? 'No visits recorded yet'
              : `${flaggedVisits} location anomal${flaggedVisits === 1 ? 'y' : 'ies'} flagged`
          }
          icon={ShieldCheck}
          color={geoComplianceRate !== null && geoComplianceRate < 85 ? 'amber' : 'primary'}
          onClick={isAdmin ? () => navigate('/map') : undefined}
        />
      </div>

      {/* Admin Executive BI Financial KPI Cards */}
      {isAdmin && dashboardBI && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <MetricCard
            title="Total Sales"
            value={formatCurrency(dashboardBI.kpis.total_sales)}
            subtitle="MIS consolidated billing"
            icon={TrendingUp}
            color="primary"
          />
          <MetricCard
            title="Total Collection"
            value={formatCurrency(dashboardBI.kpis.total_collection)}
            subtitle="Realized payments"
            icon={DollarSign}
            color="emerald"
          />
          <MetricCard
            title="Market Outstanding"
            value={formatCurrency(dashboardBI.kpis.total_market_outstanding)}
            subtitle="Total uncollected balance"
            icon={AlertTriangle}
            color="amber"
          />
          <MetricCard
            title="Critical (>90d Overdue)"
            value={formatCurrency(dashboardBI.kpis.total_overdue_gt_90)}
            subtitle="High-risk delinquent balance"
            icon={AlertOctagon}
            color="rose"
          />
        </div>
      )}

      {/* Total Collection split: counted at verification, balances change only once Tally confirms */}
      {isAdmin && dashboardBI && (
        <div data-testid="collection-tally-split" className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <MetricCard
            title="Posted in Tally"
            value={formatCurrency(dashboardBI.kpis.total_collection_posted_in_tally)}
            subtitle="Verified and confirmed in Tally"
            icon={CheckCircle2}
            color="emerald"
          />
          <MetricCard
            title="Verified, awaiting Tally"
            value={formatCurrency(dashboardBI.kpis.total_collection_verified_awaiting_tally)}
            subtitle="Verified by admin, will reduce outstanding once posted to Tally"
            icon={Clock}
            color="amber"
          />
          {Number(dashboardBI.kpis.total_collection_verified_awaiting_tally ?? 0) > 0 && (
            <button
              type="button"
              onClick={() => navigate('/payments?stuck=true')}
              className="sm:col-span-2 inline-flex items-center gap-2 self-start w-fit px-3 py-1.5 rounded-full border border-amber-400 bg-amber-100 text-amber-900 text-xs font-bold cursor-pointer hover:bg-amber-200"
            >
              <AlertTriangle className="w-3.5 h-3.5" />
              Collections awaiting Tally - review stuck posts
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Today's Field Activity Command Center (Sections 10 - 17) */}
      {isAdmin && fieldOverview && (
        <Card className="space-y-6 bg-gradient-to-br from-surface-container-low to-surface border border-outline-variant/60 shadow-sm">
          {/* Header & Date Controls */}
          <div className="flex flex-wrap items-center justify-between gap-4 pb-2 border-b border-outline-variant/30">
            <div>
              <div className="flex items-center gap-2">
                <Clock className="w-5 h-5 text-primary" />
                <h3 className="font-headline-sm text-lg font-bold text-primary">
                  Today&apos;s Field Activity Command Center
                </h3>
              </div>
              <p className="font-caption text-xs text-on-surface-variant mt-0.5">
                Real-time operational monitoring of field representatives, visits, collections, and action items.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {/* Active Now Pill */}
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-emerald-100 dark:bg-emerald-950/50 text-emerald-800 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800">
                <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                {fieldOverview.employees_active} Active on Field
              </span>

              {/* Date Selector */}
              <div className="flex items-center gap-1.5 bg-surface border border-outline-variant rounded-lg px-2.5 py-1">
                <Calendar className="w-3.5 h-3.5 text-on-surface-variant" />
                <input
                  type="date"
                  value={selectedWorkDate}
                  onChange={(e) => setSelectedWorkDate(e.target.value)}
                  className="bg-transparent text-xs font-semibold text-on-surface focus:outline-none cursor-pointer"
                />
                {selectedWorkDate !== todayStr && (
                  <button
                    onClick={() => setSelectedWorkDate(todayStr)}
                    className="text-[10px] font-bold text-primary bg-primary/10 hover:bg-primary/20 px-1.5 py-0.5 rounded transition-colors"
                  >
                    Today
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* 1. Employee Shift Status 5-Metric Strip (Section 11) */}
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-on-surface-variant block mb-2">
              Shift Status Breakdown ({fieldOverview.total_employees} Total Reps)
            </span>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
              <div className="p-3 rounded-xl bg-surface border border-outline-variant/40 shadow-2xs">
                <span className="text-[11px] uppercase tracking-wider text-on-surface-variant font-medium">Total Reps</span>
                <p className="text-xl font-bold text-on-surface mt-0.5">{fieldOverview.total_employees}</p>
                <span className="text-[10px] text-on-surface-variant">registered field team</span>
              </div>
              <div className="p-3 rounded-xl bg-surface border border-outline-variant/40 shadow-2xs">
                <span className="text-[11px] uppercase tracking-wider text-on-surface-variant font-medium">Shift Started</span>
                <p className="text-xl font-bold text-primary mt-0.5">{fieldOverview.employees_started}</p>
                <span className="text-[10px] text-on-surface-variant">clocked in today</span>
              </div>
              <div className="p-3 rounded-xl bg-surface border border-outline-variant/40 shadow-2xs">
                <span className="text-[11px] uppercase tracking-wider text-on-surface-variant font-medium">Active Now</span>
                <p className="text-xl font-bold text-emerald-600 mt-0.5">{fieldOverview.employees_active}</p>
                <span className="text-[10px] text-emerald-700 dark:text-emerald-400 font-medium">currently on beat</span>
              </div>
              <div className="p-3 rounded-xl bg-surface border border-outline-variant/40 shadow-2xs">
                <span className="text-[11px] uppercase tracking-wider text-on-surface-variant font-medium">Completed Shift</span>
                <p className="text-xl font-bold text-indigo-600 mt-0.5">{fieldOverview.employees_completed}</p>
                <span className="text-[10px] text-on-surface-variant">day closed with summary</span>
              </div>
              <div className="p-3 rounded-xl bg-surface border border-outline-variant/40 shadow-2xs col-span-2 sm:col-span-1">
                <span className="text-[11px] uppercase tracking-wider text-on-surface-variant font-medium">Not Started</span>
                <p className="text-xl font-bold text-slate-500 mt-0.5">{fieldOverview.employees_not_started}</p>
                <span className="text-[10px] text-on-surface-variant">yet to clock in</span>
              </div>
            </div>
          </div>

          {/* 2. Side-by-Side: Visit Overview (Section 12) & Collection Overview (Section 13) */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Visit Overview Card */}
            <div className="p-4 rounded-xl bg-surface border border-outline-variant/50 shadow-2xs space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <CalendarCheck className="w-4 h-4 text-primary" />
                  <h4 className="font-headline-sm text-sm font-bold text-primary">Today&apos;s Visits Overview</h4>
                </div>
                <button
                  onClick={() => navigate('/visits')}
                  className="text-xs font-semibold text-primary hover:underline inline-flex items-center gap-1 cursor-pointer"
                >
                  View All Visits <ArrowRight className="w-3 h-3" />
                </button>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-on-surface-variant">Total Visits</span>
                  <p className="text-lg font-bold text-on-surface mt-0.5">{fieldOverview.total_visits}</p>
                </div>
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-on-surface-variant">Planned</span>
                  <p className="text-lg font-bold text-primary mt-0.5">{fieldOverview.planned_visits}</p>
                </div>
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-amber-600">Ad-hoc</span>
                  <p className="text-lg font-bold text-amber-600 mt-0.5">{fieldOverview.adhoc_visits}</p>
                </div>
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-emerald-600">Completed</span>
                  <p className="text-lg font-bold text-emerald-600 mt-0.5">{fieldOverview.completed_visits}</p>
                </div>
              </div>
            </div>

            {/* Collection Overview Card */}
            <div className="p-4 rounded-xl bg-surface border border-outline-variant/50 shadow-2xs space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <DollarSign className="w-4 h-4 text-emerald-600" />
                  <h4 className="font-headline-sm text-sm font-bold text-primary">Today&apos;s Collections Overview</h4>
                </div>
                <button
                  onClick={() => navigate('/payments')}
                  className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 hover:underline inline-flex items-center gap-1 cursor-pointer"
                >
                  Review Payments <ArrowRight className="w-3 h-3" />
                </button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1">
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-on-surface-variant">Total Submitted</span>
                  <p className="text-base font-bold text-primary mt-0.5">{formatCurrency(fieldOverview.total_collections_amount)}</p>
                </div>
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-amber-600">Pending Verification</span>
                  <p className="text-base font-bold text-amber-600 mt-0.5">{formatCurrency(fieldOverview.collections_pending_verification)}</p>
                </div>
                <div className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-center">
                  <span className="text-[10px] uppercase font-bold text-emerald-600">Verified</span>
                  <p className="text-base font-bold text-emerald-600 mt-0.5">{formatCurrency(fieldOverview.collections_verified)}</p>
                </div>
              </div>
            </div>
          </div>

          {/* 3. Needs Attention Alerts (Section 15) */}
          <div>
            <div className="flex items-center gap-2 mb-2">
              <Bell className="w-4 h-4 text-amber-600" />
              <span className="text-[11px] font-bold uppercase tracking-wider text-on-surface-variant">
                Needs Attention / Action Queue
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div
                onClick={() => navigate('/customers')}
                className="p-3 rounded-xl bg-amber-50/70 dark:bg-amber-950/20 border border-amber-200/80 dark:border-amber-800/40 hover:border-amber-400 transition-all cursor-pointer flex items-center justify-between"
              >
                <div>
                  <span className="text-xs font-bold text-amber-900 dark:text-amber-200 block">
                    Location Updates Pending
                  </span>
                  <p className="text-[11px] text-amber-800/80 dark:text-amber-300/80 mt-0.5">
                    {fieldOverview.pending_location_proposals_count} GPS correction proposal{fieldOverview.pending_location_proposals_count === 1 ? '' : 's'} awaiting review
                  </p>
                </div>
                <ChevronRight className="w-4 h-4 text-amber-700" />
              </div>

              <div
                onClick={() => navigate('/customers')}
                className="p-3 rounded-xl bg-blue-50/70 dark:bg-blue-950/20 border border-blue-200/80 dark:border-blue-800/40 hover:border-blue-400 transition-all cursor-pointer flex items-center justify-between"
              >
                <div>
                  <span className="text-xs font-bold text-blue-900 dark:text-blue-200 block">
                    New Customers / Prospects
                  </span>
                  <p className="text-[11px] text-blue-800/80 dark:text-blue-300/80 mt-0.5">
                    {fieldOverview.recent_prospects_count} new outlet registration{fieldOverview.recent_prospects_count === 1 ? '' : 's'} to verify
                  </p>
                </div>
                <ChevronRight className="w-4 h-4 text-blue-700" />
              </div>

              <div
                onClick={() => navigate('/payments')}
                className="p-3 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/20 border border-emerald-200/80 dark:border-emerald-800/40 hover:border-emerald-400 transition-all cursor-pointer flex items-center justify-between"
              >
                <div>
                  <span className="text-xs font-bold text-emerald-900 dark:text-emerald-200 block">
                    Payments Pending Verification
                  </span>
                  <p className="text-[11px] text-emerald-800/80 dark:text-emerald-300/80 mt-0.5">
                    {fieldOverview.pending_payments_count} field collection deposit{fieldOverview.pending_payments_count === 1 ? '' : 's'}
                  </p>
                </div>
                <ChevronRight className="w-4 h-4 text-emerald-700" />
              </div>
            </div>
          </div>

          {/* 4. Employee Daily Logs Quick Link */}
          <div className="p-4 rounded-2xl bg-surface border border-outline-variant/50 shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-primary-container/70 text-secondary-container flex items-center justify-center shrink-0">
                <Users className="w-5 h-5" />
              </div>
              <div>
                <h4 className="font-bold text-sm text-primary font-headline-sm">Employee Field Operations Daily Logs</h4>
                <p className="text-xs text-on-surface-variant">
                  Detailed shift tracking, GPS check-in accuracy, planned vs ad-hoc visit breakdown, and collections.
                </p>
              </div>
            </div>
            <button
              onClick={() => navigate('/daily-logs')}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-bold bg-primary text-on-primary rounded-xl hover:opacity-90 transition-opacity cursor-pointer shrink-0 shadow-xs"
            >
              <span>Open Daily Logs</span>
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </Card>
      )}

      {/* 3.5: Target vs Achievement for the month (FOS = own, Team Leader = team, Admin = company / one FOS) */}
      <div data-testid="dashboard-targets">
        <TargetOverview summary={targetSummary} showFosTable={isAdmin} />
        {splitMulti(selectedMonth).length !== 1 && (
          <p className="mt-1 text-[11px] text-on-surface-variant">
            Showing the current month. Pick one month in Period / Month to see that month&apos;s targets.
          </p>
        )}
      </div>

      {/* Admin Executive BI Panels */}
      {isAdmin && dashboardBI && (
        <div className="space-y-6">
          {/* Brand BI Performance */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {dashboardBI.brand_breakdown.map((brandSummary) => (
              <Card
                key={brandSummary.brand}
                variant="hover"
                className="cursor-pointer"
                onClick={() => setDrilldownRow(brandSummary)}
              >
                <div className="flex items-center justify-between mb-3">
                  <h4 className="font-headline-sm text-base font-bold text-primary flex items-center gap-2">
                    <span className="w-2.5 h-2.5 rounded-full bg-secondary-container" />
                    {brandSummary.brand} Performance
                  </h4>
                  <span className="font-label-md text-xs text-on-surface-variant font-semibold bg-surface-container-high px-2 py-0.5 rounded">
                    {brandSummary.outlets_count} Outlets
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2.5 pt-3 border-t border-surface-container-highest">
                  <div className="p-2.5 bg-surface-container-low rounded-lg border border-surface-container-highest">
                    <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block mb-0.5">Sales</span>
                    <span className="font-headline-sm text-sm font-bold text-primary block">
                      {formatCurrency(brandSummary.sales)}
                    </span>
                  </div>
                  <div className="p-2.5 bg-surface-container-low rounded-lg border border-surface-container-highest">
                    <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block mb-0.5">Collections</span>
                    <span className="font-headline-sm text-sm font-bold text-primary block">
                      {formatCurrency(brandSummary.collection)}
                    </span>
                  </div>
                  <div className="p-2.5 bg-surface-container-low rounded-lg border border-surface-container-highest">
                    <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block mb-0.5">Market OS</span>
                    <span className="font-headline-sm text-sm font-bold text-primary block">
                      {formatCurrency(brandSummary.market_outstanding)}
                    </span>
                  </div>
                  <div className="p-2.5 bg-surface-container-low rounded-lg border border-surface-container-highest">
                    <span className="font-caption text-[11px] uppercase tracking-wider text-on-surface-variant block mb-0.5">&gt;90d Overdue</span>
                    <span className="font-headline-sm text-sm font-bold text-error block">
                      {formatCurrency(brandSummary.bucket_gt_90)}
                    </span>
                  </div>
                </div>

                <div className="mt-3 pt-2 flex items-center justify-between text-xs text-primary font-label-md uppercase tracking-wider font-semibold border-t border-surface-container-highest">
                  <span>Drill down details</span>
                  <ChevronRight className="w-4 h-4 text-secondary-container" />
                </div>
              </Card>
            ))}
          </div>

          {/* 7-Bucket Ageing Overview & Realization Comparison */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <Card>
              <CardHeader>
                <CardTitle>7-Bucket Ageing Distribution</CardTitle>
                <CardSubtitle>
                  Unpaid amount by age of the bill. Click a bucket to filter the whole dashboard; click again to clear.
                </CardSubtitle>
              </CardHeader>
              <p className="text-[11px] text-on-surface-variant mb-3" data-testid="ageing-explainer">
                {dashboardBI.ageing_basis || AGEING_EXPLAINER}
              </p>
              {selectedAgeingBucket !== 'ALL' && (
                <div
                  role="status"
                  className="mb-3 flex items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary-container/30 px-3 py-1.5 text-xs text-on-surface"
                >
                  <span>
                    Showing only money aged <strong>{ageingLabel(selectedAgeingBucket)}</strong> on every card, chart and table.
                  </span>
                  <button
                    type="button"
                    onClick={() => setSelectedAgeingBucket('ALL')}
                    className="font-semibold text-primary hover:underline cursor-pointer"
                  >
                    Clear
                  </button>
                </div>
              )}
              <div className="space-y-1.5" role="group" aria-label="Ageing buckets">
                {AGEING_BUCKETS.map(({ key: bucket, label }) => {
                  const amount = dashboardBI.ageing_distribution[bucket] ?? '0';
                  const numAmount = parseFloat(amount || '0');
                  const totalOS = parseFloat(dashboardBI.kpis.total_market_outstanding || '0');
                  const percent = totalOS > 0 ? Math.min(100, Math.round((numAmount / totalOS) * 100)) : 0;
                  const isCritical = bucket === '>90' || bucket === '75-90';
                  const active = selectedAgeingBucket === bucket;
                  const dimmed = selectedAgeingBucket !== 'ALL' && !active;

                  return (
                    <button
                      type="button"
                      key={bucket}
                      data-testid={`ageing-bucket-${bucket}`}
                      aria-pressed={active}
                      title={active ? 'Click to clear this filter' : `Show only money aged ${label}`}
                      onClick={() => toggleAgeingBucket(bucket)}
                      className={`w-full text-left space-y-1 rounded-lg px-2 py-1.5 border transition-colors cursor-pointer focus:outline-none focus:ring-2 focus:ring-primary-container/40 ${
                        active
                          ? 'border-primary bg-primary-container/30'
                          : 'border-transparent hover:bg-surface-container-low'
                      } ${dimmed ? 'opacity-60' : ''}`}
                    >
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-label-md text-xs font-semibold text-on-surface">{label}</span>
                        <span className={`font-headline-sm text-xs font-bold ${isCritical ? 'text-error' : 'text-primary'}`}>
                          {formatCurrency(amount)} ({percent}%)
                        </span>
                      </div>
                      <div className="w-full h-2 bg-surface-container-highest rounded-full overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all ${
                            bucket === '>90'
                              ? 'bg-error'
                              : bucket === '75-90'
                              ? 'bg-error/80'
                              : bucket === '60-75'
                              ? 'bg-secondary-container'
                              : bucket === '45-60'
                              ? 'bg-secondary-container/80'
                              : 'bg-primary-container'
                          }`}
                          style={{ width: `${percent}%` }}
                        />
                      </div>
                    </button>
                  );
                })}
              </div>
            </Card>

            {/* FOS Top Outlets / Field Officers */}
            <Card>
              <CardHeader>
                <CardTitle>Top Field Officers (FOS)</CardTitle>
                <CardSubtitle>Sales realization and active outlet coverage</CardSubtitle>
              </CardHeader>
              <div className="overflow-x-auto max-h-[320px]">
                <table className="w-full text-xs">
                  <thead className="bg-surface-container-low text-on-surface-variant font-label-md uppercase text-[10px] tracking-wider sticky top-0 border-b border-surface-container-highest">
                    <tr>
                      <th className="px-3 py-2 text-left font-bold text-primary">FOS Name</th>
                      <th className="px-3 py-2 text-left font-bold text-primary">Brand</th>
                      <th className="px-3 py-2 text-right font-bold text-primary">Outlets</th>
                      <th className="px-3 py-2 text-right font-bold text-primary">Sales</th>
                      <th className="px-3 py-2 text-right font-bold text-primary">Market OS</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surface-container-highest font-body-md">
                    {dashboardBI.fos_breakdown.slice(0, 8).map((fos, idx) => (
                      <tr
                        key={idx}
                        className="hover:bg-surface-container-low/70 cursor-pointer transition-colors"
                        onClick={() => setDrilldownRow(fos)}
                      >
                        <td className="px-3 py-2 font-headline-sm text-xs font-bold text-primary">{fos.dimension_name}</td>
                        <td className="px-3 py-2 text-on-surface-variant font-caption">{fos.brand}</td>
                        <td className="px-3 py-2 text-right text-on-surface font-semibold">{fos.outlets_count}</td>
                        <td className="px-3 py-2 text-right font-headline-sm text-xs font-semibold text-primary">{formatCurrency(fos.sales)}</td>
                        <td className="px-3 py-2 text-right font-headline-sm text-xs font-semibold text-on-surface">{formatCurrency(fos.market_outstanding)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          {/* Operational Exceptions Review List */}
          {exceptions.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Clock className="w-5 h-5 text-secondary-container" />
                  Operational Field Exceptions
                </CardTitle>
                <CardSubtitle>Review employee-filed GPS, breakdown, or closed outlet exceptions</CardSubtitle>
              </CardHeader>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-surface-container-low text-on-surface-variant font-label-md uppercase text-[10px] tracking-wider border-b border-surface-container-highest">
                    <tr>
                      <th className="px-3 py-2 text-left font-bold text-primary">Timestamp</th>
                      <th className="px-3 py-2 text-left font-bold text-primary">Employee</th>
                      <th className="px-3 py-2 text-left font-bold text-primary">Outlet</th>
                      <th className="px-3 py-2 text-left font-bold text-primary">Type</th>
                      <th className="px-3 py-2 text-left font-bold text-primary">Description</th>
                      <th className="px-3 py-2 text-center font-bold text-primary">Status</th>
                      <th className="px-3 py-2 text-right font-bold text-primary">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surface-container-highest font-body-md">
                    {exceptions.map((exc) => (
                      <tr key={exc.id} className="hover:bg-surface-container-low/70 transition-colors">
                        <td className="px-3 py-2 text-on-surface-variant font-caption">{new Date(exc.created_at).toLocaleString()}</td>
                        <td className="px-3 py-2 font-headline-sm text-xs font-bold text-primary">{exc.employee_name || '-'}</td>
                        <td className="px-3 py-2 text-on-surface">{exc.customer_name || '-'}</td>
                        <td className="px-3 py-2">
                          <span className="font-label-md text-[10px] bg-surface-container-high px-2 py-0.5 rounded text-on-surface font-semibold">
                            {exc.exception_type}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-on-surface-variant max-w-xs truncate font-caption">{exc.description}</td>
                        <td className="px-3 py-2 text-center">
                          <StatusBadge status={exc.status} size="sm" />
                        </td>
                        <td className="px-3 py-2 text-right">
                          {exc.status === 'PENDING_REVIEW' && (
                            <div className="flex items-center justify-end gap-1">
                              <button
                                onClick={() => handleReviewException(exc.id, 'APPROVED')}
                                className="p-1 rounded bg-primary-container text-on-primary-container hover:opacity-90 cursor-pointer"
                                title="Approve Exception"
                              >
                                <Check className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => handleReviewException(exc.id, 'REJECTED')}
                                className="p-1 rounded bg-error-container text-on-error-container hover:opacity-90 cursor-pointer"
                                title="Reject Exception"
                              >
                                <X className="w-4 h-4" />
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </div>
      )}

      {/* Main Operational Visits Table (Preserved for compatibility and operations) */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card variant="default" className="lg:col-span-2 flex flex-col justify-between">
          <div>
            <CardHeader>
              <div>
                <CardTitle>{isAdmin ? 'Recent Field Operations' : "Today's Visits"}</CardTitle>
                <CardSubtitle>Live visit status feed and check-in times</CardSubtitle>
              </div>
              <Button
                variant="ghost"
                size="sm"
                icon={ArrowUpRight}
                onClick={() => navigate('/visits')}
              >
                View All
              </Button>
            </CardHeader>

            <div className="overflow-x-auto">
              <table className="w-full text-left font-body-md text-on-surface">
                <thead className="bg-surface-container-low text-on-surface-variant font-label-md text-xs uppercase tracking-wider border-b border-surface-container-highest">
                  <tr>
                    <th className="px-space-4 py-space-3 font-bold text-primary">Customer</th>
                    <th className="px-space-4 py-space-3 font-bold text-primary">Scheduled</th>
                    <th className="px-space-4 py-space-3 font-bold text-primary">Status</th>
                    <th className="px-space-4 py-space-3 font-bold text-primary">Check-In</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-container-highest">
                  {isLoading ? (
                    Array.from({ length: 4 }).map((_, idx) => (
                      <tr key={idx} className="animate-pulse">
                        <td colSpan={4} className="px-space-4 py-space-3.5">
                          <div className="h-4 bg-surface-container-high rounded w-3/4"></div>
                        </td>
                      </tr>
                    ))
                  ) : recentOps.length === 0 ? (
                    <tr>
                      <td
                        colSpan={4}
                        className="px-space-4 py-space-8 text-center text-on-surface-variant font-caption"
                      >
                        {isAdmin
                          ? 'No visit activity recorded.'
                          : 'Nothing scheduled for today. Enjoy the breather.'}
                      </td>
                    </tr>
                  ) : (
                    recentOps.map((visit) => (
                      <tr
                        key={visit.id}
                        onClick={() => navigate(`/visits/${visit.id}`)}
                        className="hover:bg-surface-container-low/80 cursor-pointer transition-colors duration-150"
                      >
                        <td className="px-space-4 py-space-3.5 font-headline-sm text-sm text-primary font-semibold">
                          {visit.customer_name ||
                            customers.find((c) => c.id === visit.customer_id)?.name ||
                            `Customer #${visit.customer_id.substring(0, 8)}`}
                        </td>
                        <td className="px-space-4 py-space-3.5 font-caption text-xs text-on-surface-variant">
                          {formatIstDateTime(visit.scheduled_at)} IST
                        </td>
                        <td className="px-space-4 py-space-3.5">
                          <StatusBadge status={visit.status} size="sm" />
                        </td>
                        <td className="px-space-4 py-space-3.5 font-label-md text-xs text-on-surface-variant">
                          {visit.check_in_at ? (
                            `${formatIstDateTime(visit.check_in_at)} IST`
                          ) : (
                            <span className="text-outline">—</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </Card>

        {/* Quick Actions & System Telemetry Guard */}
        <div className="space-y-6 flex flex-col justify-between">
          <Card variant="default">
            <CardHeader>
              <CardTitle>Quick Actions</CardTitle>
            </CardHeader>
            <div className="space-y-3">
              <button
                onClick={() => navigate('/visits')}
                className="w-full text-left p-3.5 rounded-lg bg-surface-container-low border border-outline-variant hover:border-primary-container transition-all flex items-center justify-between group cursor-pointer"
              >
                <div>
                  <p className="font-label-md text-sm text-primary font-bold group-hover:text-secondary transition-colors">
                    {isAdmin ? 'Visit Dispatch' : 'My Visits'}
                  </p>
                  <p className="font-caption text-xs text-on-surface-variant">
                    {isAdmin ? "View and assign today's schedule" : 'Open your assigned visits'}
                  </p>
                </div>
                <ArrowUpRight className="w-4 h-4 text-primary group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
              </button>

              {isAdmin && (
                <>
                  <button
                    onClick={() => navigate('/reports')}
                    className="w-full text-left p-3.5 rounded-lg bg-surface-container-low border border-outline-variant hover:border-primary-container transition-all flex items-center justify-between group cursor-pointer"
                  >
                    <div>
                      <p className="font-label-md text-sm text-primary font-bold group-hover:text-secondary transition-colors">
                        Business Reports &amp; Exports
                      </p>
                      <p className="font-caption text-xs text-on-surface-variant">
                        Access detailed BI and monthly reports
                      </p>
                    </div>
                    <ArrowUpRight className="w-4 h-4 text-primary group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
                  </button>

                  <button
                    onClick={() => navigate('/map')}
                    className="w-full text-left p-3.5 rounded-lg bg-surface-container-low border border-outline-variant hover:border-primary-container transition-all flex items-center justify-between group cursor-pointer"
                  >
                    <div>
                      <p className="font-label-md text-sm text-primary font-bold group-hover:text-secondary transition-colors">
                        Live Operations Map
                      </p>
                      <p className="font-caption text-xs text-on-surface-variant">
                        View live field agents &amp; geofences
                      </p>
                    </div>
                    <ArrowUpRight className="w-4 h-4 text-primary group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
                  </button>
                </>
              )}
            </div>
          </Card>

          <Card variant="flat" className="bg-primary-tint/20 border-primary-fixed-dim">
            <div className="flex items-center gap-2.5 text-primary mb-2">
              <AlertOctagon className="w-5 h-5 shrink-0 text-secondary-container" />
              <h4 className="font-headline-sm text-sm font-bold text-primary">
                System Telemetry Guard
              </h4>
            </div>
            <p className="font-caption text-xs text-on-surface-variant leading-relaxed">
              Check-in location is verified against each customer&apos;s own geofence radius. Mock
              location signals are flagged automatically for review.
            </p>
          </Card>
        </div>
      </div>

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
