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

describe('AnalyticsPage (3.5)', () => {
  beforeEach(() => localStorage.clear());

  it('shows the business charts with plain takeaways, and month chips drive the comparison', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/reports/analytics': DATA,
      '/api/v1/territories': [{ id: 'z1', name: 'Kanpur' }],
      '/api/v1/brands/filter-options': [{ name: 'USHA', records: 5, unattributed: false, active: true }],
    });
    renderWithProviders(<AnalyticsPage />, { route: '/analytics?months=2025-09,2025-10' });
    const kpis = await screen.findByTestId('analytics-kpis');
    expect(within(kpis).getByTestId('kpi-sales').textContent).toMatch(/53,00,000/);
    expect(within(kpis).getByTestId('kpi-sales').textContent).toMatch(/112\.0% vs previous month/);       // 25 L -> 53 L
    expect(within(kpis).getByTestId('kpi-rate').textContent).toMatch(/62\.3%/);
    expect(screen.getByTestId('chart-trend-insight').textContent).toMatch(/Best sales month: Oct 25/);
    expect(screen.getByTestId('chart-brand-mix-insight').textContent).toMatch(/VU is the biggest named brand.*76\.9% of sales have no brand/);
    expect(screen.getByTestId('chart-ageing-insight').textContent).toMatch(/₹7\.0 L \(28%\) is more than 90 days old/);
    expect(screen.getByTestId('chart-brand-compare-insight').textContent).toMatch(/VU grew the most/);
    expect(screen.getByTestId('chart-outlets-insight').textContent).toMatch(/135 outlets bought in Oct 25, 55 more than in Sep 25/);
    expect(screen.getByTestId('chart-top-outlets-insight').textContent).toMatch(/top 10 of 120 buying outlets bring 72% of sales - losing one/);
    expect(screen.getByTestId('chart-zones-insight').textContent).toMatch(/Weakest collection: Unnao \(44\.4%\)/);
    // every chart has a table view
    fireEvent.click(within(screen.getByTestId('chart-trend')).getByRole('button', { name: /table/i }));
    expect(screen.getByTestId('table-trend').textContent).toMatch(/Oct 25.*53,00,000/);
    // picking another month asks for that set of months
    fireEvent.click(within(screen.getByRole('group', { name: 'Months to compare' })).getByRole('button', { name: 'Aug 25' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('/reports/analytics') &&
      decodeURIComponent(String(u)).includes('months=2025-08,2025-09,2025-10'))).toBe(true));
    // brand filter
    fireEvent.change(screen.getByLabelText('Brand'), { target: { value: 'USHA' } });
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('brand=USHA'))).toBe(true));
  });
});
