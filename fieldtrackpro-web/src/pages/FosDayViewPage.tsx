import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CalendarDays, CheckCircle2, ChevronLeft, ChevronRight, Clock, MapPin, Store, TimerOff } from 'lucide-react';
import { apiClient } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { isAdmin as isAdminUser } from '../utils/roles';
import type { Employee, EmployeeDayVisits } from '../types';
import { PageHeader } from '../components/ui/PageHeader';
import { Card } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { StatusBadge } from '../components/ui/StatusBadge';
import { formatIstDate, formatIstTime, istToday, shiftYmd } from '../utils/ist';

const CONTROL =
  'h-9 rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary-container';

const fmtDuration = (m?: number | null) => (m == null ? '—' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`);

/**
 * Release 3.5: which outlets ONE field officer (FOS) visited on ONE day (India time), with check-in, check-out,
 * duration and status. Admins pick the FOS; a field officer sees their own day. Previous days: the date picker or
 * the arrows. The day of a visit is the day it was checked in; a visit never checked in shows on its scheduled day.
 */
export const FosDayViewPage: React.FC = () => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const admin = isAdminUser(user);
  const [params, setParams] = useSearchParams();
  const [employees, setEmployees] = useState<Employee[]>([]);
  const fos = params.get('fos') || '';
  const day = params.get('date') || istToday();
  const [data, setData] = useState<EmployeeDayVisits | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setParam = (k: string, v: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (v) next.set(k, v);
      else next.delete(k);
      return next;
    }, { replace: true });

  useEffect(() => {
    if (!admin) return;
    apiClient
      .getEmployees({ limit: 1500 })
      .then((list) => setEmployees((list || []).filter((e) => !e.user?.role || e.user.role === 'EMPLOYEE')))
      .catch(() => setEmployees([]));
  }, [admin]);

  const load = useCallback(async () => {
    if (admin && !fos) {
      setData(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setData(admin ? await apiClient.getEmployeeDayVisits(fos, day) : await apiClient.getMyDayVisits(day));
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : 'Could not load the day');
    } finally {
      setLoading(false);
    }
  }, [admin, fos, day]);

  useEffect(() => {
    void load();
  }, [load]);

  const fosOptions = useMemo(
    () => [...employees].sort((a, b) => a.full_name.localeCompare(b.full_name)),
    [employees],
  );
  const due = data ? data.visits.filter((v) => !v.check_in_at).length : 0;
  const isToday = day === istToday();

  return (
    <div className="space-y-5">
      <PageHeader
        title="FOS Day View"
        subtitle="Outlets a field officer visited on one day (India time), with check-in, check-out and status"
      />

      <Card variant="flat">
        <div className="flex flex-wrap items-end gap-3">
          {admin && (
            <div>
              <label htmlFor="fos-day-fos" className="block text-xs font-semibold uppercase tracking-wider text-on-surface mb-1">
                Field officer (FOS)
              </label>
              <select id="fos-day-fos" className={`${CONTROL} min-w-[16rem]`} value={fos} onChange={(e) => setParam('fos', e.target.value)}>
                <option value="">Select a FOS…</option>
                {fosOptions.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.full_name}
                    {e.employee_code ? ` (${e.employee_code})` : ''}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label htmlFor="fos-day-date" className="block text-xs font-semibold uppercase tracking-wider text-on-surface mb-1">
              Date
            </label>
            <div className="flex items-center gap-1">
              <button type="button" aria-label="Previous day" className={`${CONTROL} px-2`} onClick={() => setParam('date', shiftYmd(day, -1))}>
                <ChevronLeft className="w-4 h-4" />
              </button>
              <input id="fos-day-date" type="date" className={CONTROL} value={day} max={istToday()}
                     onChange={(e) => setParam('date', e.target.value)} />
              <button type="button" aria-label="Next day" className={`${CONTROL} px-2`} disabled={isToday}
                      onClick={() => setParam('date', shiftYmd(day, 1))}>
                <ChevronRight className="w-4 h-4" />
              </button>
              {!isToday && (
                <button type="button" className="ml-1 text-xs font-semibold text-primary hover:underline" onClick={() => setParam('date', '')}>
                  Today
                </button>
              )}
            </div>
          </div>
        </div>
      </Card>

      {error && <ErrorBanner message={error} onRetry={() => void load()} />}

      {admin && !fos ? (
        <Card variant="flat" className="text-sm text-on-surface-variant">Select a field officer to see their day.</Card>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3" data-testid="fos-day-summary">
            {[
              { label: 'Outlets visited', value: data?.outlets_visited ?? 0, icon: Store },
              { label: 'Completed', value: data?.completed_count ?? 0, icon: CheckCircle2 },
              { label: 'Not checked out', value: data?.open_count ?? 0, icon: TimerOff },
              { label: 'Due, not visited', value: due, icon: CalendarDays },
              {
                label: 'Workday',
                value: data?.session?.start_time
                  ? `${formatIstTime(data.session.start_time)} – ${data.session.end_time ? formatIstTime(data.session.end_time) : 'open'}`
                  : 'Not started',
                icon: Clock,
              },
            ].map(({ label, value, icon: Icon }) => (
              <Card key={label} variant="flat" className="py-3">
                <div className="flex items-center gap-2 text-[11px] uppercase tracking-wider text-on-surface-variant font-semibold">
                  <Icon className="w-3.5 h-3.5" /> {label}
                </div>
                <div className="mt-1 text-lg font-bold text-primary">{value}</div>
              </Card>
            ))}
          </div>

          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-sm" data-testid="fos-day-table">
                <thead className="bg-surface-container-low text-on-surface-variant text-[11px] uppercase tracking-wider">
                  <tr>
                    <th className="px-3 py-2 text-left">#</th>
                    <th className="px-3 py-2 text-left">Outlet</th>
                    <th className="px-3 py-2 text-left">Area / Zone</th>
                    <th className="px-3 py-2 text-left">Type</th>
                    <th className="px-3 py-2 text-left">Status</th>
                    <th className="px-3 py-2 text-left">Check-in</th>
                    <th className="px-3 py-2 text-left">Check-out</th>
                    <th className="px-3 py-2 text-right">Duration</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-container-highest">
                  {loading ? (
                    <tr><td colSpan={8} className="px-3 py-8 text-center text-on-surface-variant">Loading…</td></tr>
                  ) : !data || data.visits.length === 0 ? (
                    <tr><td colSpan={8} className="px-3 py-8 text-center text-on-surface-variant">
                      No visits on {formatIstDate(day)}.
                    </td></tr>
                  ) : (
                    data.visits.map((v, i) => (
                      <tr key={v.visit_id} className="hover:bg-surface-container-low/60 cursor-pointer" onClick={() => navigate(`/visits/${v.visit_id}`)}>
                        <td className="px-3 py-2 text-on-surface-variant">{i + 1}</td>
                        <td className="px-3 py-2">
                          <div className="font-semibold text-on-surface flex items-center gap-1.5">
                            {v.completed && <CheckCircle2 className="w-4 h-4 text-emerald-600" aria-label="Completed" />}
                            {v.outlet_name}
                          </div>
                          <div className="text-xs text-on-surface-variant">{v.outlet_code || ''}</div>
                        </td>
                        <td className="px-3 py-2 text-xs text-on-surface-variant">
                          <span className="inline-flex items-center gap-1"><MapPin className="w-3 h-3" />{[v.area_name, v.zone_name].filter(Boolean).join(' · ') || '—'}</span>
                        </td>
                        <td className="px-3 py-2 text-xs">{v.visit_type === 'AD_HOC' ? 'Ad-hoc' : 'Planned'}</td>
                        <td className="px-3 py-2"><StatusBadge status={v.status} size="sm" /></td>
                        <td className="px-3 py-2 text-xs">{v.check_in_at ? formatIstTime(v.check_in_at) : '—'}</td>
                        <td className="px-3 py-2 text-xs">
                          {v.check_out_at ? formatIstTime(v.check_out_at) : v.check_in_at ? <span className="text-amber-700">Not checked out</span> : '—'}
                        </td>
                        <td className="px-3 py-2 text-xs text-right">{fmtDuration(v.duration_minutes)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-[11px] text-on-surface-variant">
              Times are India time (IST). A visit belongs to the day it was checked in; a visit never checked in shows on its scheduled day.
            </p>
          </Card>
        </>
      )}
    </div>
  );
};

export default FosDayViewPage;
