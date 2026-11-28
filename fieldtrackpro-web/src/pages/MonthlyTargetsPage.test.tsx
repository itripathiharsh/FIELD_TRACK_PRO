import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import { MonthlyTargetsPage } from './MonthlyTargetsPage';
import { ADMIN_USER, EMPLOYEE_USER, baseRoutes, mockApi, renderWithProviders, signIn } from '../test/utils';

const FOS = '33333333-3333-3333-3333-333333333333';
const ROW = {
  id: 't1', period: '2026-11', locked: false, employee_id: FOS, employee_name: 'Rahul Sharma',
  customer_id: 'c1', outlet_name: 'Party A', outlet_code: 'SGRGUS1', brand: null,
  sales_target: '500000.00', sales_achieved: '400000.00', sales_remaining: '100000.00', sales_pct: 80,
  current_collection_target: '500000.00', old_outstanding_collection_target: '200000.00', total_collection_target: '700000.00',
  collection_achieved: '350000.00', current_collection_achieved: '100000.00', old_outstanding_collection_achieved: '200000.00',
  unallocated_collection: '50000.00', collection_remaining: '350000.00', collection_pct: 50,
  notes: null, flags: ['RECEIPTS_WITHOUT_BILL_REFERENCE'],
};
const TOTALS = {
  targets: 1, outlets: 1, fos: 1, sales_target: '500000.00', sales_achieved: '400000.00', sales_remaining: '100000.00',
  sales_pct: 80, current_collection_target: '500000.00', old_outstanding_collection_target: '200000.00',
  collection_target: '700000.00', collection_achieved: '350000.00', collection_remaining: '350000.00', collection_pct: 50,
  current_collection_achieved: '100000.00', old_outstanding_collection_achieved: '200000.00', unallocated_collection: '50000.00',
  flagged_rows: 1,
};
const SUMMARY = (scope: string) => ({
  period: '2026-11', locked: false, viewer: scope === 'FOS' ? 'FOS' : 'ADMIN', scope, totals: TOTALS,
  fos: [{ employee_id: FOS, employee_name: 'Rahul Sharma', ...TOTALS }],
  daily: [{ date: '2026-11-01', sales: '100000.00', collection: '50000.00' }, { date: '2026-11-02', sales: '400000.00', collection: '350000.00' }],
  rules: 'Each outlet counts once.',
});

describe('MonthlyTargetsPage (3.5)', () => {
  beforeEach(() => localStorage.clear());

  it('admin plans party-wise targets for a FOS and saves them in one request', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('FOS'),
      '/api/v1/targets/bulk': { saved: 1, ids: ['t1'] },
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [ROW], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: `/targets?month=2026-11&fos=${FOS}` });
    const grid = await screen.findByTestId('targets-grid');
    await waitFor(() => expect(within(grid).getByText('Party A')).toBeInTheDocument());
    expect(within(grid).getByText(/receipts without bill reference/i)).toBeInTheDocument();
    const sales = within(grid).getByLabelText('sales_target Party A') as HTMLInputElement;
    expect(sales.value).toBe('500000');
    fireEvent.change(sales, { target: { value: '550000' } });
    fireEvent.click(screen.getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).includes('/targets/bulk') &&
      String((init as RequestInit)?.body).includes('"sales_target":"550000"'))).toBe(true));
    // overview: 7,00,000 collection target = current 5,00,000 + old 2,00,000
    const overview = screen.getByTestId('target-collection');
    expect(overview.textContent).toMatch(/7,00,000/);
    expect(screen.getByTestId('target-chart-sales')).toBeInTheDocument();
  });

  it('a FOS sees own targets read-only (no inputs, no save)', async () => {
    signIn(EMPLOYEE_USER);
    mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Test Field Rep', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('FOS'),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: false, viewer: 'FOS', rows: [ROW], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const grid = await screen.findByTestId('targets-grid');
    await waitFor(() => expect(within(grid).getByText('Party A')).toBeInTheDocument());
    expect(within(grid).queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save targets/i })).not.toBeInTheDocument();
    expect(screen.getByText(/read only/i)).toBeInTheDocument();
  });
});
