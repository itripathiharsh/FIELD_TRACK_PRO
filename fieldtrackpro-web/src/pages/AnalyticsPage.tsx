import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowDownRight, ArrowUpRight, BarChart3, Building2, IndianRupee, LayoutGrid, Table2, Tags, Users } from 'lucide-react';
import { apiClient } from '../api/client';
import type { AnalyticsData, AnalyticsFosData, Territory } from '../types';
import type { BrandFilterOption } from '../utils/biFilters';
import { SHOW_DISCONTINUED_BRANDS } from '../utils/biFilters';
import { PageHeader } from '../components/ui/PageHeader';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { DataTable, Donut, GroupedBars, HBars, Legend, LineChart, LineCompare, Sparkline } from '../components/analytics/Charts';
import { OTHER, SERIES, ordinal, short } from '../components/analytics/chartUtils';
import { formatMoney } from '../utils/money';
import { istToday } from '../utils/ist';

const CONTROL =
  'h-9 rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary-container';
const SALES = SERIES[0];
const COLL = SERIES[1];
const PREV = '#a9c9f2';
const n = (v: string | number | null | undefined) => Number(v || 0);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const monthLabel = (m: string) => {
  const [y, mm] = m.split('-').map(Number);
  return `${MONTHS[mm - 1]} ${String(y).slice(2)}`;
};
const monthLong = (m: string) => {
  const [y, mm] = m.split('-').map(Number);
  return `${MONTHS[mm - 1]} ${y}`;
};
const pctChange = (cur: number, prev: number) => (prev ? ((cur - prev) / Math.abs(prev)) * 100 : null);

function lastMonths(count: number): string[] {
  const [y0, m0] = istToday().slice(0, 7).split('-').map(Number);
  const out: string[] = [];
  let y = y0, m = m0;
  for (let i = 0; i < count; i++) {
    out.push(`${y}-${String(m).padStart(2, '0')}`);
    if (--m === 0) { m = 12; y -= 1; }
  }
  return out.reverse();
}

type TabId = 'overview' | 'brands' | 'money' | 'outlets' | 'team';
type Metric = 'sales' | 'collection';
const TABS: Array<{ id: TabId; label: string; icon: React.FC<{ className?: string }>; question: string }> = [
  { id: 'overview', label: 'Overview', icon: LayoutGrid, question: 'How is the business doing this month?' },
  { id: 'brands', label: 'Brands', icon: Tags, question: 'Which brands carry the business, and which are growing?' },
  { id: 'money', label: 'Money owed & collections', icon: IndianRupee, question: 'Is the money coming in, and how old is what is still owed?' },
  { id: 'outlets', label: 'Outlets & zones', icon: Building2, question: 'Who is buying, and where?' },
  { id: 'team', label: 'Field team', icon: Users, question: 'How is each field officer doing against last month?' },
];

const Chip: React.FC<{ change: number | null; small?: boolean }> = ({ change, small }) => {
  if (change == null || !Number.isFinite(change)) return <span className="text-[10px] text-on-surface-variant">new</span>;
  const up = change >= 0;
  return (
    <span className={`inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 font-semibold ${small ? 'text-[10px]' : 'text-[11px]'} ${up ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>
      {up ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}{Math.abs(change).toFixed(1)}%
    </span>
  );
};

/** One chart: title, a plain one-line takeaway, the chart or its table. */
const Panel: React.FC<{
  title: string; insight?: React.ReactNode; legend?: React.ReactNode; chart: React.ReactNode; table: React.ReactNode;
  testId: string; className?: string; actions?: React.ReactNode;
}> = ({ title, insight, legend, chart, table, testId, className = '', actions }) => {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className={`rounded-2xl border border-outline-variant/70 bg-surface p-4 shadow-sm ${className}`} data-testid={testId}>
      <div className="mb-3 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-on-surface">{title}</h3>
          {insight && <p className="mt-0.5 text-xs leading-relaxed text-on-surface-variant" data-testid={`${testId}-insight`}>{insight}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {actions}
          <button type="button" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}
                  className="flex items-center gap-1 rounded-lg border border-outline-variant px-2 py-1 text-[11px] text-on-surface-variant hover:bg-surface-container-low">
            {asTable ? <><BarChart3 className="h-3.5 w-3.5" /> Chart</> : <><Table2 className="h-3.5 w-3.5" /> Table</>}
          </button>
        </div>
      </div>
      {!asTable && legend && <div className="mb-2">{legend}</div>}
      {asTable ? table : chart}
    </section>
  );
};

const Kpi: React.FC<{ label: string; value: string; change?: number | null; spark?: number[]; color?: string; testId: string; hint?: string; unit?: string }> =
  ({ label, value, change, spark, color = SALES, testId, hint, unit }) => (
    <div className="rounded-2xl border border-outline-variant/70 bg-surface p-4 shadow-sm" data-testid={testId}>
      <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">{label}</div>
      <div className="mt-1 flex items-end justify-between gap-2">
        <div className="text-xl font-bold tabular-nums text-on-surface">{value}</div>
        {spark && <Sparkline values={spark} color={color} />}
      </div>
      {change !== undefined && (
        <div className="mt-1 flex items-center gap-1.5 text-[11px] text-on-surface-variant">
          {unit ? <span className={`font-semibold ${(change ?? 0) >= 0 ? 'text-emerald-700' : 'text-rose-700'}`}>{(change ?? 0) >= 0 ? '+' : ''}{(change ?? 0).toFixed(1)}{unit}</span>
            : <Chip change={change ?? null} />}
          <span>{hint ?? 'vs previous month'}</span>
        </div>
      )}
    </div>
  );

const Toggle: React.FC<{ value: string; options: Array<[string, string]>; onChange: (v: string) => void; label: string }> = ({ value, options, onChange, label }) => (
  <div className="flex rounded-lg border border-outline-variant p-0.5 text-[11px]" role="group" aria-label={label}>
    {options.map(([v, l]) => (
      <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}
              className={`rounded-md px-2 py-0.5 font-semibold ${value === v ? 'bg-primary text-on-primary' : 'text-on-surface-variant hover:bg-surface-container-low'}`}>{l}</button>
    ))}
  </div>
);

type DayPoint = AnalyticsFosData['daily']['points'][number];
const pick = (p: DayPoint, m: Metric, which: 'current' | 'previous') => {
  const v = p[`${m}_${which}` as const];
  return v == null ? null : n(v);
};

/**
 * Release 3.5: Statistics & Analytics, organised by business question (tabs):
 * Overview · Brands · Money owed & collections · Outlets & zones · Field team.
 * Same figures and brand rules as the dashboard and Financial & BI.
 */
export const AnalyticsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const tab = (params.get('tab') as TabId) || 'overview';
  const months = useMemo(() => (params.get('months') || lastMonths(6).join(',')).split(',').filter(Boolean).sort(), [params]);
  const brand = params.get('brand') || '';
  const zone = params.get('zone') || '';
  const history = SHOW_DISCONTINUED_BRANDS && params.get('history') === '1';
  const latest = months[months.length - 1];
  const teamMonth = params.get('team_month') || latest;
  const fosId = params.get('fos') || '';
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [daily, setDaily] = useState<AnalyticsFosData | null>(null);     // whole company, latest selected month
  const [team, setTeam] = useState<AnalyticsFosData | null>(null);       // field team tab
  const [zones, setZones] = useState<Territory[]>([]);
  const [brandOptions, setBrandOptions] = useState<BrandFilterOption[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [overviewMetric, setOverviewMetric] = useState<Metric>('sales');
  const [teamMetric, setTeamMetric] = useState<Metric>('sales');

  const setParam = useCallback((k: string, v: string) =>
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      if (v) p.set(k, v);
      else p.delete(k);
      return p;
    }, { replace: true }), [setParams]);

  useEffect(() => {
    let live = true;
    setError(null);
    apiClient.getAnalytics({ months, brand: brand || undefined, zoneId: zone || undefined, includeInactiveBrands: history })
      .then((d) => { if (live) setData(d); })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : 'Could not load the analytics'); });
    return () => { live = false; };
  }, [months, brand, zone, history]);
  useEffect(() => {
    let live = true;
    apiClient.getAnalyticsFos({ month: latest, includeInactiveBrands: history })
      .then((d) => { if (live) setDaily(d); }).catch(() => { if (live) setDaily(null); });
    return () => { live = false; };
  }, [latest, history]);
  useEffect(() => {
    if (tab !== 'team') return;
    let live = true;
    apiClient.getAnalyticsFos({ month: teamMonth, employeeId: fosId || undefined, includeInactiveBrands: history })
      .then((d) => { if (live) setTeam(d); })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : 'Could not load the field team figures'); });
    return () => { live = false; };
  }, [tab, teamMonth, fosId, history]);
  useEffect(() => { apiClient.getTerritories().then(setZones).catch(() => setZones([])); }, []);
  useEffect(() => { apiClient.getBrandFilterOptions(history).then(setBrandOptions).catch(() => setBrandOptions([])); }, [history]);

  const pickable = useMemo(() => {
    const set = new Set([...(data?.available_months || []).slice(0, 18), ...lastMonths(12), ...months]);
    return [...set].sort().slice(-24);
  }, [data, months]);
  const toggleMonth = (m: string) => {
    const next = months.includes(m) ? months.filter((x) => x !== m) : [...months, m];
    if (next.length) setParam('months', next.sort().join(','));
  };

  // ------------------------------------------------------------------ derived
  const monthly = useMemo(() => data?.monthly || [], [data]);
  const last = monthly[monthly.length - 1];
  const prev = monthly.length > 1 ? monthly[monthly.length - 2] : null;
  const labels = monthly.map((m) => monthLabel(m.month));

  const brandSlices = useMemo(() => {
    const rows = data?.brands || [];
    const top = rows.slice(0, 7).map((b, i) => ({ label: b.brand, value: n(b.total), color: SERIES[i] }));
    const rest = rows.slice(7).reduce((s, b) => s + n(b.total), 0);
    return rest > 0 ? [...top, { label: 'Other brands', value: rest, color: OTHER }] : top;
  }, [data]);
  const compareBrands = useMemo(() => (data?.brands || []).slice(0, 6), [data]);
  const monthColors = ordinal(months.length);
  const ageSlices = useMemo(() => {
    const cols = ordinal(5);
    return (data?.ageing?.buckets || []).map((b, i) => ({ label: b.label, value: n(b.amount), color: cols[i] }));
  }, [data]);
  const ageTotal = n(data?.ageing?.total);
  const over90 = ageSlices.find((s) => s.label === 'Over 90 days')?.value || 0;
  const zoneRows = useMemo(() => (data?.zones || []).slice(0, 10), [data]);
  const dayPoints = daily?.daily.points || [];

  // ------------------------------------------------------------------ takeaways
  const brandInsight = useMemo(() => {
    const rows = data?.brands || [];
    if (!rows.length) return null;
    const un = rows.find((b) => b.brand === 'Unattributed');
    const lead = rows.find((b) => b.brand !== 'Unattributed');
    return [lead ? `${lead.brand} is the biggest named brand (${lead.share ?? 0}% of sales).` : null,
      un && (un.share ?? 0) >= 20 ? `${un.share}% of sales have no brand in Tally yet, so brand figures are incomplete.` : null].filter(Boolean).join(' ');
  }, [data]);
  const brandMoveInsight = useMemo(() => {
    if (months.length < 2 || !compareBrands.length) return 'Pick two or more months above to compare brands.';
    const [a, b] = [months[0], months[months.length - 1]];
    const moves = compareBrands.filter((x) => x.brand !== 'Unattributed').map((x) => ({ brand: x.brand, d: n(x.by_month[b]) - n(x.by_month[a]) }));
    if (!moves.length) return null;
    const up = [...moves].sort((p, q) => q.d - p.d)[0];
    const down = [...moves].sort((p, q) => p.d - q.d)[0];
    return `From ${monthLabel(a)} to ${monthLabel(b)}: ${up.brand} ${up.d >= 0 ? 'grew' : 'fell'} the most (${up.d >= 0 ? '+' : ''}${short(up.d)})` +
      (down.brand !== up.brand && down.d < 0 ? `; ${down.brand} fell the most (${short(down.d)}).` : '.');
  }, [months, compareBrands]);
  const trendInsight = useMemo(() => {
    if (!monthly.length) return null;
    const best = [...monthly].sort((a, b) => n(b.sales) - n(a.sales))[0];
    return `Best sales month: ${monthLabel(best.month)} (${short(n(best.sales))}).`;
  }, [monthly]);
  const rateInsight = useMemo(() => {
    const rated = monthly.filter((m) => m.collection_rate != null);
    if (!rated.length) return null;
    const low = [...rated].sort((a, b) => (a.collection_rate ?? 0) - (b.collection_rate ?? 0))[0];
    return `Lowest: ${monthLabel(low.month)} - only ${low.collection_rate}% of that month's sales came back as payments. Above 100% means older dues were collected too.`;
  }, [monthly]);
  const zoneInsight = useMemo(() => {
    if (!zoneRows.length) return null;
    const all = n(data?.totals.sales);
    const rated = zoneRows.filter((z) => z.collection_rate != null && all > 0 && n(z.sales) / all >= 0.05);
    const low = rated.length > 1 ? [...rated].sort((a, b) => (a.collection_rate ?? 0) - (b.collection_rate ?? 0))[0] : null;
    return `${zoneRows[0].zone} brings ${all ? Math.round((n(zoneRows[0].sales) / all) * 100) : 0}% of sales.` + (low ? ` Weakest collection: ${low.zone} (${low.collection_rate}%).` : '');
  }, [zoneRows, data]);
  const outletsInsight = useMemo(() => {
    if (monthly.length < 2) return null;
    const a = monthly[0], b = monthly[monthly.length - 1];
    const d = b.active_outlets - a.active_outlets;
    return `${b.active_outlets} outlets bought in ${monthLabel(b.month)}, ${d === 0 ? 'the same as' : `${Math.abs(d)} ${d > 0 ? 'more' : 'fewer'} than`} in ${monthLabel(a.month)}.`;
  }, [monthly]);
  const sameDayText = (d: AnalyticsFosData | null, m: Metric) => {
    const sd = d?.same_day;
    if (!sd || !sd.day) return 'This month has not started yet.';
    const c = n(sd[`${m}_current` as const]), p = n(sd[`${m}_previous` as const]);
    const ch = pctChange(c, p);
    return `By day ${sd.day}: ${short(c)} this month vs ${short(p)} by the same day last month${ch == null ? '' : ` (${ch >= 0 ? '+' : ''}${ch.toFixed(1)}%)`}.`;
  };

  const showMonths = tab !== 'team';
  const question = TABS.find((t) => t.id === tab)?.question;
  const prevName = daily ? monthLong(daily.previous_month) : 'Last month';

  return (
    <div className="space-y-4">
      <PageHeader title="Statistics & Analytics" subtitle="How the business is moving - sales, money coming in, brands, outlets and the field team" />

      {/* tabs: one business question each */}
      <div className="flex flex-wrap gap-1.5 border-b border-outline-variant/70 pb-2" role="tablist" aria-label="Analytics sections">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => setParam('tab', t.id === 'overview' ? '' : t.id)}
                  className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${tab === t.id ? 'bg-primary text-on-primary shadow-sm' : 'text-on-surface-variant hover:bg-surface-container-low'}`}>
            <t.icon className="h-3.5 w-3.5" /> {t.label}
          </button>
        ))}
      </div>
      {question && <p className="-mt-1 text-xs italic text-on-surface-variant">{question}</p>}

      {/* filters */}
      <div className="space-y-3 rounded-2xl border border-outline-variant/70 bg-surface-container-lowest p-3" data-testid="analytics-filters">
        <div className="flex flex-wrap items-end gap-3">
          {tab !== 'team' && (
            <>
              <div>
                <label htmlFor="an-brand" className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Brand</label>
                <select id="an-brand" className={CONTROL} value={brand} onChange={(e) => setParam('brand', e.target.value)}>
                  <option value="">All brands</option>
                  {brandOptions.map((b) => <option key={b.name} value={b.name}>{b.name}{b.active === false ? ' (discontinued)' : ''}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="an-zone" className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Zone</label>
                <select id="an-zone" className={CONTROL} value={zone} onChange={(e) => setParam('zone', e.target.value)}>
                  <option value="">All zones</option>
                  {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
                </select>
              </div>
            </>
          )}
          {tab === 'team' && (
            <div>
              <label htmlFor="an-team-month" className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Month (compared with the month before)</label>
              <select id="an-team-month" className={CONTROL} value={teamMonth} onChange={(e) => setParam('team_month', e.target.value)}>
                {pickable.slice().reverse().map((m) => <option key={m} value={m}>{monthLong(m)}</option>)}
              </select>
            </div>
          )}
          {SHOW_DISCONTINUED_BRANDS && (
            <label className="flex items-center gap-2 pb-2 text-xs text-on-surface-variant">
              <input type="checkbox" checked={history} onChange={(e) => setParam('history', e.target.checked ? '1' : '')} />
              Include discontinued brands
            </label>
          )}
          {showMonths && (
            <div className="ml-auto flex gap-1.5 pb-1">
              {[3, 6, 12].map((k) => (
                <button key={k} type="button" className="rounded-full border border-outline-variant px-2.5 py-1 text-[11px] hover:bg-surface-container-low"
                        onClick={() => setParam('months', lastMonths(k).join(','))}>Last {k} months</button>
              ))}
            </div>
          )}
        </div>
        {showMonths && (
          <div>
            <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">Months to compare ({months.length} selected)</div>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Months to compare">
              {pickable.map((m) => {
                const on = months.includes(m);
                return (
                  <button key={m} type="button" aria-pressed={on} onClick={() => toggleMonth(m)}
                          className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${on ? 'border-primary bg-primary text-on-primary' : 'border-outline-variant text-on-surface-variant hover:bg-surface-container-low'}`}>
                    {monthLabel(m)}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {!data && !error && <p className="text-sm text-on-surface-variant">Loading…</p>}

      {/* ---------------------------------------------------------------- OVERVIEW */}
      {data && last && tab === 'overview' && (
        <div className="space-y-4" data-testid="tab-overview">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="analytics-kpis">
            <Kpi testId="kpi-sales" label={`Sales · ${monthLabel(last.month)}`} value={short(n(last.sales))}
                 change={prev ? pctChange(n(last.sales), n(prev.sales)) : undefined} spark={monthly.map((m) => n(m.sales))} />
            <Kpi testId="kpi-collection" label={`Collected · ${monthLabel(last.month)}`} value={short(n(last.collection))} color={COLL}
                 change={prev ? pctChange(n(last.collection), n(prev.collection)) : undefined} spark={monthly.map((m) => n(m.collection))} />
            <Kpi testId="kpi-rate" label="Collection rate" value={last.collection_rate == null ? '—' : `${last.collection_rate}%`} unit=" pts"
                 change={prev && prev.collection_rate != null && last.collection_rate != null ? last.collection_rate - prev.collection_rate : undefined}
                 spark={monthly.map((m) => m.collection_rate || 0)} color={COLL} />
            <Kpi testId="kpi-outlets" label="Outlets that bought" value={String(last.active_outlets)}
                 change={prev ? pctChange(last.active_outlets, prev.active_outlets) : undefined} spark={monthly.map((m) => m.active_outlets)} />
            <Kpi testId="kpi-avg" label="Average sale per outlet" value={short(n(last.avg_sale_per_outlet))}
                 change={prev ? pctChange(n(last.avg_sale_per_outlet), n(prev.avg_sale_per_outlet)) : undefined} spark={monthly.map((m) => n(m.avg_sale_per_outlet))} />
          </div>
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-5">
            <Panel className="xl:col-span-3" testId="chart-daily" title={`${monthLong(latest)} vs ${prevName}, day by day`}
              insight={sameDayText(daily, overviewMetric)}
              actions={<Toggle label="Measure" value={overviewMetric} onChange={(v) => setOverviewMetric(v as Metric)} options={[['sales', 'Sales'], ['collection', 'Collected']]} />}
              legend={<Legend items={[{ label: `${monthLong(latest)} (running total)`, color: overviewMetric === 'sales' ? SALES : COLL }, { label: prevName, color: '#8a8984', dashed: true }]} />}
              chart={<LineCompare testId="line-daily" x={dayPoints.map((p) => p.day)} xTitle={(d) => `Day ${d}`}
                color={overviewMetric === 'sales' ? SALES : COLL} currentLabel={monthLabel(latest)} previousLabel={daily ? monthLabel(daily.previous_month) : 'Last month'}
                current={dayPoints.map((p) => pick(p, overviewMetric, 'current'))} previous={dayPoints.map((p) => pick(p, overviewMetric, 'previous'))} />}
              table={<DataTable head={['Day', 'This month', 'Last month']} rows={dayPoints.map((p) => [p.day,
                pick(p, overviewMetric, 'current') == null ? '—' : formatMoney(pick(p, overviewMetric, 'current')),
                pick(p, overviewMetric, 'previous') == null ? '—' : formatMoney(pick(p, overviewMetric, 'previous'))])} />} />
            <Panel className="xl:col-span-2" testId="chart-trend" title="Sales vs money collected, by month" insight={trendInsight}
              legend={<Legend items={[{ label: 'Sales', color: SALES }, { label: 'Collected', color: COLL }]} />}
              chart={<GroupedBars testId="bars-trend" categories={labels} series={[
                { name: 'Sales', color: SALES, values: monthly.map((m) => n(m.sales)) },
                { name: 'Collected', color: COLL, values: monthly.map((m) => n(m.collection)) }]} />}
              table={<DataTable testId="table-trend" head={['Month', 'Sales', 'Collected', 'Collection rate', 'Invoices']}
                rows={monthly.map((m) => [monthLabel(m.month), formatMoney(m.sales), formatMoney(m.collection), m.collection_rate == null ? '—' : `${m.collection_rate}%`, m.invoices])} />} />
          </div>
        </div>
      )}

      {/* ---------------------------------------------------------------- BRANDS */}
      {data && tab === 'brands' && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-5" data-testid="tab-brands">
          <Panel className="xl:col-span-2" testId="chart-brand-mix" title="Brand mix - share of sales" insight={brandInsight}
            chart={<Donut testId="donut-brands" slices={brandSlices} center={short(n(data.totals.sales))} centerSub="Total sales" />}
            table={<DataTable head={['Brand', 'Sales', 'Share']} rows={(data.brands || []).map((b) => [b.brand, formatMoney(b.total), `${b.share ?? 0}%`])} />} />
          <Panel className="xl:col-span-3" testId="chart-brand-compare" title="Each brand, month by month" insight={brandMoveInsight}
            legend={<Legend items={months.map((m, i) => ({ label: monthLabel(m), color: monthColors[i] }))} />}
            chart={<GroupedBars testId="bars-brands" categories={compareBrands.map((b) => b.brand)}
              series={months.map((m, i) => ({ name: monthLabel(m), color: monthColors[i], values: compareBrands.map((b) => n(b.by_month[m])) }))} />}
            table={<DataTable head={['Brand', ...months.map(monthLabel)]} rows={compareBrands.map((b) => [b.brand, ...months.map((m) => formatMoney(b.by_month[m]))])} />} />
        </div>
      )}

      {/* ---------------------------------------------------------------- MONEY */}
      {data && tab === 'money' && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-5" data-testid="tab-money">
          <Panel className="xl:col-span-2" testId="chart-ageing" title="Money owed to us, by how old it is"
            insight={ageTotal ? `${short(ageTotal)} is owed today; ${short(over90)} (${Math.round((over90 / ageTotal) * 100)}%) is more than 90 days old - the hardest to recover.` : 'Nothing is owed.'}
            chart={<Donut testId="donut-ageing" slices={ageSlices} center={short(ageTotal)} centerSub="Owed today" />}
            table={<DataTable head={['Age', 'Amount']} rows={ageSlices.map((s) => [s.label, formatMoney(s.value)])} />} />
          <Panel className="xl:col-span-3" testId="chart-rate" title="Collection rate by month (collected ÷ sales)" insight={rateInsight}
            chart={<LineChart testId="line-rate" categories={labels} values={monthly.map((m) => m.collection_rate)} label="Collection rate" color={COLL}
              format={(v) => `${v}%`} target={{ value: 100, label: 'All of the month’s sales collected' }} />}
            table={<DataTable head={['Month', 'Sales', 'Collected', 'Rate']} rows={monthly.map((m) => [monthLabel(m.month), formatMoney(m.sales), formatMoney(m.collection), m.collection_rate == null ? '—' : `${m.collection_rate}%`])} />} />
        </div>
      )}

      {/* ---------------------------------------------------------------- OUTLETS & ZONES */}
      {data && tab === 'outlets' && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2" data-testid="tab-outlets">
          <Panel testId="chart-outlets" title="Outlets that bought each month" insight={outletsInsight}
            chart={<GroupedBars testId="bars-outlets" categories={labels} format={(v) => `${v} outlets`} axis={(v) => String(Math.round(v))}
              series={[{ name: 'Outlets that bought', color: SALES, values: monthly.map((m) => m.active_outlets) }]} />}
            table={<DataTable head={['Month', 'Outlets', 'Average sale per outlet']} rows={monthly.map((m) => [monthLabel(m.month), m.active_outlets, formatMoney(m.avg_sale_per_outlet)])} />} />
          <Panel testId="chart-top-outlets" title="Top 10 outlets by sales"
            insight={data.top10_share != null ? `The top 10 of ${data.totals.outlets_with_sales} buying outlets bring ${data.top10_share}% of sales${data.top10_share >= 60 ? ' - losing one of them would hurt' : ''}.` : null}
            chart={<HBars testId="hbars-outlets" series={[{ name: 'Sales', color: SALES }]}
              rows={data.top_outlets.map((o) => ({ label: o.name, values: [n(o.sales)], note: `${o.share ?? 0}% of sales` }))} />}
            table={<DataTable head={['Outlet', 'Sales', 'Share', 'Running share']}
              rows={data.top_outlets.map((o) => [o.name, formatMoney(o.sales), `${o.share ?? 0}%`, `${o.cumulative_share ?? 0}%`])} />} />
          <Panel className="xl:col-span-2" testId="chart-zones" title="Sales and money collected by zone" insight={zoneInsight}
            legend={<Legend items={[{ label: 'Sales', color: SALES }, { label: 'Collected', color: COLL }]} />}
            chart={<HBars testId="hbars-zones" series={[{ name: 'Sales', color: SALES }, { name: 'Collected', color: COLL }]}
              rows={zoneRows.map((z) => ({ label: z.zone, values: [n(z.sales), n(z.collection)], note: z.collection_rate == null ? undefined : `${z.collection_rate}% collected` }))} />}
            table={<DataTable head={['Zone', 'Sales', 'Collected', 'Collection rate', 'Outlets']}
              rows={(data.zones || []).map((z) => [z.zone, formatMoney(z.sales), formatMoney(z.collection), z.collection_rate == null ? '—' : `${z.collection_rate}%`, z.outlets])} />} />
        </div>
      )}

      {/* ---------------------------------------------------------------- FIELD TEAM */}
      {tab === 'team' && team && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-5" data-testid="tab-team">
          <Panel className="xl:col-span-2" testId="chart-fos" title={`Each field officer: ${monthLabel(team.month)} vs ${monthLabel(team.previous_month)}`}
            insight={team.fos.length
              ? `Click an officer to see his month day by day.${n(team.sales_not_credited_to_fos) > 0 ? ` ${short(n(team.sales_not_credited_to_fos))} of ${monthLabel(team.month)} sales came from outlets not credited to any officer.` : ''}`
              : 'No field officer has outlets yet.'}
            actions={<Toggle label="Measure" value={teamMetric} onChange={(v) => setTeamMetric(v as Metric)} options={[['sales', 'Sales'], ['collection', 'Collected']]} />}
            legend={<Legend items={[{ label: monthLabel(team.month), color: teamMetric === 'sales' ? SALES : COLL }, { label: monthLabel(team.previous_month), color: PREV }]} />}
            chart={<HBars testId="hbars-fos" selected={fosId || null} onSelect={(id) => setParam('fos', id === fosId ? '' : id)}
              series={[{ name: monthLabel(team.month), color: teamMetric === 'sales' ? SALES : COLL }, { name: monthLabel(team.previous_month), color: PREV }]}
              rows={team.fos.map((f) => ({ id: f.employee_id, label: f.name || '—',
                values: [n(teamMetric === 'sales' ? f.sales_current : f.collection_current), n(teamMetric === 'sales' ? f.sales_previous : f.collection_previous)] }))}
              chips={team.fos.map((f) => <Chip key={f.employee_id} small change={teamMetric === 'sales' ? f.sales_change_pct : f.collection_change_pct} />)} />}
            table={<DataTable testId="table-fos" head={['Officer', 'Team Leader', 'Outlets', monthLabel(team.month), monthLabel(team.previous_month), 'Change']}
              rows={team.fos.map((f) => {
                const c = teamMetric === 'sales' ? f.sales_current : f.collection_current;
                const p = teamMetric === 'sales' ? f.sales_previous : f.collection_previous;
                const ch = teamMetric === 'sales' ? f.sales_change_pct : f.collection_change_pct;
                return [f.name || '—', f.team_leader || '—', f.outlets, formatMoney(c), formatMoney(p), ch == null ? '—' : `${ch}%`];
              })} />} />
          <Panel className="xl:col-span-3" testId="chart-fos-daily" title={`${team.daily.label}: ${monthLong(team.month)} vs ${monthLong(team.previous_month)}, day by day`}
            insight={`${sameDayText(team, teamMetric)}${fosId ? '' : ' Click an officer on the left to see only his outlets.'}`}
            actions={fosId ? <button type="button" className="rounded-lg border border-outline-variant px-2 py-1 text-[11px]" onClick={() => setParam('fos', '')}>Whole company</button> : undefined}
            legend={<Legend items={[{ label: monthLong(team.month), color: teamMetric === 'sales' ? SALES : COLL }, { label: monthLong(team.previous_month), color: '#8a8984', dashed: true }]} />}
            chart={<LineCompare testId="line-fos" x={team.daily.points.map((p) => p.day)} xTitle={(d) => `Day ${d}`} color={teamMetric === 'sales' ? SALES : COLL}
              currentLabel={monthLabel(team.month)} previousLabel={monthLabel(team.previous_month)}
              current={team.daily.points.map((p) => pick(p, teamMetric, 'current'))} previous={team.daily.points.map((p) => pick(p, teamMetric, 'previous'))} />}
            table={<DataTable head={['Day', monthLabel(team.month), monthLabel(team.previous_month)]} rows={team.daily.points.map((p) => [p.day,
              pick(p, teamMetric, 'current') == null ? '—' : formatMoney(pick(p, teamMetric, 'current')),
              pick(p, teamMetric, 'previous') == null ? '—' : formatMoney(pick(p, teamMetric, 'previous'))])} />} />
          <p className="text-[11px] text-on-surface-variant xl:col-span-5">{team.rules}</p>
        </div>
      )}

      {data && <p className="text-[11px] text-on-surface-variant">{data.brand_scope}. {data.rules}</p>}
    </div>
  );
};

export default AnalyticsPage;
