import { useCallback, useEffect, useMemo, useState } from 'react';
import { Building2, ChevronDown, ChevronRight, Save, Target, Users } from 'lucide-react';
import { apiClient } from '../../api/client';
import type { PlanAmounts, PlanFlag, PlanFos, PlanLevel, PlanTeam, TargetPlan } from '../../types';
import { Card } from '../ui/Card';
import { Button } from '../ui/Button';
import { ErrorBanner } from '../ui/ErrorBanner';
import { formatMoney, groupIndianInput } from '../../utils/money';

const CELL = 'h-8 w-28 rounded border border-outline-variant bg-surface px-1.5 text-right text-xs';
const F = ['sales_target', 'current_collection_target', 'old_outstanding_collection_target'] as const;
type Field = (typeof F)[number];
const LABEL: Record<Field, string> = { sales_target: 'Sales', current_collection_target: 'Current collection', old_outstanding_collection_target: 'Old outstanding' };
const n = (v: string | number | undefined | null) => Number(v || 0);
const pct = (p: number | null | undefined) => (p == null ? '—' : `${p.toFixed(1)}%`);
const clean = (v: string) => v.replace(/[^0-9.]/g, '');
const toVals = (a?: PlanAmounts | null): Record<Field, string> =>
  ({ sales_target: String(n(a?.sales_target)), current_collection_target: String(n(a?.current_collection_target)),
    old_outstanding_collection_target: String(n(a?.old_outstanding_collection_target)) });

interface Props {
  month: string;
  /** bump to reload (e.g. after FOS targets or outlet targets were saved elsewhere on the page) */
  refreshKey?: number;
  onLoaded?: (plan: TargetPlan) => void;
  onSaved?: () => void;
}

function Progress({ label, target, achieved, p }: { label: string; target: number; achieved: string; p: number | null }) {
  const w = Math.min(Math.max(p ?? 0, 0), 100);
  return (
    <div className="rounded-lg border border-outline-variant p-2.5 text-xs">
      <div className="flex justify-between font-semibold"><span>{label}</span><span className="text-primary">{pct(p)}</span></div>
      <div className="mt-1 h-1.5 rounded bg-surface-container-highest"><div className="h-1.5 rounded bg-primary" style={{ width: `${w}%` }} /></div>
      <div className="mt-1 text-on-surface-variant">Target {formatMoney(target)} · Actual (Tally) {formatMoney(achieved)}</div>
    </div>
  );
}

function StillToPlan({ f }: { f: PlanFos }) {
  if (!f.target.set) return <span className="text-on-surface-variant">no target yet</span>;
  if (f.outlet_planning.over_planned) return <span className="font-semibold text-rose-700">outlets exceed the target</span>;
  if (f.outlet_planning.complete) return <span className="font-semibold text-emerald-700">fully planned</span>;
  return (
    <span className="text-amber-700">
      {formatMoney(f.outlet_planning.still_to_plan_sales)} sales · {formatMoney(f.outlet_planning.still_to_plan_collection)} coll.
    </span>
  );
}

function Flags({ flags }: { flags?: PlanFlag[] }) {
  if (!flags?.length) return null;
  return (
    <>
      {flags.map((f) => (
        <div key={f.code} className="text-[10px] font-normal text-amber-700" data-testid={`flag-${f.code}`}>⚠ {f.message}</div>
      ))}
    </>
  );
}

function Reconciliation({ plan }: { plan: TargetPlan }) {
  const items = plan.reconciliation || [];
  if (!items.length) return null;
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900" data-testid="plan-reconciliation">
      <div className="font-semibold">Saved targets that need reconciliation ({items.length})</div>
      <p className="text-[11px]">These were saved earlier and are kept exactly as they are. Review and correct them; nothing is changed automatically.</p>
      <ul className="mt-1 list-disc pl-5">
        {items.map((i, k) => <li key={k}><b>{i.name}</b>{i.team_leader ? ` (team of ${i.team_leader})` : ''}: {i.message}</li>)}
      </ul>
    </div>
  );
}

const FLOW_TEXT: Record<string, string> = {
  COMPANY: 'No Team Leader is configured: set the company target below; field officers are assigned directly by the admin.',
  SINGLE_TEAM_LEADER: 'One Team Leader is configured: assign the month’s target straight to the Team Leader. That target is the company budget (not added on top).',
  MULTIPLE_TEAM_LEADERS: 'Several Team Leaders are configured: set the company budget, then split it among the Team Leaders. Together they cannot exceed it.',
};

function FosMonitor({ rows }: { rows: PlanFos[] }) {
  if (!rows.length) return <p className="px-2 py-3 text-xs text-on-surface-variant">No field officers in this team.</p>;
  return (
    <table className="w-full text-xs" data-testid="plan-fos-table">
      <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
        <tr>
          <th className="px-2 py-1.5 text-left">Field officer</th>
          <th className="px-2 py-1.5 text-right">Sales target</th>
          <th className="px-2 py-1.5 text-right">Collection target (cur / old)</th>
          <th className="px-2 py-1.5 text-right">Sales actual</th>
          <th className="px-2 py-1.5 text-right">Collected</th>
          <th className="px-2 py-1.5 text-right">Still to plan (outlets)</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-surface-container-highest">
        {rows.map((f) => (
          <tr key={f.employee_id}>
            <td className="px-2 py-1.5 font-semibold">{f.employee_name}<Flags flags={f.flags} /></td>
            <td className="px-2 py-1.5 text-right">{f.target.set ? formatMoney(f.target.sales_goal) : '—'}</td>
            <td className="px-2 py-1.5 text-right">
              {f.target.set ? `${formatMoney(f.target.collection_goal)} (${formatMoney(f.target.current_collection_goal)} / ${formatMoney(f.target.old_outstanding_collection_goal)})` : '—'}
            </td>
            <td className="px-2 py-1.5 text-right">{formatMoney(f.actual.sales_achieved)}{f.target.set ? ` (${pct(f.sales_pct)})` : ''}</td>
            <td className="px-2 py-1.5 text-right">{formatMoney(f.actual.collection_achieved)}{f.target.set ? ` (${pct(f.collection_pct)})` : ''}</td>
            <td className="px-2 py-1.5 text-right"><StillToPlan f={f} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function LevelCards({ level, title }: { level: PlanLevel; title: string }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      <Progress label={`${title} sales`} target={n(level.sales_target)} achieved={level.sales_achieved} p={level.sales_pct} />
      <Progress label={`${title} collection`} target={n(level.collection_target)} achieved={level.collection_achieved} p={level.collection_pct} />
    </div>
  );
}

/**
 * Release 3.5 target planning hierarchy, one view per role:
 *   Admin        company target -> assigns it to Team Leaders; monitors teams, FOS and their outlet planning
 *   Team Leader  his assigned target, what is allocated to his FOS and what is left (the FOS split is in the table below)
 *   FOS          his own target, actuals from Tally and what he still has to split across his outlets
 * Every figure the user types is checked live against the level above; the server enforces the same caps.
 */
export function PlanningHierarchy({ month, refreshKey = 0, onLoaded, onSaved }: Props) {
  const [plan, setPlan] = useState<TargetPlan | null>(null);
  const [company, setCompany] = useState<Record<Field, string>>(toVals());
  const [tls, setTls] = useState<Record<string, Record<Field, string>>>({});
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const p = await apiClient.getTargetPlan(month);
      setPlan(p);
      setCompany(toVals(p.company));
      setTls(Object.fromEntries(p.teams.map((t) => [t.team_leader_id, toVals(t)])));
      onLoaded?.(p);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the target plan');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month]);

  useEffect(() => { void load(); }, [load, refreshKey]);

  // Live: what is typed for the Team Leaders + what direct FOS already hold, against the typed company target.
  const live = useMemo(() => {
    const direct = { sales_target: 0, current_collection_target: 0, old_outstanding_collection_target: 0 } as Record<Field, number>;
    for (const f of plan?.direct_fos || []) {
      if (!f.target.set) continue;
      direct.sales_target += n(f.target.sales_goal);
      direct.current_collection_target += n(f.target.current_collection_goal);
      direct.old_outstanding_collection_target += n(f.target.old_outstanding_collection_goal);
    }
    const assigned = { ...direct };
    for (const v of Object.values(tls)) for (const k of F) assigned[k] += n(v[k]);
    const derived = plan?.company?.source === 'TEAM_LEADER';     // Case B: the Team Leader target IS the budget
    const left = Object.fromEntries(F.map((k) => [k, derived ? 0 : n(company[k]) - assigned[k]])) as Record<Field, number>;
    return { direct, assigned, left, over: F.filter((k) => left[k] < 0), derived };
  }, [plan, tls, company]);

  const dirtyTl = (t: PlanTeam) => F.some((k) => n(tls[t.team_leader_id]?.[k]) !== n(t[k]));
  const dirtyCompany = !!plan?.company && plan.company.source !== 'TEAM_LEADER' && F.some((k) => n(company[k]) !== n(plan.company?.[k]));

  const saveAdmin = async () => {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      let saved = 0;
      // Order so a re-split never trips the caps half-way: a raised company target first, a lowered one last;
      // Team Leaders being lowered before those being raised.
      const companyDown = dirtyCompany && F.some((k) => n(company[k]) < n(plan.company?.[k]));
      if (dirtyCompany && !companyDown) {
        await apiClient.saveCompanyTarget({ month, ...company });
        saved += 1;
      }
      const changed = plan.teams.filter(dirtyTl);
      const down = changed.filter((t) => F.some((k) => n(tls[t.team_leader_id][k]) < n(t[k])));
      for (const t of [...down, ...changed.filter((x) => !down.includes(x))]) {
        await apiClient.saveTeamLeaderTarget(t.team_leader_id, { month, ...tls[t.team_leader_id] });
        saved += 1;
      }
      if (companyDown) {
        await apiClient.saveCompanyTarget({ month, ...company });
        saved += 1;
      }
      setNotice(saved ? `Saved ${saved} target${saved === 1 ? '' : 's'}.` : 'Nothing changed.');
      await load();
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
      await load();
    } finally {
      setBusy(false);
    }
  };

  if (!plan) {
    return error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null;
  }
  const lockNote = plan.locked ? 'Month closed: targets are locked.' : plan.past_month ? 'Past month: only an admin can revise it.' : null;

  // ---------------- FOS ----------------
  if (plan.viewer === 'FOS') {
    const me = plan.me;
    return (
      <Card className="space-y-3" data-testid="plan-fos">
        <div className="flex items-center gap-2">
          <Target className="w-4 h-4 text-primary" />
          <h3 className="font-headline-sm text-sm font-bold text-primary">My target for the month</h3>
        </div>
        {!me || !me.target.set ? (
          <p className="text-xs text-on-surface-variant">Your Team Leader has not assigned your target for this month yet.</p>
        ) : (
          <>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              <Progress label="Sales" target={n(me.target.sales_goal)} achieved={me.actual.sales_achieved} p={me.sales_pct} />
              <Progress label="Collection" target={n(me.target.collection_goal)} achieved={me.actual.collection_achieved} p={me.collection_pct} />
              <div className="rounded-lg border border-outline-variant p-2.5" data-testid="plan-still-to-plan">
                <div className="font-semibold">Still to plan across your outlets</div>
                <div className="mt-1">Sales <b>{formatMoney(me.outlet_planning.still_to_plan_sales)}</b></div>
                <div>Collection <b>{formatMoney(me.outlet_planning.still_to_plan_collection)}</b></div>
              </div>
            </div>
            <p className="text-[11px] text-on-surface-variant">
              Collection target: current {formatMoney(me.target.current_collection_goal)} · old outstanding {formatMoney(me.target.old_outstanding_collection_goal)}.
              Collected so far: current {formatMoney(me.actual.current_collection_achieved)} · old {formatMoney(me.actual.old_outstanding_collection_achieved)}
              {n(me.actual.unallocated_collection) > 0 ? ` · ${formatMoney(me.actual.unallocated_collection)} without a bill reference` : ''}.
              {' '}Split your target across your outlets in the table below.
            </p>
          </>
        )}
        {lockNote && <p className="text-[11px] text-on-surface-variant">{lockNote}</p>}
      </Card>
    );
  }

  // ---------------- Team Leader ----------------
  if (plan.viewer === 'TEAM_LEADER') {
    const t = plan.teams[0];
    if (!t) return null;
    return (
      <Card className="space-y-3" data-testid="plan-team-leader">
        <div className="flex items-center gap-2">
          <Users className="w-4 h-4 text-primary" />
          <h3 className="font-headline-sm text-sm font-bold text-primary">My team target</h3>
        </div>
        <Reconciliation plan={plan} />
        {!t.set ? (
          <p className="text-xs text-on-surface-variant">The admin has not assigned your team target for this month yet.</p>
        ) : (
          <>
            <table className="w-full text-xs" data-testid="plan-tl-allocation">
              <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                <tr><th className="px-2 py-1.5 text-left" /><th className="px-2 py-1.5 text-right">Assigned to me</th>
                  <th className="px-2 py-1.5 text-right">Allocated to my FOS</th><th className="px-2 py-1.5 text-right">Unallocated</th></tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {F.map((k) => (
                  <tr key={k}>
                    <td className="px-2 py-1.5 font-semibold">{LABEL[k]}</td>
                    <td className="px-2 py-1.5 text-right">{formatMoney(t[k])}</td>
                    <td className="px-2 py-1.5 text-right">{formatMoney(t.allocated?.[k])}</td>
                    <td className="px-2 py-1.5 text-right font-semibold text-amber-700">{formatMoney(t.unallocated?.[k])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Flags flags={t.flags} />
            <LevelCards level={t} title="Team" />
          </>
        )}
        <div className="flex items-center justify-between text-[11px] text-on-surface-variant">
          <span>{t.outlet_planning_complete} of {t.fos_count} field officers have split their whole target across outlets.</span>
          {lockNote && <span>{lockNote}</span>}
        </div>
        <FosMonitor rows={t.fos} />
      </Card>
    );
  }

  // ---------------- Admin / Accountant ----------------
  const c = plan.company;
  if (!c) return null;
  const canEdit = !!c.can_edit;
  const canAssign = !!plan.can_assign_team_leaders;
  const anyDirty = dirtyCompany || plan.teams.some(dirtyTl);
  return (
    <Card className="space-y-4" data-testid="plan-admin">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Building2 className="w-4 h-4 text-primary" />
          <h3 className="font-headline-sm text-sm font-bold text-primary">Company target and Team Leaders</h3>
        </div>
        {(canEdit || canAssign) ? (
          <div className="flex items-center gap-2">
            {anyDirty && <span className="text-[11px] font-semibold text-amber-700" data-testid="plan-unsaved">unsaved changes</span>}
            <Button size="sm" variant="primary" disabled={busy || live.over.length > 0} onClick={saveAdmin}>
              <Save className="w-3.5 h-3.5 mr-1" /> Save targets
            </Button>
          </div>
        ) : (
          <span className="text-[11px] text-on-surface-variant">{lockNote || 'Read only.'}</span>
        )}
      </div>
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-800">{notice}</div>}
      {plan.flow && (
        <p className="rounded-lg bg-surface-container-low p-2 text-xs text-on-surface" data-testid="plan-flow">{FLOW_TEXT[plan.flow]}</p>
      )}
      <Reconciliation plan={plan} />

      <div className="overflow-x-auto">
        <table className="w-full text-xs" data-testid="plan-company-table">
          <thead className="bg-surface-container-low text-[10px] uppercase tracking-wider text-on-surface-variant">
            <tr>
              <th className="px-2 py-2 text-left">Level</th>
              {F.map((k) => <th key={k} className="px-2 py-2 text-right">{LABEL[k]}</th>)}
              <th className="px-2 py-2 text-right">Sales actual (Tally)</th>
              <th className="px-2 py-2 text-right">Collected</th>
              <th className="px-2 py-2 text-right">FOS planned outlets</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-container-highest">
            <tr className="font-semibold bg-surface-container-lowest">
              <td className="px-2 py-1.5">
                {live.derived ? 'Company budget' : 'Company target'}
                {dirtyCompany && <span className="ml-1.5 text-[10px] text-amber-700">unsaved</span>}
                {live.derived && <div className="text-[10px] font-normal text-on-surface-variant">= the Team Leader target below (one Team Leader; not counted twice)</div>}
              </td>
              {F.map((k) => (
                <td key={k} className="px-2 py-1.5 text-right">
                  {live.derived ? formatMoney(live.assigned[k]) : canEdit ? (
                    <input aria-label={`Company ${LABEL[k]} target`} className={CELL} inputMode="decimal" value={groupIndianInput(company[k])}
                           onChange={(e) => setCompany({ ...company, [k]: clean(e.target.value) })} />
                  ) : formatMoney(c[k])}
                </td>
              ))}
              <td className="px-2 py-1.5 text-right">{formatMoney(c.sales_achieved)} ({pct(n(company.sales_target) > 0 ? (n(c.sales_achieved) / n(company.sales_target)) * 100 : null)})</td>
              <td className="px-2 py-1.5 text-right">{formatMoney(c.collection_achieved)}</td>
              <td />
            </tr>
            {plan.teams.map((t) => {
              const v = tls[t.team_leader_id] || toVals(t);
              const isOpen = !!open[t.team_leader_id];
              return (
                <tr key={t.team_leader_id} className="align-top">
                  <td className="px-2 py-1.5" colSpan={isOpen ? 7 : 1}>
                    <button type="button" className="flex items-center gap-1 font-semibold text-on-surface"
                            aria-expanded={isOpen} onClick={() => setOpen({ ...open, [t.team_leader_id]: !isOpen })}>
                      {isOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                      {t.team_leader_name} <span className="font-normal text-on-surface-variant">(Team Leader)</span>
                      {dirtyTl(t) && <span className="ml-1.5 text-[10px] text-amber-700">unsaved</span>}
                    </button>
                    {isOpen ? (
                      <div className="mt-2 space-y-2">
                        <div className="flex flex-wrap gap-3">
                          {F.map((k) => (
                            <label key={k} className="text-[11px] text-on-surface-variant">
                              {LABEL[k]}{' '}
                              {canAssign ? (
                                <input aria-label={`${t.team_leader_name} ${LABEL[k]} target`} className={CELL} inputMode="decimal" value={groupIndianInput(v[k])}
                                       onChange={(e) => setTls({ ...tls, [t.team_leader_id]: { ...v, [k]: clean(e.target.value) } })} />
                              ) : <b>{formatMoney(t[k])}</b>}
                              <span className="ml-1">· to FOS {formatMoney(t.allocated?.[k])} · left {formatMoney(Math.max(n(v[k]) - n(t.allocated?.[k]), 0))}</span>
                            </label>
                          ))}
                        </div>
                        <FosMonitor rows={t.fos} />
                      </div>
                    ) : (
                      <div className="pl-5 text-[10px] text-on-surface-variant">
                        {t.set
                          ? `to FOS ${formatMoney(t.allocated?.sales_target)} · unallocated ${formatMoney(Math.max(n(v.sales_target) - n(t.allocated?.sales_target), 0))}`
                          : n(t.allocated?.sales_target) > 0
                            ? `no Team Leader target yet · ${formatMoney(t.allocated?.sales_target)} of FOS targets saved earlier (needs reconciliation)`
                            : 'no Team Leader target yet'}
                        <Flags flags={t.flags} />
                      </div>
                    )}
                  </td>
                  {!isOpen && (
                    <>
                      {F.map((k) => (
                        <td key={k} className="px-2 py-1.5 text-right">
                          {canAssign ? (
                            <input aria-label={`${t.team_leader_name} ${LABEL[k]} target`} className={CELL} inputMode="decimal" value={groupIndianInput(v[k])}
                                   onChange={(e) => setTls({ ...tls, [t.team_leader_id]: { ...v, [k]: clean(e.target.value) } })} />
                          ) : formatMoney(t[k])}
                        </td>
                      ))}
                      <td className="px-2 py-1.5 text-right">{formatMoney(t.sales_achieved)}{n(v.sales_target) > 0 ? ` (${pct((n(t.sales_achieved) / n(v.sales_target)) * 100)})` : ''}</td>
                      <td className="px-2 py-1.5 text-right">{formatMoney(t.collection_achieved)}</td>
                      <td className="px-2 py-1.5 text-right">{t.outlet_planning_complete} / {t.fos_count}</td>
                    </>
                  )}
                </tr>
              );
            })}
            {(plan.direct_fos || []).length > 0 && (
              <tr>
                <td className="px-2 py-1.5">FOS without a Team Leader <span className="text-on-surface-variant">({plan.direct_fos!.filter((f) => f.target.set).length} with a target)</span></td>
                {F.map((k) => <td key={k} className="px-2 py-1.5 text-right">{formatMoney(live.direct[k])}</td>)}
                <td colSpan={3} />
              </tr>
            )}
          </tbody>
          <tfoot>
            {!live.derived && (
            <tr className="font-semibold" data-testid="plan-company-left">
              <td className="px-2 py-2">{plan.teams.length ? 'Company target not yet assigned' : 'Company target not yet assigned to field officers'}</td>
              {F.map((k) => (
                <td key={k} className={`px-2 py-2 text-right ${live.left[k] < 0 ? 'text-error' : 'text-amber-700'}`}>
                  {live.left[k] < 0 ? `over by ${formatMoney(-live.left[k])}` : formatMoney(live.left[k])}
                </td>
              ))}
              <td colSpan={3} />
            </tr>
            )}
          </tfoot>
        </table>
      </div>
      {live.over.length > 0 && (
        <p className="text-xs text-error" role="alert">
          Team Leader targets add up to more than the company target ({live.over.map((k) => LABEL[k].toLowerCase()).join(', ')}). Lower them or raise the company target.
        </p>
      )}
      {(plan.direct_fos || []).length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-on-surface-variant">Field officers without a Team Leader (assigned by the admin)</summary>
          <FosMonitor rows={plan.direct_fos!} />
        </details>
      )}
      <p className="text-[11px] text-on-surface-variant">{plan.rules}</p>
    </Card>
  );
}
