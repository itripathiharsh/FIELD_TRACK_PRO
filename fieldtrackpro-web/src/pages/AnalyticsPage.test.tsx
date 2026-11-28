import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import { AnalyticsPage } from './AnalyticsPage';
import { ADMIN_USER, baseRoutes, mockApi, renderWithProviders, signIn } from '../test/utils';

const M = (month: string, sales: string, coll: string, rate: number | null, outlets: number) => ({
  month, sales, collection: coll, collection_rate: rate, active_outlets: outlets, invoices: 10,
  avg_sale_per_outlet: String(Number(sales) / Math.max(outlets, 1)),
});
const DATA = {
  months: ['2025-09', '2025-10'], available_months: ['2025-10', '2025-09', '2025-08'],
  brand_scope: 'Active brands only (discontinued hidden: Oppo)',
  totals: { sales: '7800000', collection: '5000000', collection_rate: 64.1, outlets_with_sales: 120 },
  monthly: [M('2025-09', '2500000', '1700000', 68, 80), M('2025-10', '5300000', '3300000', 62.3, 135)],
  brands: [
    { brand: 'Unattributed', total: '6000000', share: 76.9, by_month: { '2025-09': '2000000', '2025-10': '4000000' } },
    { brand: 'VU', total: '1200000', share: 15.4, by_month: { '2025-09': '300000', '2025-10': '900000' } },
    { brand: 'USHA', total: '600000', share: 7.7, by_month: { '2025-09': '200000', '2025-10': '400000' } },
  ],
  zones: [
    { zone_id: 'z1', zone: 'Kanpur', sales: '6000000', collection: '4200000', collection_rate: 70, outlets: 90 },
    { zone_id: 'z2', zone: 'Unnao', sales: '1800000', collection: '800000', collection_rate: 44.4, outlets: 30 },
  ],
  top_outlets: [{ customer_id: 'c1', name: 'Gupta Electronics', sales: '2000000', share: 25.6, cumulative_share: 25.6 }],
  top10_share: 72,
  ageing: { as_of: '2026-11-29', total: '2500000', buckets: [
    { label: 'Under 15 days', amount: '100000' }, { label: '15-30 days', amount: '600000' },
    { label: '30-60 days', amount: '800000' }, { label: '60-90 days', amount: '300000' }, { label: 'Over 90 days', amount: '700000' }] },
  rules: 'Same rules as the dashboard.',
};
const day = (d: number, c: number | null, p: number | null) => ({
  day: d, sales_current: c == null ? null : String(c), sales_previous: p == null ? null : String(p),
  collection_current: c == null ? null : String(c / 2), collection_previous: p == null ? null : String(p / 2),
});
const FOS = (who: string | null) => ({
  month: '2025-10', previous_month: '2025-09', days_in_month: 31, last_day_with_data: 3,
  fos: [
    { employee_id: 'e1', name: 'Yogesh', team_leader: 'Amit', is_team_leader: false, outlets: 170,
      sales_current: '4100000', sales_previous: '7000000', sales_change_pct: -41.4,
      collection_current: '2000000', collection_previous: '2500000', collection_change_pct: -20 },
    { employee_id: 'e2', name: 'Raunak', team_leader: 'Amit', is_team_leader: false, outlets: 97,
      sales_current: '1500000', sales_previous: '1000000', sales_change_pct: 50,
      collection_current: '900000', collection_previous: '600000', collection_change_pct: 50 },
  ],
  daily: { employee_id: who, label: who ? 'Yogesh' : 'Whole company', points: [day(1, 100000, 300000), day(2, 400000, 500000), day(3, 900000, 600000), day(4, null, 800000)] },
  same_day: { day: 3, sales_current: '900000', sales_previous: '600000', collection_current: '450000', collection_previous: '300000' },
  sales_not_credited_to_fos: '1200000', rules: 'Credited by outlet.',
});

function routes() {
  return {
    ...baseRoutes(ADMIN_USER),
    '/api/v1/reports/analytics/fos': (u: string) => new Response(JSON.stringify(FOS(u.includes('employee_id=e1') ? 'e1' : null)), {
      status: 200, headers: { 'Content-Type': 'application/json' } }),
    '/api/v1/reports/analytics': DATA,
    '/api/v1/territories': [{ id: 'z1', name: 'Kanpur' }],
    '/api/v1/brands/filter-options': [{ name: 'USHA', records: 5, unattributed: false, active: true }],
  };
}

describe('AnalyticsPage (3.5)', () => {
  beforeEach(() => localStorage.clear());

  it('overview: headline cards and this month vs last month day by day; month chips drive the request', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi(routes());
    renderWithProviders(<AnalyticsPage />, { route: '/analytics?months=2025-09,2025-10' });
    const kpis = await screen.findByTestId('analytics-kpis');
    expect(within(kpis).getByTestId('kpi-sales').textContent).toMatch(/₹53 L/);
    expect(within(kpis).getByTestId('kpi-sales').textContent).toMatch(/112\.0%/);              // 25 L -> 53 L
    expect(within(kpis).getByTestId('kpi-rate').textContent).toMatch(/62\.3%.*-5\.7 pts/);
    expect(await screen.findByTestId('chart-daily-insight')).toHaveTextContent(/By day 3: ₹9\.0 L this month vs ₹6\.0 L by the same day last month \(\+50\.0%\)/);
    expect(screen.getByTestId('chart-trend-insight')).toHaveTextContent(/Best sales month: Oct 25/);
    // other sections are not dumped on the overview
    expect(screen.queryByTestId('chart-brand-mix')).not.toBeInTheDocument();
    // a table view for every chart
    fireEvent.click(within(screen.getByTestId('chart-trend')).getByRole('button', { name: /table/i }));
    expect(screen.getByTestId('table-trend').textContent).toMatch(/Oct 25.*53,00,000/);
    fireEvent.click(within(screen.getByRole('group', { name: 'Months to compare' })).getByRole('button', { name: 'Aug 25' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('/reports/analytics?') &&
      decodeURIComponent(String(u)).includes('months=2025-08,2025-09,2025-10'))).toBe(true));
  });

  it('brands: hovering a slice puts THAT brand in the donut centre; hovering a bar shows only that bar', async () => {
    signIn(ADMIN_USER);
    mockApi(routes());
    renderWithProviders(<AnalyticsPage />, { route: '/analytics?months=2025-09,2025-10&tab=brands' });
    const label = await screen.findByTestId('donut-brands-center-label');
    expect(label).toHaveTextContent('Total sales');
    fireEvent.mouseEnter(screen.getByTestId('donut-brands-slice-1'));
    expect(label).toHaveTextContent('VU');
    expect(screen.getByTestId('donut-brands-center-value')).toHaveTextContent('₹12 L');
    fireEvent.mouseMove(screen.getByTestId('bars-brands-bar-2-0'));                       // USHA, Sep 25
    const tip = screen.getByRole('tooltip');
    expect(tip).toHaveTextContent(/Sep 25 · USHA/);
    expect(tip).toHaveTextContent('₹2,00,000');
    expect(tip).not.toHaveTextContent('₹4,00,000');                                       // not the whole group
    expect(screen.getByTestId('chart-brand-mix-insight')).toHaveTextContent(/VU is the biggest named brand.*76\.9% of sales have no brand/);
  });

  it('money and outlets tabs carry their own charts and takeaways', async () => {
    signIn(ADMIN_USER);
    mockApi(routes());
    renderWithProviders(<AnalyticsPage />, { route: '/analytics?months=2025-09,2025-10&tab=money' });
    expect(await screen.findByTestId('chart-ageing-insight')).toHaveTextContent(/₹7\.0 L \(28%\) is more than 90 days old/);
    fireEvent.mouseEnter(screen.getByTestId('donut-ageing-slice-4'));
    expect(screen.getByTestId('donut-ageing-center-label')).toHaveTextContent('Over 90 days');
    expect(screen.getByTestId('chart-rate-insight')).toHaveTextContent(/Lowest: Oct 25/);
    fireEvent.click(screen.getByRole('tab', { name: /Outlets & zones/ }));
    expect(await screen.findByTestId('chart-top-outlets-insight')).toHaveTextContent(/top 10 of 120 buying outlets bring 72% of sales - losing one/);
    expect(screen.getByTestId('chart-zones-insight')).toHaveTextContent(/Weakest collection: Unnao \(44\.4%\)/);
    expect(screen.getByTestId('chart-outlets-insight')).toHaveTextContent(/135 outlets bought in Oct 25, 55 more than in Sep 25/);
  });

  it('field team: each officer this month vs last month; clicking one shows his month day by day', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi(routes());
    renderWithProviders(<AnalyticsPage />, { route: '/analytics?months=2025-09,2025-10&tab=team' });
    const panel = await screen.findByTestId('chart-fos');
    fireEvent.click(within(panel).getByRole('button', { name: /table/i }));
    const table = within(panel).getByTestId('table-fos');
    expect(table.textContent).toMatch(/Yogesh.*Amit.*170.*41,00,000.*70,00,000.*-41\.4%/);
    fireEvent.click(within(panel).getByRole('button', { name: /chart/i }));
    fireEvent.mouseMove(screen.getByTestId('hbars-fos-bar-1-1'));                         // Raunak, last month
    expect(screen.getByRole('tooltip')).toHaveTextContent(/Raunak.*Sep 25.*₹10,00,000/);
    fireEvent.click(screen.getByTestId('hbars-fos-bar-0-0'));                             // pick Yogesh
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('/analytics/fos?') && String(u).includes('employee_id=e1'))).toBe(true));
    expect(await screen.findByText(/Yogesh: Oct 2025 vs Sep 2025, day by day/)).toBeInTheDocument();
  });
});
