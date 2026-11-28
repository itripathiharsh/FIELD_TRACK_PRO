import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowDownRight, ArrowUpRight, Table2, BarChart3 } from 'lucide-react';
import { apiClient } from '../api/client';
import type { AnalyticsData, Territory } from '../types';
import type { BrandFilterOption } from '../utils/biFilters';
import { PageHeader } from '../components/ui/PageHeader';
import { Card } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { DataTable, Donut, GroupedBars, HBars, Legend } from '../components/analytics/Charts';
import { OTHER, SERIES, ordinal, short } from '../components/analytics/chartUtils';
import { formatMoney } from '../utils/money';
import { istToday } from '../utils/ist';

const CONTROL =
  'h-9 rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary-container';
const SALES = SERIES[0];
const COLL = SERIES[1];
const n = (v: string | number | null | undefined) => Number(v || 0);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const monthLabel = (m: string) => {
  const [y, mm] = m.split('-').map(Number);
  return `${MONTHS[mm - 1]} ${String(y).slice(2)}`;
};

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

/** A chart card: title, a one-line plain-language takeaway, the chart or its table, and a toggle between them. */
const ChartCard: React.FC<{
  title: string; insight?: string | null; legend?: React.ReactNode; chart: React.ReactNode; table: React.ReactNode; testId: string; wide?: boolean;
}> = ({ title, insight, legend, chart, table, testId, wide }) => {
  const [asTable, setAsTable] = useState(false);
  return (
    <Card className={`space-y-2 ${wide ? 'lg:col-span-2' : ''}`} data-testid={testId}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="font-headline-sm text-sm font-bold text-primary">{title}</h3>
          {insight && <p className="text-xs text-on-surface-variant" data-testid={`${testId}-insight`}>{insight}</p>}
        </div>
        <button type="button" className="flex shrink-0 items-center gap-1 rounded border border-outline-variant px-2 py-1 text-[11px] text-on-surface-variant hover:bg-surface-container-low"
                onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? <><BarChart3 className="h-3.5 w-3.5" /> Chart</> : <><Table2 className="h-3.5 w-3.5" /> Table</>}
        </button>
      </div>
      {!asTable && legend}
      {asTable ? table : chart}
    </Card>
  );
};

const Kpi: React.FC<{ label: string; value: string; prev?: number | null; cur?: number | null; suffix?: string; testId: string; good?: 'up' | 'down' }> =
  ({ label, value, prev, cur, suffix, testId, good = 'up' }) => {
    const change = prev != null && cur != null && prev !== 0 ? ((cur - prev) / Math.abs(prev)) * 100 : null;
    const up = (change ?? 0) >= 0;
    const positive = good === 'up' ? up : !up;
    return (
      <div className="rounded-lg border border-outline-variant bg-surface p-3" data-testid={testId}>
        <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">{label}</div>
        <div className="mt-1 text-lg font-bold text-on-surface">{value}</div>
        {change != null && Number.isFinite(change) && (
          <div className={`mt-0.5 flex items-center gap-0.5 text-[11px] font-semibold ${positive ? 'text-emerald-700' : 'text-rose-700'}`}>
            {up ? <ArrowUpRight className="h-3.5 w-3.5" /> : <ArrowDownRight className="h-3.5 w-3.5" />}
            {Math.abs(change).toFixed(1)}{suffix || '%'} vs previous month
          </div>
        )}
      </div>
    );
  };

/**
 * Release 3.5: Statistics & Analytics - charts that answer business questions, for the months the user picks:
 * is money coming in as fast as goods go out, which brands carry the business and how they move month to month,
 * is the customer base growing, how old is the money owed, how dependent are we on a few outlets, which zones are
 * strong. Same figures and brand rules as the dashboard and Financial & BI.
 */
export const AnalyticsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const months = useMemo(() => (params.get('months') || lastMonths(6).join(',')).split(',').filter(Boolean).sort(), [params]);
  const brand = params.get('brand') || '';
  const zone = params.get('zone') || '';
  const history = params.get('history') === '1';
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [zones, setZones] = useState<Territory[]>([]);
  const [brandOptions, setBrandOptions] = useState<BrandFilterOption[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const setParam = (k: string, v: string) =>
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      if (v) p.set(k, v);
      else p.delete(k);
      return p;
    }, { replace: true });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiClient.getAnalytics({ months, brand: brand || undefined, zoneId: zone || undefined, includeInactiveBrands: history }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the analytics');
    } finally {
      setLoading(false);
    }
  }, [months, brand, zone, history]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    apiClient.getTerritories().then(setZones).catch(() => setZones([]));
  }, []);
  useEffect(() => {
    apiClient.getBrandFilterOptions(history).then(setBrandOptions).catch(() => setBrandOptions([]));
  }, [history]);

  const pickable = useMemo(() => {
    const set = new Set([...(data?.available_months || []).slice(0, 18), ...lastMonths(12), ...months]);
    return [...set].sort().reverse().slice(0, 24);
  }, [data, months]);
  const toggleMonth = (m: string) => {
    const next = months.includes(m) ? months.filter((x) => x !== m) : [...months, m];
    if (next.length) setParam('months', next.sort().join(','));
  };

  // ---- derived figures and plain-language takeaways ----
  const monthly = useMemo(() => data?.monthly || [], [data]);
  const last = monthly[monthly.length - 1];
  const prev = monthly.length > 1 ? monthly[monthly.length - 2] : null;
  const labels = monthly.map((m) => monthLabel(m.month));

  const trendInsight = useMemo(() => {
    if (monthly.length < 1) return null;
    const best = [...monthly].sort((a, b) => n(b.sales) - n(a.sales))[0];
    const rated = monthly.filter((m) => m.collection_rate != null);
    const low = rated.length ? [...rated].sort((a, b) => (a.collection_rate ?? 0) - (b.collection_rate ?? 0))[0] : null;
    return `Best sales month: ${monthLabel(best.month)} (${short(n(best.sales))}).` +
      (low ? ` Lowest collection rate: ${monthLabel(low.month)} - ${low.collection_rate}% of that month's sales came back as payments.` : '');
  }, [monthly]);

  const brandSlices = useMemo(() => {
    const rows = data?.brands || [];
    const top = rows.slice(0, 7).map((b, i) => ({ label: b.brand, value: n(b.total), color: SERIES[i] }));
    const rest = rows.slice(7).reduce((s, b) => s + n(b.total), 0);
    return rest > 0 ? [...top, { label: 'Other brands', value: rest, color: OTHER }] : top;
  }, [data]);
  const brandInsight = useMemo(() => {
    const rows = data?.brands || [];
    if (!rows.length) return null;
    const un = rows.find((b) => b.brand === 'Unattributed');
    const lead = rows.find((b) => b.brand !== 'Unattributed');
    return [lead ? `${lead.brand} is the biggest named brand (${lead.share ?? 0}% of sales).` : null,
      un && (un.share ?? 0) >= 20 ? `${un.share}% of sales have no brand in Tally yet, so brand figures are incomplete.` : null]
      .filter(Boolean).join(' ');
  }, [data]);

  const compareBrands = useMemo(() => (data?.brands || []).slice(0, 6), [data]);
  const monthColors = ordinal(months.length);
  const brandMoveInsight = useMemo(() => {
    if (months.length < 2 || !compareBrands.length) return 'Pick two or more months to compare brands.';
    const [a, b] = [months[0], months[months.length - 1]];
    const moves = compareBrands.filter((x) => x.brand !== 'Unattributed').map((x) => ({ brand: x.brand, d: n(x.by_month[b]) - n(x.by_month[a]) }));
    if (!moves.length) return null;
    const up = [...moves].sort((p, q) => q.d - p.d)[0];
    const down = [...moves].sort((p, q) => p.d - q.d)[0];
    return `From ${monthLabel(a)} to ${monthLabel(b)}: ${up.brand} ${up.d >= 0 ? 'grew' : 'fell'} the most (${up.d >= 0 ? '+' : ''}${short(up.d)})` +
      (down.brand !== up.brand && down.d < 0 ? `; ${down.brand} fell the most (${short(down.d)}).` : '.');
  }, [months, compareBrands]);

  const ageing = data?.ageing;
  const ageSlices = useMemo(() => {
    const cols = ordinal(5);
    return (ageing?.buckets || []).map((b, i) => ({ label: b.label, value: n(b.amount), color: cols[i] }));
  }, [ageing]);
  const over90 = ageSlices.find((s) => s.label === 'Over 90 days')?.value || 0;
  const ageTotal = n(ageing?.total);

  const outletsInsight = useMemo(() => {
    if (monthly.length < 2) return null;
    const a = monthly[0], b = monthly[monthly.length - 1];
    const d = b.active_outlets - a.active_outlets;
    return `${b.active_outlets} outlets bought in ${monthLabel(b.month)}, ${d === 0 ? 'the same as' : `${Math.abs(d)} ${d > 0 ? 'more' : 'fewer'} than`} in ${monthLabel(a.month)}.`;
  }, [monthly]);

  const zoneRows = useMemo(() => (data?.zones || []).slice(0, 10), [data]);
  const zoneInsight = useMemo(() => {
    if (!zoneRows.length) return null;
    const all = n(data?.totals.sales);
    // only zones that matter (>= 5% of sales), so a tiny zone does not decide the "weakest"
    const rated = zoneRows.filter((z) => z.collection_rate != null && all > 0 && n(z.sales) / all >= 0.05);
    const low = rated.length ? [...rated].sort((a, b) => (a.collection_rate ?? 0) - (b.collection_rate ?? 0))[0] : null;
    const total = zoneRows.reduce((s, z) => s + n(z.sales), 0);
    return `${zoneRows[0].zone} brings ${total ? Math.round((n(zoneRows[0].sales) / n(data?.totals.sales || total)) * 100) : 0}% of sales.` +
      (low && rated.length > 1 ? ` Weakest collection: ${low.zone} (${low.collection_rate}%).` : '');
  }, [zoneRows, data]);

  return (
    <div className="space-y-5">
      <PageHeader title="Statistics & Analytics" subtitle="How the business is moving: sales, money coming in, brands, outlets and zones - for the months you pick" />

      <Card variant="flat" className="space-y-3" data-testid="analytics-filters">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="an-brand" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-on-surface">Brand</label>
            <select id="an-brand" className={CONTROL} value={brand} onChange={(e) => setParam('brand', e.target.value)}>
              <option value="">All brands</option>
              {brandOptions.map((b) => <option key={b.name} value={b.name}>{b.name}{b.active === false ? ' (discontinued)' : ''}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="an-zone" className="mb-1 block text-xs font-semibold uppercase tracking-wider text-on-surface">Zone</label>
            <select id="an-zone" className={CONTROL} value={zone} onChange={(e) => setParam('zone', e.target.value)}>
              <option value="">All zones</option>
              {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
            </select>
          </div>
          <label className="flex items-center gap-2 pb-2 text-xs text-on-surface-variant">
            <input type="checkbox" checked={history} onChange={(e) => setParam('history', e.target.checked ? '1' : '')} />
            Include discontinued brands
          </label>
          <div className="ml-auto flex gap-1.5 pb-0.5">
            {[3, 6, 12].map((k) => (
              <button key={k} type="button" className="rounded-full border border-outline-variant px-2.5 py-1 text-[11px] hover:bg-surface-container-low"
                      onClick={() => setParam('months', lastMonths(k).join(','))}>Last {k} months</button>
            ))}
          </div>
        </div>
        <div>
          <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-on-surface">Months to compare ({months.length} selected)</div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Months to compare">
            {pickable.slice().reverse().map((m) => {
              const on = months.includes(m);
              return (
                <button key={m} type="button" aria-pressed={on} onClick={() => toggleMonth(m)}
                        className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${on ? 'border-primary bg-primary text-on-primary' : 'border-outline-variant text-on-surface-variant hover:bg-surface-container-low'}`}>
                  {monthLabel(m)}
                </button>
              );
            })}
          </div>
        </div>
        {data && <p className="text-[11px] text-on-surface-variant">{data.brand_scope}. {data.rules}</p>}
      </Card>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {loading && !data && <p className="text-sm text-on-surface-variant">Loading…</p>}

      {data && last && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="analytics-kpis">
            <Kpi testId="kpi-sales" label={`Sales · ${monthLabel(last.month)}`} value={formatMoney(last.sales)} cur={n(last.sales)} prev={prev ? n(prev.sales) : null} />
            <Kpi testId="kpi-collection" label={`Collected · ${monthLabel(last.month)}`} value={formatMoney(last.collection)} cur={n(last.collection)} prev={prev ? n(prev.collection) : null} />
            <Kpi testId="kpi-rate" label="Collection rate" value={last.collection_rate == null ? '—' : `${last.collection_rate}%`}
                 cur={last.collection_rate} prev={prev?.collection_rate ?? null} />
            <Kpi testId="kpi-outlets" label="Outlets that bought" value={String(last.active_outlets)} cur={last.active_outlets} prev={prev ? prev.active_outlets : null} />
            <Kpi testId="kpi-avg" label="Average sale per outlet" value={formatMoney(last.avg_sale_per_outlet)} cur={n(last.avg_sale_per_outlet)} prev={prev ? n(prev.avg_sale_per_outlet) : null} />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <ChartCard wide testId="chart-trend" title="Sales vs money collected, by month" insight={trendInsight}
              legend={<Legend items={[{ label: 'Sales', color: SALES }, { label: 'Collected', color: COLL }]} />}
              chart={<GroupedBars categories={labels} series={[
                { name: 'Sales', color: SALES, values: monthly.map((m) => n(m.sales)) },
                { name: 'Collected', color: COLL, values: monthly.map((m) => n(m.collection)) }]} />}
              table={<DataTable testId="table-trend" head={['Month', 'Sales', 'Collected', 'Collection rate', 'Invoices']}
                rows={monthly.map((m) => [monthLabel(m.month), formatMoney(m.sales), formatMoney(m.collection),
                  m.collection_rate == null ? '—' : `${m.collection_rate}%`, m.invoices])} />} />

            <ChartCard testId="chart-brand-mix" title="Brand mix (share of sales)" insight={brandInsight}
              chart={<Donut slices={brandSlices} center={short(n(data.totals.sales))} centerSub="total sales" />}
              table={<DataTable head={['Brand', 'Sales', 'Share']} rows={(data.brands || []).map((b) => [b.brand, formatMoney(b.total), `${b.share ?? 0}%`])} />} />

            <ChartCard testId="chart-ageing" title="Money owed to us, by how old it is"
              insight={ageTotal ? `${short(ageTotal)} is owed today; ${short(over90)} (${Math.round((over90 / ageTotal) * 100)}%) is more than 90 days old - the hardest to recover.` : 'Nothing is owed.'}
              chart={<Donut slices={ageSlices} center={short(ageTotal)} centerSub={ageing?.as_of ? `owed on ${ageing.as_of}` : 'owed today'} />}
              table={<DataTable head={['Age', 'Amount']} rows={ageSlices.map((s) => [s.label, formatMoney(s.value)])} />} />

            <ChartCard wide testId="chart-brand-compare" title="Brands compared across the selected months" insight={brandMoveInsight}
              legend={<Legend items={months.map((m, i) => ({ label: monthLabel(m), color: monthColors[i] }))} />}
              chart={<GroupedBars categories={compareBrands.map((b) => b.brand)}
                series={months.map((m, i) => ({ name: monthLabel(m), color: monthColors[i], values: compareBrands.map((b) => n(b.by_month[m])) }))} />}
              table={<DataTable head={['Brand', ...months.map(monthLabel)]} rows={compareBrands.map((b) => [b.brand, ...months.map((m) => formatMoney(b.by_month[m]))])} />} />

            <ChartCard testId="chart-outlets" title="Outlets that bought each month" insight={outletsInsight}
              chart={<GroupedBars categories={labels} format={(v) => `${v} outlets`}
                series={[{ name: 'Outlets that bought', color: SALES, values: monthly.map((m) => m.active_outlets) }]} />}
              table={<DataTable head={['Month', 'Outlets', 'Average sale per outlet']} rows={monthly.map((m) => [monthLabel(m.month), m.active_outlets, formatMoney(m.avg_sale_per_outlet)])} />} />

            <ChartCard testId="chart-top-outlets" title="Top 10 outlets by sales"
              insight={data.top10_share != null ? `The top 10 of ${data.totals.outlets_with_sales} buying outlets bring ${data.top10_share}% of sales${data.top10_share >= 60 ? ' - losing one of them would hurt' : ''}.` : null}
              chart={<HBars series={[{ name: 'Sales', color: SALES }]}
                rows={data.top_outlets.map((o) => ({ label: o.name, values: [n(o.sales)], note: `${o.share ?? 0}%` }))} />}
              table={<DataTable head={['Outlet', 'Sales', 'Share', 'Running share']}
                rows={data.top_outlets.map((o) => [o.name, formatMoney(o.sales), `${o.share ?? 0}%`, `${o.cumulative_share ?? 0}%`])} />} />

            <ChartCard wide testId="chart-zones" title="Sales and money collected by zone" insight={zoneInsight}
              legend={<Legend items={[{ label: 'Sales', color: SALES }, { label: 'Collected', color: COLL }]} />}
              chart={<HBars series={[{ name: 'Sales', color: SALES }, { name: 'Collected', color: COLL }]}
                rows={zoneRows.map((z) => ({ label: z.zone, values: [n(z.sales), n(z.collection)], note: z.collection_rate == null ? undefined : `${z.collection_rate}% collected` }))} />}
              table={<DataTable head={['Zone', 'Sales', 'Collected', 'Collection rate', 'Outlets']}
                rows={(data.zones || []).map((z) => [z.zone, formatMoney(z.sales), formatMoney(z.collection), z.collection_rate == null ? '—' : `${z.collection_rate}%`, z.outlets])} />} />
          </div>
        </>
      )}
    </div>
  );
};

export default AnalyticsPage;
