import { describe, expect, it, vi, beforeEach } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { SystemHealthPage } from './SystemHealthPage';
import { SystemAlertBanner } from '../components/layout/SystemAlertBanner';
import { ADMIN_USER, renderWithProviders, signIn } from '../test/utils';
import type { MonitoringStatus, SystemAlert } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    hasStoredSession: vi.fn().mockReturnValue(true),
    getCurrentUser: vi.fn().mockResolvedValue({
      id: '11111111-1111-1111-1111-111111111111', email: 'admin@fieldtrack.test', mobile_number: null,
      full_name: 'Test Administrator', role: 'ADMIN', is_active: true, territory_id: null, employee_id: null,
    }),
    clearSession: vi.fn(),
    login: vi.fn(),
    logout: vi.fn(),
    getMonitoringStatus: vi.fn(),
    getSystemAlerts: vi.fn(),
    acknowledgeSystemAlert: vi.fn(),
  },
}));

import { apiClient } from '../api/client';

const alert = (over: Partial<SystemAlert>): SystemAlert => ({
  id: 'a1', alert_key: 'tally_agent_heartbeat', category: 'tally', severity: 'CRITICAL', status: 'OPEN',
  title: 'Tally agent not reporting', message: 'SGRG VM: last heartbeat 2.5 h ago.',
  action: 'Check the TSplus session on the client VM.', details: null, occurrences: 4,
  first_seen_at: '2026-11-25T10:00:00Z', last_seen_at: '2026-11-25T10:15:00Z',
  resolved_at: null, acknowledged_at: null, acknowledged_by: null, ...over,
});

const status: MonitoringStatus = {
  checked_at: '2026-11-25T10:15:00Z', overall: 'CRITICAL', open_critical: 1, open_warning: 1,
  push_notifications: 'NOT_CONFIGURED: no Firebase credentials on the server; alerts are in-app only.',
  checks: [
    { key: 'database', category: 'database', status: 'OK', title: 'Database reachable', message: 'SELECT 1 answered in 3 ms.' },
    { key: 'backup', category: 'backup', status: 'UNKNOWN', title: 'Backup status unknown', message: 'No status file.' },
    { key: 'stale_visits', category: 'visits', status: 'WARNING', title: '31 visit(s) checked in for over 4 h', message: '...' },
  ],
};

const mocked = (f: unknown) => f as ReturnType<typeof vi.fn>;

describe('SystemHealthPage', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn(ADMIN_USER);
    vi.clearAllMocks();
    mocked(apiClient.getMonitoringStatus).mockResolvedValue(status);
    mocked(apiClient.getSystemAlerts).mockImplementation(async (s: string) =>
      s === 'active'
        ? [alert({}), alert({ id: 'a2', alert_key: 'stale_visits', category: 'visits', severity: 'WARNING', title: '31 visit(s) checked in for over 4 h', message: 'Most: Ravi (16).' })]
        : [alert({ id: 'a3', alert_key: 'disk_root', status: 'RESOLVED', severity: 'WARNING', title: 'Disk 82% full (/)', resolved_at: '2026-11-25T09:00:00Z' })],
    );
  });

  it('separates critical and warning alerts and shows what to do', async () => {
    renderWithProviders(<SystemHealthPage />);
    const crit = await screen.findByTestId('alert-tally_agent_heartbeat');
    expect(crit.className).toMatch(/rose/);
    expect(within(crit).getByText('Critical')).toBeInTheDocument();
    expect(within(crit).getByText(/TSplus/)).toBeInTheDocument();
    expect(within(crit).getByText(/seen in 4 checks/)).toBeInTheDocument();
    const warn = screen.getByTestId('alert-stale_visits');
    expect(warn.className).toMatch(/amber/);
    expect(screen.getByText('Critical (1)')).toBeInTheDocument();
    expect(screen.getByText('Warnings (1)')).toBeInTheDocument();
    expect(screen.getByTestId('overall-status')).toHaveTextContent('1 critical, 1 warning');
    expect(screen.getByTestId('check-database')).toHaveTextContent('Database reachable');
    expect(screen.getByText(/Recently resolved \(1\)/)).toBeInTheDocument();
  });

  it('says honestly that phone push is not configured', async () => {
    renderWithProviders(<SystemHealthPage />);
    expect(await screen.findByTestId('push-not-configured')).toHaveTextContent(/not configured/);
  });

  it('acknowledges an alert and can force a fresh check', async () => {
    mocked(apiClient.acknowledgeSystemAlert).mockResolvedValue(alert({ status: 'ACKNOWLEDGED', acknowledged_at: '2026-11-25T10:20:00Z' }));
    renderWithProviders(<SystemHealthPage />);
    const crit = await screen.findByTestId('alert-tally_agent_heartbeat');
    await userEvent.click(within(crit).getAllByRole('button', { name: /acknowledge/i })[0]);
    await waitFor(() => expect(apiClient.acknowledgeSystemAlert).toHaveBeenCalledWith('a1'));
    expect(await within(screen.getByTestId('alert-tally_agent_heartbeat')).findByText('Acknowledged', { selector: 'span' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /check now/i }));
    await waitFor(() => expect(apiClient.getMonitoringStatus).toHaveBeenLastCalledWith(true));
  });

  it('shows an error instead of an empty page when the API fails', async () => {
    mocked(apiClient.getMonitoringStatus).mockRejectedValue(new Error('Network down'));
    renderWithProviders(<SystemHealthPage />);
    expect(await screen.findByText(/Network down/)).toBeInTheDocument();
  });
});

describe('SystemAlertBanner', () => {
  beforeEach(() => {
    signIn(ADMIN_USER);
    vi.clearAllMocks();
  });

  it('is red when anything critical is open and links to System Health', async () => {
    mocked(apiClient.getSystemAlerts).mockResolvedValue([alert({}), alert({ id: 'w', severity: 'WARNING', title: 'w' })]);
    renderWithProviders(<SystemAlertBanner pollMs={60_000} />);
    const b = await screen.findByTestId('system-alert-banner');
    expect(b.className).toMatch(/rose/);
    expect(b).toHaveTextContent('1 critical, 1 warning');
    expect(within(b).getByRole('link', { name: 'View' })).toHaveAttribute('href', '/system-health');
  });

  it('is amber for warnings only, and hidden when everything is acknowledged or clear', async () => {
    mocked(apiClient.getSystemAlerts).mockResolvedValue([alert({ severity: 'WARNING', title: 'Disk 85% full' })]);
    const { unmount } = renderWithProviders(<SystemAlertBanner pollMs={60_000} />);
    const b = await screen.findByTestId('system-alert-banner');
    expect(b.className).toMatch(/amber/);
    unmount();
    mocked(apiClient.getSystemAlerts).mockResolvedValue([alert({ status: 'ACKNOWLEDGED' })]);
    renderWithProviders(<SystemAlertBanner pollMs={60_000} />);
    await waitFor(() => expect(apiClient.getSystemAlerts).toHaveBeenCalled());
    expect(screen.queryByTestId('system-alert-banner')).not.toBeInTheDocument();
  });
});
