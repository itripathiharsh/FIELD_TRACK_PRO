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

const TL = '44444444-4444-4444-4444-444444444444';
const AMT = (s: string, c: string, o: string) => ({ sales_target: s, current_collection_target: c, old_outstanding_collection_target: o });
const LEVEL = (s: string, c: string, o: string, alloc = AMT('0', '0', '0')) => ({
  set: true, ...AMT(s, c, o), collection_target: String(Number(c) + Number(o)),
  sales_achieved: '400000.00', collection_achieved: '350000.00', sales_pct: 4, collection_pct: 10,
  sales_remaining: '0', collection_remaining: '0', allocated: alloc,
  unallocated: AMT(String(Number(s) - Number(alloc.sales_target)), String(Number(c) - Number(alloc.current_collection_target)),
    String(Number(o) - Number(alloc.old_outstanding_collection_target))),
});
const PFOS = (planned: string) => ({
  employee_id: FOS, employee_name: 'Rahul Sharma', can_assign: true,
  target: { set: true, sales_goal: '2500000.00', current_collection_goal: '1000000.00', old_outstanding_collection_goal: '500000.00', collection_goal: '1500000.00' },
  actual: { sales_achieved: '300000.00', collection_achieved: '100000.00', current_collection_achieved: '100000.00',
            old_outstanding_collection_achieved: '0.00', unallocated_collection: '0.00' },
  sales_pct: 12, collection_pct: 6.7, sales_remaining: '2200000.00', collection_remaining: '1400000.00',
  outlet_planning: { planned_sales: planned, planned_collection: '0.00', still_to_plan_sales: String(2500000 - Number(planned)),
                     still_to_plan_collection: '1500000.00', complete: false },
  outlets_counted: 3, shared_outlets_not_counted: 0,
});
const TEAM = { team_leader_id: TL, team_leader_name: 'Vikas', ...LEVEL('10000000', '4000000', '2000000', AMT('2500000', '1000000', '500000')),
  fos: [PFOS('0')], outlet_planning_complete: 0, fos_count: 1 };
const PLAN = (viewer: string, extra: Record<string, unknown> = {}) => ({
  period: '2026-11', viewer, locked: false, past_month: false, teams: viewer === 'FOS' ? [] : [TEAM], rules: 'Company → TL → FOS → outlet.', ...extra,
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
      '/api/v1/targets/plan': PLAN('ADMIN', { company: { ...LEVEL('15000000', '5000000', '3000000'), can_edit: true }, direct_fos: [], can_assign_team_leaders: true }),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [ROW], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: `/targets?month=2026-11&fos=${FOS}` });
    const grid = await screen.findByTestId('targets-grid');
    await waitFor(() => expect(within(grid).getByText('Party A')).toBeInTheDocument());
    expect(within(grid).getByText(/receipts without bill reference/i)).toBeInTheDocument();
    const sales = within(grid).getByLabelText('sales_target Party A') as HTMLInputElement;
    expect(sales.value).toBe('500000');
    fireEvent.change(sales, { target: { value: '550000' } });
    // live: Rahul's 25,00,000 target minus the 5,50,000 typed
    await waitFor(() => expect(screen.getByTestId('outlet-still-to-plan').textContent).toMatch(/Still to plan ₹19,50,000/));
    const gridCard = grid.closest('[class*="space-y-3"]') as HTMLElement;
    fireEvent.click(within(gridCard).getByRole('button', { name: /save targets/i }));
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
    fireEvent.click(within(goalsPanel).getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/targets/goals') &&
      (init as RequestInit)?.method === 'POST' && String((init as RequestInit)?.body).includes('"sales_goal":"900000"'))).toBe(true));
  });

  it('admin sets the company target and assigns Team Leaders; the not-yet-assigned part updates live', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('COMPANY'),
      '/api/v1/targets/goals': GOALS(true),
      '/api/v1/targets/plan': PLAN('ADMIN', { company: { ...LEVEL('15000000', '5000000', '3000000', AMT('10000000', '4000000', '2000000')), can_edit: true },
                                              direct_fos: [], can_assign_team_leaders: true }),
      '/api/v1/targets/company': { id: 'c' },
      [`/api/v1/targets/team-leaders/${TL}`]: { id: 't' },
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const admin = await screen.findByTestId('plan-admin');
    const left = within(admin).getByTestId('plan-company-left');
    expect(left.textContent).toMatch(/₹50,00,000/);                       // 1.5 Cr company - 1 Cr to Vikas
    fireEvent.change(within(admin).getByLabelText('Vikas Sales target'), { target: { value: '16000000' } });
    expect(left.textContent).toMatch(/over by ₹10,00,000/);
    expect(within(admin).getByRole('button', { name: /save targets/i })).toBeDisabled();
    fireEvent.change(within(admin).getByLabelText('Company Sales target'), { target: { value: '20000000' } });
    expect(left.textContent).toMatch(/₹40,00,000/);
    fireEvent.click(within(admin).getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith(`/targets/team-leaders/${TL}`) &&
      (init as RequestInit)?.method === 'PUT' && String((init as RequestInit)?.body).includes('"sales_target":"16000000"'))).toBe(true));
    expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/targets/company') &&
      String((init as RequestInit)?.body).includes('"sales_target":"20000000"'))).toBe(true);
  });

  it('admin / Team Leader choose the period (month or a week) and set it for every officer from the team table', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('COMPANY'),
      '/api/v1/targets/goals': GOALS(true),
      '/api/v1/targets/plan': PLAN('ADMIN', { flow: 'COMPANY', teams: [], company: { ...LEVEL('15000000', '5000000', '3000000'), can_edit: true, source: 'COMPANY' },
                                              direct_fos: [PFOS('0')], can_assign_team_leaders: true }),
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
    fireEvent.click(within(screen.getByTestId('goals-panel')).getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/targets/goals') &&
      String((init as RequestInit)?.body).includes('"week":1') &&
      String((init as RequestInit)?.body).includes('"sales_goal":"250000"'))).toBe(true));
  });

  it('a FOS splits his own target across his outlets; still to plan updates live and reaches zero', async () => {
    signIn(EMPLOYEE_USER);
    const spy = mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Test Field Rep', is_team_leader: false }],
      '/api/v1/targets/summary': SUMMARY('FOS'),
      '/api/v1/targets/goals': GOALS(false),
      '/api/v1/targets/plan': PLAN('FOS', { me: PFOS('500000.00'), can_plan_outlets: true }),
      '/api/v1/targets/bulk': { saved: 1, ids: ['t1'] },
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'FOS', rows: [ROW], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const mine = await screen.findByTestId('plan-fos');
    await waitFor(() => expect(within(mine).getByTestId('plan-still-to-plan').textContent).toMatch(/20,00,000/));
    expect(screen.queryByTestId('plan-admin')).not.toBeInTheDocument();
    const grid = await screen.findByTestId('targets-grid');
    await waitFor(() => expect(within(grid).getByText('Party A')).toBeInTheDocument());
    const stp = await screen.findByTestId('outlet-still-to-plan');
    expect(stp.textContent).toMatch(/Still to plan ₹20,00,000/);
    fireEvent.change(within(grid).getByLabelText('sales_target Party A'), { target: { value: '2500000' } });
    expect(stp.textContent).toMatch(/Sales: target ₹25,00,000(\.00)?Fully planned/);
    fireEvent.change(within(grid).getByLabelText('sales_target Party A'), { target: { value: '2600000' } });
    expect(stp.textContent).toMatch(/Over by ₹1,00,000/);
    const gridCard = grid.closest('[class*="space-y-3"]') as HTMLElement;
    expect(within(gridCard).getByRole('button', { name: /save targets/i })).toBeDisabled();
    fireEvent.change(within(grid).getByLabelText('sales_target Party A'), { target: { value: '2500000' } });
    fireEvent.click(within(gridCard).getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).includes('/targets/bulk') &&
      String((init as RequestInit)?.body).includes(`"employee_id":"${FOS}"`))).toBe(true));
    // his target (set by the Team Leader): shown, never editable by the FOS
    const goalsPanel = await screen.findByTestId('goals-panel');
    await waitFor(() => expect(within(goalsPanel).getByTestId('goal-plan-gap').textContent).toMatch(/still to plan/));
    expect(within(goalsPanel).queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('a Team Leader sees only his team: assigned, allocated, unallocated; outlet targets read-only', async () => {
    signIn(EMPLOYEE_USER);
    mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/targets/team': [{ employee_id: TL, full_name: 'Vikas', is_team_leader: true },
                               { employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false, reports_to_employee_id: TL }],
      '/api/v1/targets/summary': SUMMARY('TEAM'),
      '/api/v1/targets/goals': { ...GOALS(true), viewer: 'TEAM_LEADER' },
      '/api/v1/targets/plan': PLAN('TEAM_LEADER'),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: false, viewer: 'TEAM_LEADER', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const tl = await screen.findByTestId('plan-team-leader');
    const alloc = within(tl).getByTestId('plan-tl-allocation');
    expect(alloc.textContent).toMatch(/Sales₹1,00,00,000(\.00)?₹25,00,000(\.00)?₹75,00,000/);
    expect(screen.queryByTestId('plan-admin')).not.toBeInTheDocument();
    // live unallocated while assigning FOS targets
    const team = await screen.findByTestId('goal-team-table');

    await waitFor(() => expect(within(team).getByTestId('goals-cap-left').textContent).toMatch(/₹92,00,000/));   // 1 Cr - 8 L typed
    fireEvent.change(within(team).getByLabelText(/sales_goal week 0/), { target: { value: '10000001' } });
    expect(within(team).getByTestId('goals-cap-left').textContent).toMatch(/over by ₹1/);
    expect(within(screen.getByTestId('goals-panel')).getByRole('button', { name: /save targets/i })).toBeDisabled();
  });

  it('one Team Leader (case B): the target goes straight to him; the company line is that same budget, not extra', async () => {
    signIn(ADMIN_USER);
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false, reports_to_employee_id: TL }],
      '/api/v1/targets/summary': SUMMARY('COMPANY'),
      '/api/v1/targets/goals': GOALS(true),
      '/api/v1/targets/plan': PLAN('ADMIN', {
        flow: 'SINGLE_TEAM_LEADER', team_leader_count: 1, direct_fos: [], can_assign_team_leaders: true,
        company: { ...LEVEL('10000000', '4000000', '2000000', AMT('10000000', '4000000', '2000000')), can_edit: true, source: 'TEAM_LEADER' },
      }),
      [`/api/v1/targets/team-leaders/${TL}`]: { id: 't' },
      '/api/v1/targets/company': { id: 'c' },
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const admin = await screen.findByTestId('plan-admin');
    expect(within(admin).getByTestId('plan-flow').textContent).toMatch(/One Team Leader/);
    expect(within(admin).queryByLabelText('Company Sales target')).not.toBeInTheDocument();     // no separate company step
    expect(within(admin).queryByTestId('plan-company-left')).not.toBeInTheDocument();
    expect(within(admin).getByText('Company budget')).toBeInTheDocument();
    // the team's FOS are shown under the Team Leader, not again in a flat admin table
    expect(screen.queryByTestId('goal-team-table')).not.toBeInTheDocument();
    const vikas = within(admin).getByLabelText('Vikas Sales target') as HTMLInputElement;
    fireEvent.change(vikas, { target: { value: '12000000' } });
    expect(within(admin).getByRole('button', { name: /save targets/i })).not.toBeDisabled();
    fireEvent.click(within(admin).getByRole('button', { name: /save targets/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith(`/targets/team-leaders/${TL}`) &&
      String((init as RequestInit)?.body).includes('"sales_target":"12000000"'))).toBe(true));
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/targets/company'))).toBe(false);
  });

  it('saved targets that need reconciliation are listed and flagged, never treated as a new allocation', async () => {
    signIn(ADMIN_USER);
    const legacy = { ...PFOS('0'), flags: [{ code: 'TEAM_TARGET_MISSING', message: 'FOS target saved while Vikas has no Team Leader target for this month.' }] };
    mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false, reports_to_employee_id: TL }],
      '/api/v1/targets/summary': SUMMARY('COMPANY'),
      '/api/v1/targets/goals': GOALS(true),
      '/api/v1/targets/plan': PLAN('ADMIN', {
        flow: 'SINGLE_TEAM_LEADER', direct_fos: [], can_assign_team_leaders: true,
        teams: [{ ...TEAM, set: false, ...AMT('0', '0', '0'), fos: [legacy] }],
        company: { ...LEVEL('0', '0', '0'), set: false, can_edit: true, source: 'TEAM_LEADER' },
        reconciliation: [{ level: 'FOS', name: 'Rahul Sharma', team_leader: 'Vikas', ...legacy.flags[0] }],
      }),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'ADMIN', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const rec = await screen.findByTestId('plan-reconciliation');
    expect(rec.textContent).toMatch(/Rahul Sharma.*team of Vikas.*no Team Leader target/);
    const admin = screen.getByTestId('plan-admin');
    expect(admin.textContent).toMatch(/no Team Leader target yet · ₹25,00,000(\.00)? of FOS targets saved earlier \(needs reconciliation\)/);
    fireEvent.click(within(admin).getByRole('button', { name: /Vikas/ }));
    expect(within(admin).getByTestId('flag-TEAM_TARGET_MISSING')).toBeInTheDocument();
  });

  it('a Team Leader without a team target sees FOS targets read-only, with the reason', async () => {
    signIn(EMPLOYEE_USER);
    mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/targets/team': [{ employee_id: FOS, full_name: 'Rahul Sharma', is_team_leader: false, reports_to_employee_id: TL }],
      '/api/v1/targets/summary': SUMMARY('TEAM'),
      '/api/v1/targets/goals': { ...GOALS(true), viewer: 'TEAM_LEADER' },
      '/api/v1/targets/plan': PLAN('TEAM_LEADER', { teams: [{ ...TEAM, set: false, ...AMT('0', '0', '0') }] }),
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: false, viewer: 'TEAM_LEADER', rows: [], totals: TOTALS },
    });
    renderWithProviders(<MonthlyTargetsPage />, { route: '/targets?month=2026-11' });
    const panel = await screen.findByTestId('goals-panel');
    await waitFor(() => expect(panel).toHaveTextContent(/once the admin has given you a team target/));
    expect(within(panel).queryByRole('textbox')).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: /save targets/i })).not.toBeInTheDocument();
  });
});
