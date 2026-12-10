import { describe, expect, it, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { BrandReviewQueue } from './BrandReviewQueue';
import type { BrandAttributionReview, User } from '../../types';
import { ADMIN_USER, baseRoutes, json, mockApi, renderWithProviders, route, signIn } from '../../test/utils';

const ITEM: BrandAttributionReview = {
  id: 'rv1', kind: 'INVOICE', record_id: 'inv1', status: 'PENDING', current_brand: 'VU', proposed_brand: 'Zebronics',
  rule: 'TALLY_LEDGER', origin: 'RUN', amount: '30389.00', created_at: '2026-12-10T10:00:00Z', decided_at: null,
  decided_by: null, decision_note: null, audit_run_id: null, number: 'SGRG/26-27/1328', date: '2026-10-23',
  customer: 'Harshit Enterprises', ledger_name: 'Harshit Enterprises (ZBR)', ledger_group: 'JITENDRA SIR (Zbr)',
  voucher_type: 'Sales', sales_ledger: null, brand_now: 'VU', agent_ledger_brand: 'Zebronics',
};
const ACCOUNTANT: User = { ...ADMIN_USER, role: 'ACCOUNTANT' } as User;

describe('BrandReviewQueue', () => {
  beforeEach(() => localStorage.clear());

  it('shows the held VU -> Zebronics invoice with its Tally facts; reject needs a note and is sent', async () => {
    signIn(ADMIN_USER);
    let decided: unknown = null;
    let items = [ITEM];
    mockApi({
      ...baseRoutes(ADMIN_USER),
      '/api/v1/brands/attribution/reviews/rv1/decision': route((_u, init) => {
        decided = JSON.parse(String(init?.body));
        items = [{ ...ITEM, status: 'REJECTED', decided_by: 'admin@x', decision_note: 'Booked as VU', decided_at: '2026-12-10T11:00:00Z' }];
        return json({ id: 'rv1', status: 'REJECTED', brand: 'VU', audit_run_id: null });
      }),
      '/api/v1/brands/attribution/reviews': route(() => json(items)),
    });
    renderWithProviders(<BrandReviewQueue />);
    const card = await screen.findByTestId('brand-review-item');
    expect(card).toHaveTextContent('SGRG/26-27/1328');
    expect(card).toHaveTextContent('JITENDRA SIR (Zbr)');
    expect(card).toHaveTextContent('not received from Tally yet');
    expect(screen.getByTestId('brand-review-change')).toHaveTextContent('VU→Zebronics');

    await userEvent.click(screen.getByRole('button', { name: /Reject, keep VU/ }));
    expect(await screen.findByText(/Write the reason/)).toBeInTheDocument();
    expect(decided).toBeNull();

    await userEvent.type(screen.getByLabelText('Note for SGRG/26-27/1328'), 'Booked as VU');
    await userEvent.click(screen.getByRole('button', { name: /Reject, keep VU/ }));
    await waitFor(() => expect(decided).toEqual({ decision: 'REJECT', note: 'Booked as VU' }));
    expect(await screen.findByTestId('brand-review-notice')).toHaveTextContent('kept as VU');
    await userEvent.click(screen.getByRole('button', { name: /decision history/ }));
    expect(screen.getByTestId('brand-review-history')).toHaveTextContent('Rejected');
  });

  it('the accountant sees the queue but cannot decide', async () => {
    signIn(ACCOUNTANT);
    mockApi({ ...baseRoutes(ACCOUNTANT), '/api/v1/brands/attribution/reviews': [ITEM] });
    renderWithProviders(<BrandReviewQueue />);
    expect(await screen.findByTestId('brand-review-item')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Confirm Zebronics/ })).not.toBeInTheDocument();
    expect(screen.getByText('An Admin or Super Admin decides this.')).toBeInTheDocument();
  });
});
