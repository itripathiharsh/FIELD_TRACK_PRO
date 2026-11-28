import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { PageHeader } from '../components/ui/PageHeader';
import { NewOutletApprovalsQueue } from '../components/customers/NewOutletApprovalsQueue';
import { LocationApprovalsQueue } from '../components/customers/LocationApprovalsQueue';
import { OutletVerificationPage } from './OutletVerificationPage';

type Tab = 'new' | 'proofs' | 'locations';
const TABS: { id: Tab; label: string; hint: string }[] = [
  { id: 'new', label: 'New Shops', hint: 'Shops a field officer added that are not outlets yet' },
  { id: 'proofs', label: 'Photo / GPS Proofs', hint: 'Live photo + GPS of existing outlets' },
  { id: 'locations', label: 'Location Changes', hint: 'Requests to move an outlet’s map pin' },
];

/**
 * Release 3.5: ONE page for everything the field sends in about outlets (it used to be split between the Customers
 * page tabs and Outlet Verification). Nothing changed in how each item is approved - only where it is reviewed.
 *
 * Automatic approvals (no admin action needed):
 *  - a new shop with its first live photo + GPS becomes a live outlet at once (unless the officer overrode a
 *    duplicate warning);
 *  - an existing outlet with no location gets its first live photo + GPS as its location.
 * Everything that remains here needs an admin decision.
 */
export const OutletApprovalsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const raw = params.get('tab');
  const tab: Tab = raw === 'proofs' || raw === 'locations' ? raw : raw === 'new' ? 'new' : 'proofs';
  const [counts, setCounts] = useState<Record<Tab, number | null>>({ new: null, proofs: null, locations: null });

  const refreshCounts = useCallback(async () => {
    const [p, l, o] = await Promise.all([
      apiClient.getCustomerProspects({ status: 'PENDING' }).then((x) => x.length).catch(() => null),
      apiClient.getLocationProposals({ status: 'PENDING', limit: 100 }).then((x) => x.length).catch(() => null),
      apiClient.getOutletProofs({ status: 'PENDING', limit: 1 }).then((r) => r.total).catch(() => null),
    ]);
    setCounts({ new: p, locations: l, proofs: o });
  }, []);

  useEffect(() => {
    void refreshCounts();
  }, [refreshCounts, tab]);

  const select = (t: Tab) =>
    setParams((prev) => {
      const n = new URLSearchParams(prev);
      n.set('tab', t);
      return n;
    }, { replace: true });

  return (
    <div className="space-y-space-6 max-w-7xl mx-auto">
      <PageHeader
        title="Outlet Approvals"
        subtitle="New shops, outlet photo / GPS proofs and location changes sent from the field - one place to review them."
      />
      <div className="flex flex-wrap items-center gap-2 border-b border-outline-variant pb-2" role="tablist" aria-label="Outlet approvals">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            title={t.hint}
            data-testid={`approvals-tab-${t.id}`}
            onClick={() => select(t.id)}
            className={`px-4 py-2 text-xs font-bold rounded-lg transition-colors cursor-pointer flex items-center gap-2 ${
              tab === t.id ? 'bg-primary text-on-primary shadow-xs' : 'bg-surface text-on-surface-variant hover:text-on-surface'
            }`}
          >
            <span>{t.label}</span>
            {(counts[t.id] ?? 0) > 0 && (
              <span className="px-2 py-0.5 text-[11px] font-black rounded-full bg-amber-400 text-amber-950">{counts[t.id]}</span>
            )}
          </button>
        ))}
      </div>
      <p className="text-[11px] text-on-surface-variant">
        Approved automatically, no action needed: a new shop with its first live photo + GPS, and an outlet&apos;s first
        location. What is listed here needs your decision.
      </p>
      {tab === 'new' ? (
        <NewOutletApprovalsQueue onProspectReviewed={() => void refreshCounts()} />
      ) : tab === 'locations' ? (
        <LocationApprovalsQueue onProposalReviewed={() => void refreshCounts()} />
      ) : (
        <OutletVerificationPage embedded />
      )}
    </div>
  );
};

export default OutletApprovalsPage;
