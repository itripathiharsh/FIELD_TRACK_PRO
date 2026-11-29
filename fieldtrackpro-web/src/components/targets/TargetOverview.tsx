import { useMemo, useState } from 'react';
import { Target } from 'lucide-react';
import type { TargetSummary } from '../../types';
import { Card } from '../ui/Card';
import { formatMoney } from '../../utils/money';
import { formatCalendarDate, formatMonthLabel } from '../../utils/ist';

interface Props {
  summary: TargetSummary | null;
  loading?: boolean;
  /** Admin / Team Leader: show the per-FOS table. */
  showFosTable?: boolean;
}

const pctLabel = (p: number | null) => (p == null ? '—' : `${p.toFixed(1)}%`);

function Progress({ pct }: { pct: number | null }) {
  const w = Math.max(0, Math.min(100, pct ?? 0));
  return (
    <div className="h-2 w-full rounded-full bg-surface-container-highest overflow-hidden" role="progressbar"
         aria-valuenow={pct ?? 0} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded-full bg-primary" style={{ width: `${w}%` }} />
    </div>
  );
}

/** One measure, cumulative actual (solid line) against the month's target (dashed reference line). */
function CumulativeChart({ title, points, target, testId }: {
  title: string; points: Array<{ date: string; value: number | null }>; target: number; testId: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 560, H = 180, P = { l: 8, r: 8, t: 12, b: 22 };
  const known = points.filter((p) => p.value != null) as Array<{ date: string; value: number }>;
  const max = Math.max(target, ...known.map((p) => p.value), 1) * 1.08;
  const x = (i: number) => P.l + (i / Math.max(points.length - 1, 1)) * (W - P.l - P.r);
  const y = (v: number) => H - P.b - (v / max) * (H - P.t - P.b);
  const path = known.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ');
  const h = hover != null ? points[hover] : null;
  return (
    <div data-testid={testId}>
      <div className="flex items-baseline justify-between mb-1">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-on-surface">{title}</h4>
        <span className="text-[11px] text-on-surface-variant">
          {h ? `${formatCalendarDate(h.date)}: ${h.value == null ? 'not yet' : formatMoney(h.value)}` : `Target ${formatMoney(target)}`}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto text-primary" role="img"
           aria-label={`${title}: cumulative actual against a target of ${formatMoney(target)}`}
           onMouseLeave={() => setHover(null)}>
        <line x1={P.l} x2={W - P.r} y1={H - P.b} y2={H - P.b} className="stroke-outline-variant" strokeWidth={1} />
        {target > 0 && (
          <>
            <line x1={P.l} x2={W - P.r} y1={y(target)} y2={y(target)} stroke="currentColor" strokeOpacity={0.45}
                  strokeWidth={1.5} strokeDasharray="5 4" />
            <text x={W - P.r} y={y(target) - 4} textAnchor="end" className="fill-on-surface-variant" fontSize={10}>Target</text>
          </>
        )}
        {path && <path d={path} fill="none" stroke="currentColor" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />}
        {h && h.value != null && (
          <>
            <line x1={x(hover!)} x2={x(hover!)} y1={P.t} y2={H - P.b} className="stroke-outline" strokeWidth={1} />
            <circle cx={x(hover!)} cy={y(h.value)} r={4} fill="currentColor" stroke="white" strokeWidth={2} />
          </>
        )}
        <text x={P.l} y={H - 6} fontSize={10} className="fill-on-surface-variant">{points[0] ? formatCalendarDate(points[0].date) : ''}</text>
        <text x={W - P.r} y={H - 6} fontSize={10} textAnchor="end" className="fill-on-surface-variant">
          {points.length ? formatCalendarDate(points[points.length - 1].date) : ''}
        </text>
        {points.map((p, i) => (
          <rect key={p.date} x={x(i) - (W / points.length) / 2} y={P.t} width={W / points.length} height={H - P.t - P.b}
                fill="transparent" onMouseEnter={() => setHover(i)} />
        ))}
      </svg>
    </div>
  );
}

/**
 * Release 3.5: the month's Target vs Achievement overview, shared by the Dashboard (FOS = own, Team Leader = team,
 * Admin = company) and Monthly Planning. All figures come from /targets/summary.
 */
export function TargetOverview({ summary, loading, showFosTable }: Props) {
  const t = summary?.totals;
  const chartPoints = useMemo(() => ({
    sales: (summary?.daily || []).map((d) => ({ date: d.date, value: d.sales == null ? null : Number(d.sales) })),
    collection: (summary?.daily || []).map((d) => ({ date: d.date, value: d.collection == null ? null : Number(d.collection) })),
  }), [summary]);
  const scopeLabel = summary?.scope === 'FOS' ? 'Individual' : summary?.scope === 'TEAM' ? 'Team' : 'Company';

  return (
    <Card className="space-y-4" data-testid="target-overview">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Target className="w-5 h-5 text-primary" />
          <h3 className="font-headline-sm text-base font-bold text-primary">
            Target vs Achievement{summary ? ` · ${formatMonthLabel(summary.period)}` : ''}
          </h3>
          {summary && <span className="rounded bg-surface-container px-2 py-0.5 text-[10px] font-semibold uppercase text-on-surface-variant">{scopeLabel}</span>}
          {summary?.locked && <span className="rounded bg-surface-container px-2 py-0.5 text-[10px] font-semibold uppercase text-on-surface-variant">Month closed</span>}
        </div>
        {t && <span className="text-[11px] text-on-surface-variant">{t.outlets} outlets · {t.fos} FOS with targets</span>}
      </div>

      {summary?.goals && summary.goals.fos_with_goal > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3" data-testid="target-goal-line">
          {[
            { k: 'Sales target', goal: summary.goals.sales_goal, ach: summary.goals.sales_achieved, rem: summary.goals.sales_remaining, p: summary.goals.sales_pct },
            { k: 'Collection target', goal: summary.goals.collection_goal, ach: summary.goals.collection_achieved, rem: summary.goals.collection_remaining, p: summary.goals.collection_pct },
          ].map((g) => (
            <div key={g.k} className="rounded-xl bg-surface-container-low p-3 space-y-1.5">
              <div className="flex items-baseline justify-between text-xs">
                <span className="font-semibold uppercase tracking-wider text-on-surface">{g.k} · {summary.goals!.fos_with_goal} FOS · all their outlets</span>
                <span className="font-bold text-primary">{pctLabel(g.p)}</span>
              </div>
              <Progress pct={g.p} />
              <div className="text-[11px] text-on-surface-variant">Goal {formatMoney(g.goal)} · Achieved {formatMoney(g.ach)} · Remaining {formatMoney(g.rem)}</div>
            </div>
          ))}
        </div>
      )}

      {summary?.goals && summary.goals.fos_with_goal > 0 && t && t.targets > 0 && (
        <p className="text-[11px] text-on-surface-variant">
          The first line counts every outlet of the field officers; the cards below count only the outlets they have
          given a target to - so the two percentages differ until every outlet is planned.
        </p>
      )}

      {loading && !summary ? (
        <p className="text-sm text-on-surface-variant">Loading targets…</p>
      ) : !t || t.targets === 0 ? (
        <p className="text-sm text-on-surface-variant" data-testid="target-overview-empty">
          No targets for this month yet. They are set in Monthly Planning › Targets.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {[
              { k: 'Sales', target: t.sales_target, achieved: t.sales_achieved, remaining: t.sales_remaining, pct: t.sales_pct,
                extra: null },
              { k: 'Collection', target: t.collection_target, achieved: t.collection_achieved, remaining: t.collection_remaining,
                pct: t.collection_pct,
                extra: `Current ${formatMoney(t.current_collection_achieved)} of ${formatMoney(t.current_collection_target)} · Old outstanding ${formatMoney(t.old_outstanding_collection_achieved)} of ${formatMoney(t.old_outstanding_collection_target)}${Number(t.unallocated_collection) > 0 ? ` · Without bill reference ${formatMoney(t.unallocated_collection)}` : ''}` },
            ].map((b) => (
              <div key={b.k} className="rounded-xl border border-outline-variant p-3 space-y-2" data-testid={`target-${b.k.toLowerCase()}`}>
                <div className="flex items-baseline justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-on-surface">{b.k} · {t.outlets} outlet{t.outlets === 1 ? '' : 's'} with a target</span>
                  <span className="text-lg font-bold text-primary">{pctLabel(b.pct)}</span>
                </div>
                <Progress pct={b.pct} />
                <dl className="grid grid-cols-3 gap-2 text-xs">
                  <div><dt className="text-on-surface-variant">Target</dt><dd className="font-semibold text-on-surface">{formatMoney(b.target)}</dd></div>
                  <div><dt className="text-on-surface-variant">Achieved</dt><dd className="font-semibold text-on-surface">{formatMoney(b.achieved)}</dd></div>
                  <div><dt className="text-on-surface-variant">Remaining</dt><dd className="font-semibold text-on-surface">{formatMoney(b.remaining)}</dd></div>
                </dl>
                {b.extra && <p className="text-[11px] text-on-surface-variant">{b.extra}</p>}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <CumulativeChart title="Sales this month (cumulative)" points={chartPoints.sales} target={Number(t.sales_target)} testId="target-chart-sales" />
            <CumulativeChart title="Collection this month (cumulative)" points={chartPoints.collection} target={Number(t.collection_target)} testId="target-chart-collection" />
          </div>
          {showFosTable && summary && summary.fos.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs" data-testid="target-fos-table">
                <thead className="text-left text-[10px] uppercase tracking-wider text-on-surface-variant">
                  <tr>
                    <th className="py-1.5">FOS</th><th className="text-right">Outlets</th>
                    <th className="text-right">Sales target</th><th className="text-right">Sales achieved</th><th className="text-right">%</th>
                    <th className="text-right">Collection target</th><th className="text-right">Collected</th><th className="text-right">%</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-container-highest">
                  {summary.fos.map((f) => (
                    <tr key={f.employee_id}>
                      <td className="py-1.5 font-semibold">{f.employee_name}</td>
                      <td className="text-right">{f.outlets}</td>
                      <td className="text-right">{formatMoney(f.sales_target)}</td>
                      <td className="text-right">{formatMoney(f.sales_achieved)}</td>
                      <td className="text-right">{pctLabel(f.sales_pct)}</td>
                      <td className="text-right">{formatMoney(f.collection_target)}</td>
                      <td className="text-right">{formatMoney(f.collection_achieved)}</td>
                      <td className="text-right">{pctLabel(f.collection_pct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-[11px] text-on-surface-variant">{summary?.rules}</p>
        </>
      )}
    </Card>
  );
}

export default TargetOverview;
