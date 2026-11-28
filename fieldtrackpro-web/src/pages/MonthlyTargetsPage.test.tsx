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

const GB = (set: boolean, sales: string) => ({
  set, sales_goal: sales, current_collection_goal: '300000.00', old_outstanding_collection_goal: '200000.00',
  collection_goal: '500000.00', sales_achieved: '400000.00', sales_remaining: '400000.00', sales_pct: 50,
  collection_achieved: '350000.00', current_collection_achieved: '100000.00', old_outstanding_collection_achieved: '200000.00',
  unallocated_collection: '50000.00', collection_remaining: '150000.00', collection_pct: 70, notes: null,
});
const GOALS = (canEdit: boolean) => ({
  period: '2026-11', locked: false, viewer: canEdit ? 'ADMIN' : 'FOS',
  weeks: [{ week: 1, start: '2026-11-01', end: '2026-11-07' }],
  rows: [{
    employee_id: FOS, employee_name: 'Rahul Sharma', can_edit: canEdit, month: GB(true, '800000.00'),
    weeks: [{ week: 1, start: '2026-11-01', end: '2026-11-07', ...GB(false, '0.00') }],
    planned: { sales: '500000.00', current_collection: '500000.00', old_outstanding_collection: '200000.00',
               collection: '700000.00', sales_gap: '300000.00', collection_gap: '0.00' },
    outlets_counted: 12, shared_outlets_not_counted: 1,
  }],
  totals: { fos_with_goal: 1, sales_goal: '800000.00', sales_achieved: '400000.00', sales_pct: 50, sales_remaining: '400000.00',
            collection_goal: '500000.00', collection_achieved: '350000.00', collection_pct: 70, collection_remaining: '150000.00' },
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
      '/api/v1/targets/goals': GOALS(true),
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
    // admin edits the FOS's month goal; one save request for the changed goal only
    const goalsPanel = screen.getByTestId('goals-panel');
    const g = within(goalsPanel).getByLabelText(/sales_goal week 0/) as HTMLInputElement;
    expect(g.value).toBe('800000');
    fireEvent.change(g, { target: { value: '900000' } });
    fireEvent.click(within(goalsPanel).getByRole('button', { name: /save goals/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/targets/goals') &&
      (init as RequestInit)?.method === 'POST' && String((init as RequestInit)?.body).includes('"sales_goal":"900000"'))).toBe(true));
  });

  it('admin / Team Leader choose the period (month or a week) and set it for every officer from the team table', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('COMPANY'),
      '/api/v1/targets/goals': GOALS(true),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const team = await screen.findByTestId('goal-team-table');
    await waitFor(() => expect(within(team).getByText('Rahul Sharma')).toBeInTheDocument());
    // Whole month: typing a goal updates %, the total row and the unsaved marker at once (before saving).
    const monthInput = within(team).getByLabelText(/sales_goal week 0/) as HTMLInputElement;
    fireEvent.change(monthInput, { target: { value: '1600000' } });
    expect(team.querySelector('tfoot')?.textContent).toMatch(/16,00,000/);
    expect(within(team).getByText('Rahul Sharma').parentElement?.textContent).toMatch(/25\.0%/);   // 4,00,000 of 16,00,000
    expect(screen.getByTestId('goals-unsaved').textContent).toMatch(/1 unsaved change/);
    fireEvent.change(screen.getByLabelText('Goal period'), { target: { value: '1' } });
    const wk = within(team).getByLabelText(/sales_goal week 1/) as HTMLInputElement;
    fireEvent.change(wk, { target: { value: '250000' } });
    fireEvent.click(within(screen.getByTestId('goals-panel')).getByRole('button', { name: /save goals/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/targets/goals') &&
      String((init as RequestInit)?.body).includes('"week":1') &&
      String((init as RequestInit)?.body).includes('"sales_goal":"250000"'))).toBe(true));
  });

  it('a FOS sees own targets read-only (no inputs, no save)', async () => {
    signIn(EMPLOYEE_USER);
    mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Test Field Rep', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('FOS'),
      '/api/v1/targets/goals': GOALS(false),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: false, viewer: 'FOS', rows: [ROW], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const grid = await screen.findByTestId('targets-grid');
    await waitFor(() => expect(within(grid).getByText('Party A')).toBeInTheDocument());
    expect(within(grid).queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save targets/i })).not.toBeInTheDocument();
    expect(screen.getAllByText(/read only/i).length).toBeGreaterThan(0);
    // the goal set by the Team Leader / admin: shown, never editable by the FOS
    const goalsPanel = await screen.findByTestId('goals-panel');
    await waitFor(() => expect(within(goalsPanel).getByTestId('goal-plan-gap').textContent).toMatch(/still to plan/));
    expect(within(goalsPanel).queryByRole('textbox')).not.toBeInTheDocument();
  });
});
