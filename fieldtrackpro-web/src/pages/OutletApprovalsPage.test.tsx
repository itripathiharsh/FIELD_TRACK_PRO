import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import { OutletApprovalsPage } from './OutletApprovalsPage';
import { ADMIN_USER, baseRoutes, mockApi, renderWithProviders, signIn } from '../test/utils';

describe('OutletApprovalsPage (3.5): one page for new shops, photo/GPS proofs and location changes', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn(ADMIN_USER);
  });

  it('shows the three tabs with pending counts and switches between the queues', async () => {
    const spy = mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/customers/prospects': [{ id: 'p1' }, { id: 'p2' }],
      '/api/v1/location-proposals': [],
      '/api/v1/customers/outlet-proofs': [],
    });
    renderWithProviders(<OutletApprovalsPage />, { route: '/customers/outlet-verification' });
    expect(await screen.findByRole('heading', { name: 'Outlet Approvals' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('approvals-tab-new').textContent).toContain('2'));
    expect(screen.getByTestId('approvals-tab-proofs')).toHaveAttribute('aria-selected', 'true');   // default tab
    fireEvent.click(screen.getByTestId('approvals-tab-new'));
    expect(screen.getByTestId('approvals-tab-new')).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByTestId('approvals-tab-locations'));
    expect(screen.getByTestId('approvals-tab-locations')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText(/approved automatically, no action needed/i)).toBeInTheDocument();
    expect(spy).toHaveBeenCalled();
  });
});
