import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AlertTriangle, Plus, Save, Trash2, Users } from 'lucide-react';
import { apiClient } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { isAdmin as isAdminUser } from '../utils/roles';
import type { Employee, TargetList, TargetRow, TargetSummary } from '../types';
import { PageHeader } from '../components/ui/PageHeader';
import { Card } from '../components/ui/Card';
import { Button } from '../components/ui/Button';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { TargetOverview } from '../components/targets/TargetOverview';
import { GoalsPanel } from '../components/targets/GoalsPanel';
import { formatMoney } from '../utils/money';
import { istToday } from '../utils/ist';

const CONTROL =
  'h-9 rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary-container';
const CELL = 'h-8 w-28 rounded border border-outline-variant bg-surface px-1.5 text-right text-xs';

const FLAG_LABEL: Record<string, string> = {
  OWNER_NOT_ASSIGNED_TO_OUTLET: 'FOS not assigned to this outlet',
  OUTLET_ASSIGNED_TO_OTHER_FOS: 'Outlet also assigned to another FOS',
  RECEIPTS_WITHOUT_BILL_REFERENCE: 'Receipts without bill reference',
};

interface Draft {
  id?: string;
  customer_id: string;
  outlet_name: string;
  sales_target: string;
  current_collection_target: string;
  old_outstanding_collection_target: string;
  row?: TargetRow;
  hint?: string;
}

const toDraft = (r: TargetRow): Draft => ({
  id: r.id, customer_id: r.customer_id, outlet_name: r.outlet_name || '', row: r,
  sales_target: String(Number(r.sales_target)), current_collection_target: String(Number(r.current_collection_target)),
  old_outstanding_collection_target: String(Number(r.old_outstanding_collection_target)),
});

/**
 * Release 3.5: Monthly Planning › Targets. Party / outlet-wise Sales, Current-collection and Old-outstanding targets
 * per FOS and month, with live achievement from Tally. Admins plan for anyone, Team Leaders for their team, a FOS
 * reads their own.
 */
export const MonthlyTargetsPage: React.FC = () => {
  const { user } = useAuth();
  const admin = isAdminUser(user);
  const [params, setParams] = useSearchParams();
  const month = params.get('month') || istToday().slice(0, 7);
  const fos = params.get('fos') || '';
  const [people, setPeople] = useState<Array<{ id: string; name: string; isLead: boolean; reportsTo?: string | null }>>([]);
  const [list, setList] = useState<TargetList | null>(null);
  const [summary, setSummary] = useState<TargetSummary | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showTeam, setShowTeam] = useState(false);

  const setParam = (k: string, v: string) =>
    setParams((prev) => {
      const n = new URLSearchParams(prev);
      if (v) n.set(k, v);
      else n.delete(k);
      return n;
    }, { replace: true });

  const loadPeople = useCallback(async () => {
    try {
      if (admin) {
        const [emps, team] = await Promise.all([apiClient.getEmployees({ limit: 1500 }), apiClient.getTargetTeam()]);
        const t = new Map(team.map((x) => [x.employee_id, x]));
        setPeople((emps as Employee[]).filter((e) => !e.user?.role || e.user.role === 'EMPLOYEE').map((e) => ({
          id: e.id, name: e.employee_code ? `${e.full_name} (${e.employee_code})` : e.full_name,
          isLead: !!t.get(e.id)?.is_team_leader, reportsTo: t.get(e.id)?.reports_to_employee_id,
        })).sort((a, b) => a.name.localeCompare(b.name)));
      } else {
        const team = await apiClient.getTargetTeam();
        setPeople(team.map((x) => ({ id: x.employee_id, name: x.full_name, isLead: x.is_team_leader, reportsTo: x.reports_to_employee_id })));
      }
    } catch {
      setPeople([]);
    }
  }, [admin]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [l, s] = await Promise.all([apiClient.getTargets(month, fos || undefined), apiClient.getTargetSummary(month, fos || undefined)]);
      setList(l);
      setSummary(s);
      setDrafts(l.rows.map(toDraft));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load targets');
    }
  }, [month, fos]);

  useEffect(() => { void loadPeople(); }, [loadPeople]);
  useEffect(() => { void load(); }, [load]);

  const canEdit = !!list?.can_edit && !!fos;
  const planFor = people.filter((p) => admin || p.reportsTo || !p.isLead);

  const addSuggestions = async () => {
    if (!fos) return;
    setBusy(true);
    try {
      const sug = await apiClient.suggestTargetOutlets(fos, month);
      const have = new Set(drafts.map((d) => d.customer_id));
      setDrafts([...drafts, ...sug.filter((x) => !have.has(x.customer_id)).map((x) => ({
        customer_id: x.customer_id, outlet_name: `${x.outlet_name}${x.outlet_code ? ` (${x.outlet_code})` : ''}`,
        sales_target: '0', current_collection_target: '0', old_outstanding_collection_target: '0',
        hint: `Last month ${formatMoney(x.last_month_sales)}`,
      }))]);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the FOS outlets');
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const rows = drafts.filter((d) => d.id || Number(d.sales_target) || Number(d.current_collection_target) || Number(d.old_outstanding_collection_target));
      const res = await apiClient.saveTargetsBulk(rows.map((d) => ({
        month, employee_id: fos, customer_id: d.customer_id, sales_target: d.sales_target || '0',
        current_collection_target: d.current_collection_target || '0',
        old_outstanding_collection_target: d.old_outstanding_collection_target || '0',
      })));
      setNotice(`Saved ${res.saved} targets.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (d: Draft) => {
    if (!d.id) {
      setDrafts(drafts.filter((x) => x !== d));
      return;
    }
    setBusy(true);
    try {
      await apiClient.deleteTarget(d.id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete');
    } finally {
      setBusy(false);
    }
  };

  const edit = (d: Draft, k: keyof Draft, v: string) =>
    setDrafts(drafts.map((x) => (x === d ? { ...x, [k]: v.replace(/[^0-9.]/g, '') } : x)));

  const draftTotal = useMemo(() => drafts.reduce((s, d) => s + Number(d.current_collection_target || 0) + Number(d.old_outstanding_collection_target || 0), 0), [drafts]);

  return (
    <div className="space-y-5">
      <PageHeader title="Monthly Targets" subtitle="Monthly / weekly goals per field officer, party-wise targets to reach them, and achievement from Tally" />

      <Card variant="flat">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="tg-month" className="block text-xs font-semibold uppercase tracking-wider text-on-surface mb-1">Month</label>
            <input id="tg-month" type="month" className={CONTROL} value={month} onChange={(e) => setParam('month', e.target.value)} />
          </div>
          {(admin || people.length > 1) && (
            <div>
              <label htmlFor="tg-fos" className="block text-xs font-semibold uppercase tracking-wider text-on-surface mb-1">Field officer</label>
              <select id="tg-fos" className={`${CONTROL} min-w-[16rem]`} value={fos} onChange={(e) => setParam('fos', e.target.value)}>
                <option value="">{admin ? 'All field officers (company)' : 'My team'}</option>
                {planFor.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
          )}
          {admin && (
            <Button size="sm" variant="outline" onClick={() => setShowTeam((v) => !v)}>
              <Users className="w-3.5 h-3.5 mr-1" /> Team Leaders
            </Button>
          )}
        </div>
      </Card>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</div>}

      {admin && showTeam && (
        <Card variant="flat" className="space-y-2" data-testid="team-setup">
          <p className="text-xs text-on-surface-variant">
            A Team Leader is a field employee allowed to plan targets for the FOS who report to them. No new login role is created.
          </p>
          <table className="w-full text-xs">
            <thead className="text-left text-[10px] uppercase text-on-surface-variant"><tr><th>Employee</th><th>Team Leader</th><th>Reports to</th></tr></thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.id}>
                  <td className="py-1">{p.name}</td>
                  <td>
                    <input type="checkbox" aria-label={`Team Leader: ${p.name}`} checked={p.isLead}
                           onChange={async (e) => { await apiClient.setTargetTeam(p.id, { is_team_leader: e.target.checked }); await loadPeople(); }} />
                  </td>
                  <td>
                    <select className="h-7 rounded border border-outline-variant bg-surface text-xs" value={p.reportsTo || ''}
                            onChange={async (e) => {
                              await apiClient.setTargetTeam(p.id, e.target.value ? { reports_to_employee_id: e.target.value } : { clear_reports_to: true });
                              await loadPeople();
                            }}>
                      <option value="">—</option>
                      {people.filter((l) => l.isLead && l.id !== p.id).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <GoalsPanel month={month} employeeId={fos} onSaved={() => void load()} />

      <TargetOverview summary={summary} showFosTable={!fos && summary?.scope !== 'FOS'} />

      {(fos || list?.viewer === 'FOS') && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-headline-sm text-sm font-bold text-primary">Party-wise targets</h3>
            {canEdit ? (
              <div className="flex gap-2">
                <Button size="sm" variant="outline" disabled={busy} onClick={addSuggestions}><Plus className="w-3.5 h-3.5 mr-1" /> Add assigned outlets</Button>
                <Button size="sm" variant="primary" disabled={busy} onClick={save}><Save className="w-3.5 h-3.5 mr-1" /> Save targets</Button>
              </div>
            ) : (
              <span className="text-[11px] text-on-surface-variant">
                {list?.locked ? 'Month closed: targets are locked.' : 'Read only - targets are set by your Team Leader or the admin.'}
              </span>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="targets-grid">
              <thead className="bg-surface-container-low text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr>
                  <th className="px-2 py-2 text-left">Party / outlet</th>
                  <th className="px-2 py-2 text-right">Sales target</th>
                  <th className="px-2 py-2 text-right">Current collection</th>
                  <th className="px-2 py-2 text-right">Old outstanding</th>
                  <th className="px-2 py-2 text-right">Total collection</th>
                  <th className="px-2 py-2 text-right">Sales achieved</th>
                  <th className="px-2 py-2 text-right">Collected (cur / old)</th>
                  <th className="px-2 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {drafts.length === 0 ? (
                  <tr><td colSpan={8} className="px-2 py-6 text-center text-on-surface-variant">No targets for this month.</td></tr>
                ) : drafts.map((d) => {
                  const total = Number(d.current_collection_target || 0) + Number(d.old_outstanding_collection_target || 0);
                  return (
                    <tr key={d.id || d.customer_id}>
                      <td className="px-2 py-1.5">
                        <div className="font-semibold text-on-surface">{d.outlet_name}</div>
                        {d.hint && <div className="text-[10px] text-on-surface-variant">{d.hint}</div>}
                        {d.row?.flags.map((f) => (
                          <div key={f} className="text-[10px] text-amber-700 flex items-center gap-1"><AlertTriangle className="w-3 h-3" />{FLAG_LABEL[f] || f}</div>
                        ))}
                      </td>
                      {(['sales_target', 'current_collection_target', 'old_outstanding_collection_target'] as const).map((k) => (
                        <td key={k} className="px-2 py-1.5 text-right">
                          {canEdit ? (
                            <input aria-label={`${k} ${d.outlet_name}`} className={CELL} inputMode="decimal" value={d[k]}
                                   onChange={(e) => edit(d, k, e.target.value)} />
                          ) : formatMoney(d[k])}
                        </td>
                      ))}
                      <td className="px-2 py-1.5 text-right font-semibold">{formatMoney(total)}</td>
                      <td className="px-2 py-1.5 text-right">
                        {d.row ? `${formatMoney(d.row.sales_achieved)}${d.row.sales_pct != null ? ` (${d.row.sales_pct}%)` : ''}` : '—'}
                      </td>
                      <td className="px-2 py-1.5 text-right">
                        {d.row ? `${formatMoney(d.row.collection_achieved)} (${formatMoney(d.row.current_collection_achieved)} / ${formatMoney(d.row.old_outstanding_collection_achieved)})` : '—'}
                      </td>
                      <td className="px-2 py-1.5 text-right">
                        {canEdit && (
                          <button type="button" aria-label={`Remove ${d.outlet_name}`} className="text-on-surface-variant hover:text-error" onClick={() => remove(d)}>
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              {drafts.length > 0 && (
                <tfoot><tr className="font-semibold"><td className="px-2 py-2">Total collection planned</td><td colSpan={3} /><td className="px-2 py-2 text-right">{formatMoney(draftTotal)}</td><td colSpan={3} /></tr></tfoot>
              )}
            </table>
          </div>
        </Card>
      )}
    </div>
  );
};

export default MonthlyTargetsPage;
