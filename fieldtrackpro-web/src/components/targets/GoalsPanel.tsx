import { useCallback, useEffect, useMemo, useState } from 'react';
import { Flag, Save } from 'lucide-react';
import { apiClient } from '../../api/client';
import type { GoalInput, GoalList, GoalRow } from '../../types';
import { Card } from '../ui/Card';
import { Button } from '../ui/Button';
import { ErrorBanner } from '../ui/ErrorBanner';
import { formatMoney } from '../../utils/money';
import { formatCalendarDate } from '../../utils/ist';

const CELL = 'h-8 w-28 rounded border border-outline-variant bg-surface px-1.5 text-right text-xs';
type Vals = { sales_goal: string; current_collection_goal: string; old_outstanding_collection_goal: string };
const key = (emp: string, week: number) => `${emp}:${week}`;
const pct = (p: number | null) => (p == null ? '—' : `${p.toFixed(1)}%`);
const num = (v: string) => String(Number(v || 0));

interface Props {
  month: string;
  /** '' = every FOS the viewer may see (team / company table); an id = that FOS with weekly goals. */
  employeeId: string;
  onSaved?: () => void;
  /** The level above for the month: the Team Leader's assigned target (or what the company still has for direct FOS).
   *  Shown as "unallocated", live while typing; the server refuses a save that exceeds it. */
  cap?: { label: string; sales: number; current: number; old: number } | null;
  /** Show only these officers in the team table (the admin's table lists FOS without a Team Leader only;
   *  a Team Leader's FOS are shown under that Team Leader, so nothing is listed twice). */
  onlyEmployeeIds?: string[] | null;
  title?: string;
  /** When set, the table is read-only and this explains why (e.g. no team target assigned yet). */
  lockedReason?: string | null;
}

/**
 * Release 3.5: the top-down goal per field officer - for the month and, optionally, each week (days 1-7, 8-14,
 * 15-21, 22-28, 29-end). Set by an admin or the officer's Team Leader; the officer sees it read-only and plans
 * outlet targets towards it ("planned vs goal").
 */
export function GoalsPanel({ month, employeeId, onSaved, cap, onlyEmployeeIds, title, lockedReason }: Props) {
  const [data, setData] = useState<GoalList | null>(null);
  const [edits, setEdits] = useState<Record<string, Vals>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // 0 = whole month, 1..5 = week of the month - the Team Leader / admin chooses which goal to set.
  const [period, setPeriod] = useState<number>(0);

  const load = useCallback(async () => {
    setError(null);
    try {
      const raw = await apiClient.getGoals(month, employeeId || undefined);
      const keep = onlyEmployeeIds && !employeeId ? new Set(onlyEmployeeIds) : null;
      const kept = keep ? { ...raw, rows: raw.rows.filter((r) => keep.has(r.employee_id)) } : raw;
      const d = lockedReason ? { ...kept, rows: kept.rows.map((r) => ({ ...r, can_edit: false })) } : kept;
      setData(d);
      const e: Record<string, Vals> = {};
      for (const r of d.rows) {
        e[key(r.employee_id, 0)] = { sales_goal: num(r.month.sales_goal), current_collection_goal: num(r.month.current_collection_goal),
          old_outstanding_collection_goal: num(r.month.old_outstanding_collection_goal) };
        for (const w of r.weeks) {
          e[key(r.employee_id, w.week)] = { sales_goal: num(w.sales_goal), current_collection_goal: num(w.current_collection_goal),
            old_outstanding_collection_goal: num(w.old_outstanding_collection_goal) };
        }
      }
      setEdits(e);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load goals');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month, employeeId, (onlyEmployeeIds || []).join(','), lockedReason]);

  useEffect(() => { void load(); }, [load]);

  const blockOf = (r: GoalRow, p: number) => (p === 0 ? r.month : r.weeks.find((w) => w.week === p));
  // Live figures: what is TYPED (saved or not), so %, still-to-plan and totals move as you type.
  const live = (r: GoalRow, p: number) => {
    const e = edits[key(r.employee_id, p)];
    const sales = Number(e?.sales_goal || 0);
    const coll = Number(e?.current_collection_goal || 0) + Number(e?.old_outstanding_collection_goal || 0);
    return { sales, coll, has: sales > 0 || coll > 0 };
  };
  const livePct = (ach: string | undefined, goal: number) => (goal > 0 ? (Number(ach || 0) / goal) * 100 : null);
  const periodTotals = useMemo(() => {
    const t = { count: 0, salesGoal: 0, collGoal: 0, salesAch: 0, collAch: 0 };
    for (const r of data?.rows || []) {
      const g = live(r, period);
      if (!g.has) continue;
      const b = blockOf(r, period);
      t.count += 1;
      t.salesGoal += g.sales;
      t.collGoal += g.coll;
      t.salesAch += Number(b?.sales_achieved || 0);
      t.collAch += Number(b?.collection_achieved || 0);
    }
    return t;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, period, edits]);
  const editable = useMemo(() => (data?.rows || []).some((r) => r.can_edit), [data]);
  const set = (k: string, f: keyof Vals, v: string) =>
    setEdits((prev) => ({ ...prev, [k]: { ...prev[k], [f]: v.replace(/[^0-9.]/g, '') } }));

  const changed = (r: GoalRow, week: number) => {
    const orig = week === 0 ? r.month : r.weeks.find((w) => w.week === week);
    const e = edits[key(r.employee_id, week)];
    if (!orig || !e) return false;
    return Number(e.sales_goal) !== Number(orig.sales_goal) || Number(e.current_collection_goal) !== Number(orig.current_collection_goal)
      || Number(e.old_outstanding_collection_goal) !== Number(orig.old_outstanding_collection_goal);
  };

  // Month targets typed for every officer (saved or not) against the cap from the level above.
  const capLeft = useMemo(() => {
    if (!cap) return null;
    let sales = 0, current = 0, old = 0;
    for (const r of data?.rows || []) {
      const e = edits[key(r.employee_id, 0)];
      sales += Number(e?.sales_goal || 0);
      current += Number(e?.current_collection_goal || 0);
      old += Number(e?.old_outstanding_collection_goal || 0);
    }
    return { sales: cap.sales - sales, current: cap.current - current, old: cap.old - old };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cap, data, edits]);
  const overCap = !!capLeft && (capLeft.sales < 0 || capLeft.current < 0 || capLeft.old < 0);

  const unsaved = useMemo(() => {
    let n = 0;
    for (const r of data?.rows || []) {
      if (!r.can_edit) continue;
      for (const week of [0, ...r.weeks.map((w) => w.week)]) if (changed(r, week)) n += 1;
    }
    return n;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, edits]);
  useEffect(() => {
    if (!unsaved) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved]);

  const save = async () => {
    if (!data) return;
    const goals: GoalInput[] = [];
    for (const r of data.rows) {
      if (!r.can_edit) continue;
      for (const week of [0, ...r.weeks.map((w) => w.week)]) {
        if (!changed(r, week)) continue;
        const e = edits[key(r.employee_id, week)];
        goals.push({ month, employee_id: r.employee_id, week, sales_goal: e.sales_goal || '0',
          current_collection_goal: e.current_collection_goal || '0', old_outstanding_collection_goal: e.old_outstanding_collection_goal || '0' });
      }
    }
    if (!goals.length) {
      setNotice('Nothing changed.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiClient.saveGoals(goals);
      setNotice(`Saved ${res.saved} goal${res.saved === 1 ? '' : 's'}.`);
      await load();
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save goals');
    } finally {
      setBusy(false);
    }
  };

  const inputs = (r: GoalRow, week: number) => {
    const k = key(r.employee_id, week);
    const e = edits[k];
    if (!e) return null;
    return (['sales_goal', 'current_collection_goal', 'old_outstanding_collection_goal'] as const).map((f) => (
      <td key={f} className="px-2 py-1.5 text-right">
        {r.can_edit ? (
          <input aria-label={`${f} week ${week} ${r.employee_name}`} className={CELL} inputMode="decimal" value={e[f]}
                 onChange={(ev) => set(k, f, ev.target.value)} />
        ) : formatMoney(e[f])}
      </td>
    ));
  };

  // One officer picked, or a field officer looking at his own goals: the month + weekly view.
  const single = (!!employeeId || data?.viewer === 'FOS') && data?.rows.length === 1 ? data.rows[0] : null;

  return (
    <Card className="space-y-3" data-testid="goals-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Flag className="w-4 h-4 text-primary" />
          <h3 className="font-headline-sm text-sm font-bold text-primary">
            {single ? `Target for ${single.employee_name}` : title || (editable ? 'Assign targets to field officers' : 'Field officer targets')}
          </h3>
        </div>
        {editable ? (
          <div className="flex items-center gap-2">
            {unsaved > 0 && (
              <span className="text-[11px] font-semibold text-amber-700" data-testid="goals-unsaved">
                {unsaved} unsaved change{unsaved === 1 ? '' : 's'}
              </span>
            )}
            <Button size="sm" variant="primary" disabled={busy || (overCap && period === 0)} onClick={save}><Save className="w-3.5 h-3.5 mr-1" /> Save targets</Button>
          </div>
        ) : (
          <span className="text-[11px] text-on-surface-variant">
            {data?.locked ? 'Month closed: targets are locked.' : lockedReason || 'Read only - your target is assigned by your Team Leader (or the admin).'}
          </span>
        )}
      </div>
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-800">{notice}</div>}

      {single ? (
        <>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs" data-testid="goal-month-summary">
            {[
              { k: 'Sales', goal: live(single, 0).sales, ach: single.month.sales_achieved,
                rem: Math.max(live(single, 0).sales - Number(single.month.sales_achieved), 0), p: livePct(single.month.sales_achieved, live(single, 0).sales) },
              { k: 'Collection', goal: live(single, 0).coll, ach: single.month.collection_achieved,
                rem: Math.max(live(single, 0).coll - Number(single.month.collection_achieved), 0), p: livePct(single.month.collection_achieved, live(single, 0).coll) },
            ].map((b) => (
              <div key={b.k} className="rounded-lg border border-outline-variant p-2.5">
                <div className="flex justify-between font-semibold"><span>{b.k} goal (month)</span><span className="text-primary">{pct(b.p)}</span></div>
                <div className="text-on-surface-variant mt-1">Goal {formatMoney(b.goal)} · Achieved {formatMoney(b.ach)} · Remaining {formatMoney(b.rem)}</div>
              </div>
            ))}
            <div className="rounded-lg border border-outline-variant p-2.5" data-testid="goal-plan-gap">
              <div className="font-semibold">Planned by outlet targets</div>
              <div className="text-on-surface-variant mt-1">
                Sales {formatMoney(single.planned.sales)} · still to plan {formatMoney(Math.max(live(single, 0).sales - Number(single.planned.sales), 0))}
              </div>
              <div className="text-on-surface-variant">
                Collection {formatMoney(single.planned.collection)} · still to plan {formatMoney(Math.max(live(single, 0).coll - Number(single.planned.collection), 0))}
              </div>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="goal-weeks">
              <thead className="bg-surface-container-low text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr>
                  <th className="px-2 py-2 text-left">Period</th>
                  <th className="px-2 py-2 text-right">Sales goal</th>
                  <th className="px-2 py-2 text-right">Current collection goal</th>
                  <th className="px-2 py-2 text-right">Old outstanding goal</th>
                  <th className="px-2 py-2 text-right">Sales achieved</th>
                  <th className="px-2 py-2 text-right">Collected (cur / old)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                <tr className="font-semibold">
                  <td className="px-2 py-1.5">Whole month</td>
                  {inputs(single, 0)}
                  <td className="px-2 py-1.5 text-right">{formatMoney(single.month.sales_achieved)} ({pct(livePct(single.month.sales_achieved, live(single, 0).sales))})</td>
                  <td className="px-2 py-1.5 text-right">{formatMoney(single.month.collection_achieved)} ({formatMoney(single.month.current_collection_achieved)} / {formatMoney(single.month.old_outstanding_collection_achieved)})</td>
                </tr>
                {single.weeks.map((w) => (
                  <tr key={w.week}>
                    <td className="px-2 py-1.5">Week {w.week} <span className="text-on-surface-variant">({formatCalendarDate(w.start)} – {formatCalendarDate(w.end)})</span></td>
                    {inputs(single, w.week)}
                    <td className="px-2 py-1.5 text-right">{formatMoney(w.sales_achieved)}{w.set ? ` (${pct(w.sales_pct)})` : ''}</td>
                    <td className="px-2 py-1.5 text-right">{formatMoney(w.collection_achieved)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-on-surface-variant">
            Counts {single.outlets_counted} outlets
            {single.shared_outlets_not_counted > 0 ? ` · ${single.shared_outlets_not_counted} outlets shared with another FOS are not counted until one of them owns its target` : ''}.
            Weekly goals are optional.
          </p>
        </>
      ) : (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2" data-testid="goal-period">
            <label htmlFor="goal-period-select" className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">
              Set goals for
            </label>
            <select
              id="goal-period-select"
              aria-label="Goal period"
              className="h-9 min-w-[14rem] rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary-container"
              value={period}
              onChange={(e) => setPeriod(Number(e.target.value))}
            >
              <option value={0}>Whole month</option>
              {(data?.weeks || []).map((w) => (
                <option key={w.week} value={w.week}>
                  Week {w.week} ({formatCalendarDate(w.start).slice(0, 5)} – {formatCalendarDate(w.end).slice(0, 5)})
                </option>
              ))}
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="goal-team-table">
              <thead className="bg-surface-container-low text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr>
                  <th className="px-2 py-2 text-left">Field officer</th>
                  <th className="px-2 py-2 text-right">Sales goal</th>
                  <th className="px-2 py-2 text-right">Current collection goal</th>
                  <th className="px-2 py-2 text-right">Old outstanding goal</th>
                  <th className="px-2 py-2 text-right">Sales achieved</th>
                  <th className="px-2 py-2 text-right">Collected</th>
                  {period === 0 && <th className="px-2 py-2 text-right">Still to plan</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {(data?.rows || []).map((r) => {
                  const b = blockOf(r, period);
                  const g = live(r, period);
                  return (
                    <tr key={r.employee_id}>
                      <td className="px-2 py-1.5 font-semibold">
                        {r.employee_name}
                        {changed(r, period) && <span className="ml-1.5 text-[10px] font-semibold text-amber-700">unsaved</span>}
                      </td>
                      {inputs(r, period)}
                      <td className="px-2 py-1.5 text-right">{formatMoney(b?.sales_achieved || '0')}{g.sales > 0 ? ` (${pct(livePct(b?.sales_achieved, g.sales))})` : ''}</td>
                      <td className="px-2 py-1.5 text-right">{formatMoney(b?.collection_achieved || '0')}{g.coll > 0 ? ` (${pct(livePct(b?.collection_achieved, g.coll))})` : ''}</td>
                      {period === 0 && <td className="px-2 py-1.5 text-right">{g.sales > 0 ? formatMoney(Math.max(g.sales - Number(r.planned.sales), 0)) : '—'}</td>}
                    </tr>
                  );
                })}
              </tbody>
              {periodTotals.count > 0 && (
                <tfoot>
                  <tr className="font-semibold">
                    <td className="px-2 py-2">Total ({periodTotals.count} with a goal{unsaved ? ', incl. unsaved' : ''})</td>
                    <td className="px-2 py-2 text-right">{formatMoney(periodTotals.salesGoal)}</td>
                    <td className="px-2 py-2 text-right" colSpan={2}>Collection {formatMoney(periodTotals.collGoal)}</td>
                    <td className="px-2 py-2 text-right">{formatMoney(periodTotals.salesAch)} ({pct(livePct(String(periodTotals.salesAch), periodTotals.salesGoal))})</td>
                    <td className="px-2 py-2 text-right">{formatMoney(periodTotals.collAch)} ({pct(livePct(String(periodTotals.collAch), periodTotals.collGoal))})</td>
                    {period === 0 && <td />}
                  </tr>
                  {cap && capLeft && period === 0 && (
                    <tr className="font-semibold" data-testid="goals-cap-left">
                      <td className="px-2 py-2">{cap.label} · unallocated</td>
                      {([capLeft.sales, capLeft.current, capLeft.old]).map((v, i) => (
                        <td key={i} className={`px-2 py-2 text-right ${v < 0 ? 'text-error' : 'text-amber-700'}`}>
                          {v < 0 ? `over by ${formatMoney(-v)}` : formatMoney(v)}
                        </td>
                      ))}
                      <td colSpan={3} />
                    </tr>
                  )}
                </tfoot>
              )}
            </table>
          </div>
          {overCap && period === 0 && (
            <p className="text-xs text-error" role="alert">The field officers' targets add up to more than {cap?.label.toLowerCase()}. Lower them before saving.</p>
          )}
          <p className="text-[11px] text-on-surface-variant">
            Choose the whole month or any week, then type the targets for each officer and save. Weeks are optional; you can
            also open one officer above to see his month and all weeks together.
          </p>
        </div>
      )}
      {data && <p className="text-[11px] text-on-surface-variant">{data.rules}</p>}
    </Card>
  );
}

export default GoalsPanel;
