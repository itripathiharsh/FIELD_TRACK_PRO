import { beforeEach, describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';

import { FosDayViewPage } from './FosDayViewPage';
import { ADMIN_USER, EMPLOYEE_USER, baseRoutes, mockApi, renderWithProviders, signIn } from '../test/utils';

const FOS_ID = '33333333-3333-3333-3333-333333333333';
const DAY = {
  employee_id: FOS_ID,
  employee_name: 'Rahul Sharma',
  employee_code: 'EMP-001',
  work_date: '2026-11-20',
  timezone: 'Asia/Kolkata',
  session: { start_time: '2026-11-20T03:30:00Z', end_time: null, status: 'STARTED' },
  summary: {},
  visits: [
    { visit_id: 'v1', customer_id: 'c1', outlet_name: 'Gupta Electronics', outlet_code: 'SGRGUS1', area_name: 'Kidwai Nagar',
      zone_name: 'Kanpur', visit_type: 'PLANNED', status: 'COMPLETED', completed: true,
      scheduled_at: '2026-11-19T19:00:00Z', check_in_at: '2026-11-19T19:00:00Z', check_out_at: '2026-11-19T19:25:00Z',
      duration_minutes: 25 },
    { visit_id: 'v2', customer_id: 'c2', outlet_name: 'Shri Balaji Mobile', outlet_code: null, area_name: null,
      zone_name: null, visit_type: 'AD_HOC', status: 'IN_PROGRESS', completed: false,
      scheduled_at: '2026-11-20T04:30:00Z', check_in_at: '2026-11-20T04:35:00Z', check_out_at: null, duration_minutes: null },
    { visit_id: 'v3', customer_id: 'c3', outlet_name: 'Raj Traders', visit_type: 'PLANNED', status: 'PENDING', completed: false,
      scheduled_at: '2026-11-20T09:30:00Z', check_in_at: null, check_out_at: null, duration_minutes: null },
  ],
  completed_count: 1,
  open_count: 1,
  outlets_visited: 2,
};

describe('FosDayViewPage (3.5)', () => {
  beforeEach(() => localStorage.clear());

  it('admin picks a FOS and a date: every outlet with check-in, check-out, duration and status (IST)', async () => {
    signIn(ADMIN_USER);
    const fetchSpy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/employees': [{ id: FOS_ID, full_name: 'Rahul Sharma', employee_code: 'EMP-001', user: { role: 'EMPLOYEE' } }],
      [`/api/v1/workday/employees/${FOS_ID}/visits`]: DAY,
    });
    renderWithProviders(<FosDayViewPage />, { route: `/fos-day?fos=${FOS_ID}&date=2026-11-20` });

    const table = await screen.findByTestId('fos-day-table');
    await waitFor(() => expect(within(table).getByText('Gupta Electronics')).toBeInTheDocument());
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(3);
    // 19:00 UTC on the 19th is 00:30 IST on the 20th
    expect(within(rows[0]).getByText("00:30")).toBeInTheDocument();
    expect(within(rows[0]).getByText('25 min')).toBeInTheDocument();
    expect(within(rows[1]).getByText('Not checked out')).toBeInTheDocument();
    expect(within(table).getByText('Raj Traders')).toBeInTheDocument();
    const summary = screen.getByTestId('fos-day-summary');
    expect(within(summary).getByText('Due, not visited').parentElement?.textContent).toContain('1');
    expect(fetchSpy.mock.calls.some(([u]) => String(u).includes(`/workday/employees/${FOS_ID}/visits?work_date=2026-11-20`))).toBe(true);
  });

  it('admin without a FOS selected sees a prompt, not someone else\'s day', async () => {
    signIn(ADMIN_USER);
    mockApi({ ...baseRoutes(ADMIN_USER), '/api/v1/employees': [] });
    renderWithProviders(<FosDayViewPage />, { route: '/fos-day' });
    expect(await screen.findByText(/select a field officer/i)).toBeInTheDocument();
  });

  it('a field officer sees their own day (no FOS picker)', async () => {
    signIn(EMPLOYEE_USER);
    const fetchSpy = mockApi({ ...baseRoutes(EMPLOYEE_USER), '/api/v1/workday/me/visits': DAY });
    renderWithProviders(<FosDayViewPage />, { route: '/fos-day?date=2026-11-20' });
    expect(await screen.findByText('Gupta Electronics')).toBeInTheDocument();
    expect(screen.queryByLabelText(/field officer/i)).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([u]) => String(u).includes('/workday/me/visits?work_date=2026-11-20'))).toBe(true);
  });
});
