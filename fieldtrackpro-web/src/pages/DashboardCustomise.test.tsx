import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import { DashboardPage } from './DashboardPage';
import { NotificationBell } from '../components/layout/NotificationBell';
import { ADMIN_USER, EMPLOYEE_USER, baseRoutes, json, mockApi, renderWithProviders, signIn } from '../test/utils';
import { defaultLayout, mergeLayout } from '../components/dashboard/registry';
import { tallyState } from '../components/dashboard/tallyState';

/** The dashboard plus the header bell: "Needs attention" items now live in the bell, not on the dashboard. */
async function renderDash() {
  renderWithProviders(<><NotificationBell /><DashboardPage /></>);
  expect(screen.queryByTestId('attention-strip')).not.toBeInTheDocument();     // nothing on the dashboard itself
  fireEvent.click(screen.getByRole('button', { name: 'Notifications' }));
}

function summary() {
  return {
    period: 'LIVE', is_historical: false, is_history: false, data_source: 'LIVE_INVOICES', as_of_date: '2026-11-29',
    kpis: {
      total_outlets: 5, total_sales: '1000000', total_collection: '600000', total_collection_posted_in_tally: '500000',
      total_collection_verified_awaiting_tally: '100000', total_market_outstanding: '400000', total_overdue_gt_90: '100000',
      total_employees: 3, total_visits: 4, completed_visits: 2, pending_visits: 1, in_progress_visits: 1,
      flagged_visits: 0, gps_verified_visits: 4, total_exceptions: 0, pending_exceptions: 0, total_collections_count: 2, total_orders_count: 0,
    },
    brand_breakdown: [{ brand: 'USHA', dimension_name: 'USHA', outlets_count: 3, sales: '1000000', collection: '600000', market_outstanding: '400000',
      bucket_lt_15: '0', bucket_15_30: '0', bucket_30_45: '0', bucket_45_60: '0', bucket_60_75: '0', bucket_75_90: '0', bucket_gt_90: '100000' }],
    fos_breakdown: [], zone_breakdown: [], area_breakdown: [],
    ageing_distribution: { '<15': '100000', '15-30': '0', '30-45': '0', '45-60': '0', '60-75': '0', '75-90': '200000', '>90': '100000' },
    recent_exceptions: [], hidden_brands: [],
  };
}
const OFFLINE_TALLY = {
  is_connected: false, agent_status: 'OFFLINE', sync_state: 'OFFLINE', tally_company_name: 'SGRG SERVICES',
  last_heartbeat_at: '2026-11-25T16:01:11Z', last_sync_at: '2026-11-25T13:58:53Z',
  total_invoices_synced: 10, total_payments_synced: 5, total_customers_synced: 3,
};
const PENDING = [{ id: 'p1', period_year: 2026, period_month: 10, period_name: 'October 2026', status: 'PENDING_CLOSE', snapshot_count: 1,
  total_outlets: 1, total_sales: '1', total_collection: '1', total_market_os: '1', total_overdue_gt_90: '0' },
{ id: 'p2', period_year: 2026, period_month: 11, period_name: 'November 2026', status: 'OPEN', snapshot_count: 0,
  total_outlets: 0, total_sales: '0', total_collection: '0', total_market_os: null, total_overdue_gt_90: null }];

function adminRoutes(extra: Record<string, unknown> = {}) {
  return {
    ...baseRoutes(ADMIN_USER),
    '/api/v1/visits': [], '/api/v1/customers': [], '/api/v1/employees': [],
    '/api/v1/dashboard/summary': summary(),
    '/api/v1/integrations/tally/status': OFFLINE_TALLY,
    '/api/v1/reports/monthly-periods': PENDING,
    ...extra,
  };
}
const kpiTitles = () => Array.from(screen.getByTestId('kpi-grid').querySelectorAll('div.rounded-xl > div > span:first-child')).map((e) => e.textContent);

describe('Dashboard - layout registry', () => {
  it('merges a saved layout with what the role may see', () => {
    const merged = mergeLayout('FOS', { version: 1, kpis: [{ id: 'sales', visible: true }, { id: 'my_outlets', visible: false }, { id: 'ghost', visible: true }], sections: [] });
    expect(merged.kpis.map((k) => k.id)).not.toContain('sales');          // admin card: never for a FOS
    expect(merged.kpis.map((k) => k.id)).not.toContain('ghost');          // unknown widget ignored
    expect(merged.kpis[0]).toEqual({ id: 'my_outlets', visible: false }); // saved order and visibility first
    expect(merged.kpis.length).toBe(defaultLayout('FOS').kpis.length);    // new widgets keep their default
    expect(defaultLayout('ADMIN').kpis.find((k) => k.id === 'field_team')?.visible).toBe(false);
  });

  it('describes the Tally connection from the heartbeat, with how old the data is', () => {
    const now = new Date('2026-11-29T08:00:00Z').getTime();
    const off = tallyState(OFFLINE_TALLY as never, now);
    expect(off.tone).toBe('bad');
    expect(off.title).toBe('Tally connection lost');
    expect(off.detail).toMatch(/last signal 25\/11\/2026.*\(4 days ago\)/);
    expect(off.detail).toMatch(/Data last received 25\/11\/2026 19:28 IST/);
    expect(tallyState({ ...OFFLINE_TALLY, sync_state: 'OK', agent_status: 'ONLINE' } as never, now).title).toBe('Tally connected');
    expect(tallyState({ ...OFFLINE_TALLY, sync_state: 'TALLY_UNAVAILABLE', agent_status: 'ONLINE' } as never, now).title).toMatch(/Tally is closed/);
  });
});

describe('Dashboard - admin, customisable', () => {
  beforeEach(() => { localStorage.clear(); sessionStorage.clear(); signIn(ADMIN_USER); });

  it('default layout: the essential cards only; needs-attention items (in the bell) with an accurate Tally status and the monthly close', async () => {
    mockApi(adminRoutes());
    await renderDash();
    await waitFor(() => expect(kpiTitles()).toEqual(['Sales', 'Collected', 'Outstanding', 'Over 90 days', 'Visits', 'Geo Compliance']));
    expect(screen.queryByText('Field Representatives')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('attention-tally')).toHaveTextContent('Tally connection lost'));
    const tally = screen.getByTestId('attention-tally');
    expect(tally).toHaveTextContent(/No signal from the office computer/);
    expect(tally).not.toHaveTextContent(/Standby/i);                       // OFFLINE is never softened to "standby"
    expect(await screen.findByTestId(/attention-month-close/)).toHaveTextContent('October 2026 is ready to review and lock');
    expect(screen.getByTestId('attention-awaiting-tally')).toHaveTextContent('₹1,00,000');
    expect(screen.getByTestId('section-ageing')).toBeInTheDocument();
    expect(screen.getByTestId('brand-table')).toHaveTextContent('USHA');
  });

  it('system alerts appear once: the Tally card covers the heartbeat alert, other alerts get one System health card', async () => {
    const alert = (key: string, title: string, severity: string) => ({ id: key, alert_key: key, category: 'x', severity, status: 'OPEN',
      title, message: '', action: null, details: null, occurrences: 1, first_seen_at: '2026-11-29T00:00:00Z', last_seen_at: '2026-11-29T00:00:00Z' });
    mockApi(adminRoutes({ '/api/v1/monitoring/alerts': [
      alert('tally_agent_heartbeat', 'Tally connection lost', 'CRITICAL'),
      alert('disk_root', 'Server storage is almost full (84% used)', 'WARNING'),
      alert('stale_visits', '33 visit(s) not checked out after 4 hours', 'WARNING')] }));
    await renderDash();
    const sys = await screen.findByTestId('attention-system');
    expect(sys).toHaveTextContent('System health: 2 warnings');
    expect(sys).toHaveTextContent(/Server storage is almost full.*33 visit\(s\) not checked out/);
    expect(sys).not.toHaveTextContent('Tally connection lost');
    await waitFor(() => expect(screen.getByTestId('attention-tally')).toHaveTextContent('Tally connection lost'));
  });

  it('hide, reorder and save: the layout goes to the server; cancel throws changes away; reset restores the default', async () => {
    const spy = mockApi(adminRoutes({
      '/api/v1/dashboard/preferences': (_url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') return json(JSON.parse(String(init.body)));
        if (init?.method === 'DELETE') return new Response(null, { status: 204 });
        return json({ layout: null });
      },
    }));
    renderWithProviders(<DashboardPage />);
    await waitFor(() => expect(kpiTitles()[2]).toBe('Outstanding'));
    fireEvent.click(screen.getByRole('button', { name: /customise dashboard/i }));
    const panel = screen.getByTestId('customise-panel');
    fireEvent.click(within(panel).getByLabelText('Show Outstanding'));
    expect(kpiTitles()).not.toContain('Outstanding');                          // live preview while editing
    fireEvent.click(within(panel).getByRole('button', { name: 'Move Visits up' }));
    fireEvent.click(within(panel).getByLabelText('Show Outstanding by age'));
    expect(screen.queryByTestId('section-ageing')).not.toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: /save layout/i }));
    await waitFor(() => expect(screen.queryByTestId('customise-panel')).not.toBeInTheDocument());
    const put = spy.mock.calls.find(([u, i]) => String(u).endsWith('/dashboard/preferences') && (i as RequestInit)?.method === 'PUT');
    const body = JSON.parse(String((put![1] as RequestInit).body)).layout;
    expect(body.kpis.find((k: { id: string }) => k.id === 'outstanding').visible).toBe(false);
    expect(body.kpis.map((k: { id: string }) => k.id).indexOf('visits')).toBe(3);   // moved up one place
    expect(body.sections.find((k: { id: string }) => k.id === 'ageing').visible).toBe(false);
    expect(kpiTitles()).toEqual(['Sales', 'Collected', 'Visits', 'Over 90 days', 'Geo Compliance']);
    // cancel discards
    fireEvent.click(screen.getByRole('button', { name: /customise dashboard/i }));
    fireEvent.click(within(screen.getByTestId('customise-panel')).getByLabelText('Show Sales'));
    fireEvent.click(within(screen.getByTestId('customise-panel')).getByRole('button', { name: /^cancel$/i }));
    expect(kpiTitles()).toContain('Sales');
    // reset to default
    fireEvent.click(screen.getByRole('button', { name: /customise dashboard/i }));
    fireEvent.click(within(screen.getByTestId('customise-panel')).getByRole('button', { name: /reset to default/i }));
    await waitFor(() => expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/dashboard/preferences') && (i as RequestInit)?.method === 'DELETE')).toBe(true));
    await waitFor(() => expect(kpiTitles()).toEqual(['Sales', 'Collected', 'Outstanding', 'Over 90 days', 'Visits', 'Geo Compliance']));
    expect(screen.getByTestId('section-ageing')).toBeInTheDocument();
  });

  it('a saved layout is applied on the next visit, and critical warnings stay even when everything is hidden', async () => {
    const hidden = { layout: { version: 1, kpis: defaultLayout('ADMIN').kpis.map((k) => ({ ...k, visible: false })),
      sections: defaultLayout('ADMIN').sections.map((s) => ({ ...s, visible: false })) } };
    mockApi(adminRoutes({ '/api/v1/dashboard/preferences': hidden }));
    await renderDash();
    expect(await screen.findByText(/Everything is hidden/)).toBeInTheDocument();
    expect(screen.queryByTestId('kpi-grid')).not.toBeInTheDocument();
    expect(await screen.findByTestId('attention-tally')).toHaveTextContent('Tally connection lost');
    expect(await screen.findByTestId(/attention-month-close/)).toBeInTheDocument();
    // "Remind me later" hides the monthly close for this session; the other items stay
    fireEvent.click(screen.getByRole('button', { name: /Remind me later: Monthly close/ }));
    await waitFor(() => expect(screen.queryByTestId(/attention-month-close/)).not.toBeInTheDocument());
    expect(screen.getByTestId('attention-tally')).toBeInTheDocument();
  });
});

describe('Dashboard - Team Leader and FOS', () => {
  beforeEach(() => { localStorage.clear(); sessionStorage.clear(); signIn(EMPLOYEE_USER); });

  const TL_SUMMARY = { period: '2026-11', locked: false, viewer: 'TEAM_LEADER', scope: 'TEAM', totals: null, fos: [], daily: [], rules: '' };

  it('a Team Leader sees his team (from the planning view) and his own day, never company figures', async () => {
    const spy = mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/visits/me/today': [], '/api/v1/customers': [],
      '/api/v1/targets/summary': TL_SUMMARY,
      '/api/v1/targets/plan': { period: '2026-11', viewer: 'TEAM_LEADER', locked: false, past_month: false, rules: '',
        teams: [{ team_leader_id: 't1', team_leader_name: 'Amit', set: true, fos_count: 1, outlet_planning_complete: 0,
          fos: [{ employee_id: 'f1', employee_name: 'Yogesh', can_assign: true,
            target: { set: true, sales_goal: '2000000', current_collection_goal: '1000000', old_outstanding_collection_goal: '200000', collection_goal: '1200000' },
            actual: { sales_achieved: '500000', collection_achieved: '300000', current_collection_achieved: '0', old_outstanding_collection_achieved: '0', unallocated_collection: '0' },
            sales_pct: 25, collection_pct: 25, sales_remaining: '0', collection_remaining: '0',
            outlet_planning: { planned_sales: '0', planned_collection: '0', still_to_plan_sales: '2000000', still_to_plan_collection: '1200000', complete: false },
            outlets_counted: 5, shared_outlets_not_counted: 0 }] }] },
    });
    renderWithProviders(<DashboardPage />);
    expect(await screen.findByText('My Team & Day')).toBeInTheDocument();
    const table = await screen.findByTestId('team-fos-table');
    expect(table).toHaveTextContent(/Yogesh.*20,00,000.*5,00,000.*\(25%\)/);
    expect(screen.queryByText('Sales', { selector: 'span' })).not.toBeInTheDocument();      // no company KPI
    expect(spy.mock.calls.some(([u]) => String(u).includes('/dashboard/summary'))).toBe(false);
  });

  it('a FOS sees his day, his targets and his outlet targets', async () => {
    mockApi({
      ...baseRoutes(EMPLOYEE_USER),
      '/api/v1/visits/me/today': [], '/api/v1/customers': [],
      '/api/v1/targets/summary': { ...TL_SUMMARY, viewer: 'FOS', scope: 'FOS' },
      '/api/v1/targets': { period: '2026-11', locked: false, can_edit: true, viewer: 'FOS', totals: null, rows: [{
        id: 't1', period: '2026-11', locked: false, employee_id: 'f1', customer_id: 'c1', outlet_name: 'Gupta Electronics',
        sales_target: '500000', sales_achieved: '100000', sales_remaining: '400000', sales_pct: 20,
        current_collection_target: '0', old_outstanding_collection_target: '0', total_collection_target: '300000',
        collection_achieved: '50000', current_collection_achieved: '0', old_outstanding_collection_achieved: '0',
        unallocated_collection: '0', collection_remaining: '0', collection_pct: null, flags: [] }] },
    });
    await renderDash();
    expect(await screen.findByText('My Day')).toBeInTheDocument();
    expect(await screen.findByTestId('my-outlet-targets')).toHaveTextContent(/Gupta Electronics.*5,00,000.*1,00,000.*\(20%\)/);
    expect(screen.getByTestId('attention-no-visits')).toHaveTextContent('No visits planned for today');
    expect(screen.queryByTestId('team-fos-table')).not.toBeInTheDocument();
  });
});
