import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, ClipboardCheck, XCircle } from 'lucide-react';
import { apiClient } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import type { BrandAttributionReview } from '../../types';
import { isAdmin } from '../../utils/roles';
import { formatMoney } from '../../utils/money';
import { Button } from '../ui/Button';
import { ErrorBanner } from '../ui/ErrorBanner';

/** Plain words for the rule that proposed the brand. */
const RULE_TEXT: Record<string, string> = {
  TALLY_LEDGER: "the brand the Tally agent reads for this customer's ledger",
  GROUP_NAME: "a brand named in the customer's Tally group",
  LEDGER_NAME: "a brand written in brackets in the customer's Tally ledger name",
  SETTLED_INVOICES: 'the brand of the invoices this receipt settles',
  SALES_LEDGER: 'the brand sales ledger the sale is booked to in Tally',
  VOUCHER_TYPE: 'the Tally voucher type',
  OVERRIDE: 'the brand set on the ledger in Outlet Mapping',
  LEDGER_GROUP: 'a confirmed ledger-group rule',
  COMPANY: 'the Tally company',
};

const STATUS_TEXT: Record<string, string> = {
  CONFIRMED: 'Confirmed',
  REJECTED: 'Rejected',
  SUPERSEDED: 'Already had that brand',
  REVERTED: 'Confirmed, later reverted',
};

const fmtDate = (d?: string | null) => (d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '-');
const fmtTime = (d?: string | null) => (d ? new Date(d).toLocaleString('en-IN') : '-');

interface Props {
  /** Shorter heading text for the Outlet Mapping > Unattributed sales tab. */
  compact?: boolean;
  /** Called after a decision (e.g. to refresh counts on the page). */
  onDecided?: () => void;
}

/**
 * Release 3.5: brand changes that would REPLACE a brand a Tally record already carries, read only from the customer's
 * ledger / group / name. Nothing applies them automatically; an Admin / Super Admin confirms or rejects each one here,
 * and the decision (who, when, note) is kept.
 */
export function BrandReviewQueue({ compact = false, onDecided }: Props) {
  const { user } = useAuth();
  const canDecide = isAdmin(user); // ADMIN / SUPER_ADMIN; the accountant sees the queue read-only
  const [pending, setPending] = useState<BrandAttributionReview[]>([]);
  const [decided, setDecided] = useState<BrandAttributionReview[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);

  const load = useCallback(async () => {
    try {
      const all = await apiClient.getBrandReviews();
      setPending(all.filter((r) => r.status === 'PENDING'));
      setDecided(all.filter((r) => r.status !== 'PENDING'));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load brand reviews');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const decide = async (r: BrandAttributionReview, decision: 'CONFIRM' | 'REJECT') => {
    const note = (notes[r.id] || '').trim();
    if (decision === 'REJECT' && !note) {
      setError('Write the reason for rejecting before you reject.');
      return;
    }
    setBusy(r.id);
    setError(null);
    setNotice(null);
    try {
      const res = await apiClient.decideBrandReview(r.id, decision, note);
      const what = r.number || (r.kind === 'INVOICE' ? 'Invoice' : 'Receipt');
      setNotice(
        res.status === 'CONFIRMED'
          ? `${what}: brand changed to ${res.brand} (audited; revert it under Applied runs if needed).`
          : res.status === 'REJECTED'
            ? `${what}: kept as ${res.brand ?? 'Unattributed'}. The change will not be proposed again.`
            : `${what}: it already carries ${res.brand}; nothing to change.`,
      );
      setNotes((n) => ({ ...n, [r.id]: '' }));
      onDecided?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Decision failed');
    } finally {
      setBusy(null);
      await load();
    }
  };

  if (pending.length === 0 && decided.length === 0 && !error) return null;

  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50/60 p-3 space-y-3" data-testid="brand-review-queue">
      <div className="flex items-center gap-2">
        <ClipboardCheck className="w-4 h-4 text-amber-700" />
        <h4 className="text-sm font-bold text-amber-900">
          Brand changes awaiting review ({pending.length})
        </h4>
      </div>
      <p className="text-xs text-amber-900">
        {compact
          ? 'These records already have a brand, and a rule suggests a different one. Nothing changes until an Admin or Super Admin confirms it.'
          : 'These records already carry a brand, and a rule based only on the customer\'s Tally ledger suggests a different one. Re-attribution and the Tally sync never apply these on their own: confirm to change the brand of that one record (audited and revertible), or reject to keep it (the change is not proposed again). Every decision is recorded with who made it, when, and the note.'}
      </p>
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-800" data-testid="brand-review-notice">{notice}</div>}

      {pending.length === 0 && <p className="text-xs text-on-surface-variant">Nothing is waiting for a decision.</p>}
      {pending.map((r) => (
        <div key={r.id} className="rounded-lg border border-outline-variant bg-surface p-3 text-xs space-y-2" data-testid="brand-review-item">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div className="font-semibold text-sm">
              {r.kind === 'INVOICE' ? 'Invoice' : 'Receipt'} {r.number || ''}
              <span className="ml-2 font-normal text-on-surface-variant">{fmtDate(r.date)}</span>
            </div>
            <div className="font-semibold">{r.amount ? formatMoney(r.amount) : ''}</div>
          </div>
          <div className="text-sm" data-testid="brand-review-change">
            <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-semibold">{r.current_brand || 'Unattributed'}</span>
            <span className="mx-2">&rarr;</span>
            <span className="rounded bg-amber-200 px-1.5 py-0.5 font-semibold">{r.proposed_brand}</span>
            <span className="ml-2 text-on-surface-variant">proposed from {RULE_TEXT[r.rule] ?? r.rule}</span>
          </div>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1">
            <div><dt className="inline text-on-surface-variant">Customer: </dt><dd className="inline">{r.customer || '-'}</dd></div>
            <div><dt className="inline text-on-surface-variant">Tally ledger: </dt><dd className="inline">{r.ledger_name || '-'}</dd></div>
            <div><dt className="inline text-on-surface-variant">Tally group: </dt><dd className="inline">{r.ledger_group || '-'}</dd></div>
            <div><dt className="inline text-on-surface-variant">Agent&apos;s ledger brand: </dt><dd className="inline">{r.agent_ledger_brand || '-'}</dd></div>
            <div><dt className="inline text-on-surface-variant">Voucher type: </dt><dd className="inline">{r.voucher_type || '-'}</dd></div>
            {r.kind === 'INVOICE' && (
              <div>
                <dt className="inline text-on-surface-variant">Sales ledger in Tally: </dt>
                <dd className="inline">{r.sales_ledger == null ? 'not received from Tally yet' : r.sales_ledger || 'none on the voucher'}</dd>
              </div>
            )}
            <div><dt className="inline text-on-surface-variant">Brand now: </dt><dd className="inline">{r.brand_now || 'Unattributed'}</dd></div>
            <div><dt className="inline text-on-surface-variant">Raised: </dt><dd className="inline">{fmtTime(r.created_at)} ({r.origin === 'SYNC' ? 'Tally sync' : 're-attribution'})</dd></div>
          </dl>
          {canDecide ? (
            <div className="flex flex-wrap items-end gap-2 pt-1">
              <textarea
                aria-label={`Note for ${r.number || r.id}`}
                className="min-h-[2.25rem] flex-1 min-w-[14rem] rounded-lg border border-outline-variant bg-surface px-2 py-1 text-xs"
                placeholder="Note (required to reject), e.g. confirmed with the accountant"
                maxLength={500}
                value={notes[r.id] || ''}
                onChange={(e) => setNotes((n) => ({ ...n, [r.id]: e.target.value }))}
              />
              <Button size="sm" variant="primary" disabled={busy !== null} onClick={() => void decide(r, 'CONFIRM')}>
                <CheckCircle2 className="w-3.5 h-3.5 mr-1" /> Confirm {r.proposed_brand}
              </Button>
              <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void decide(r, 'REJECT')}>
                <XCircle className="w-3.5 h-3.5 mr-1" /> Reject, keep {r.current_brand || 'Unattributed'}
              </Button>
            </div>
          ) : (
            <p className="text-on-surface-variant">An Admin or Super Admin decides this.</p>
          )}
        </div>
      ))}

      {decided.length > 0 && (
        <div className="space-y-1">
          <button type="button" className="text-xs font-semibold text-primary underline" onClick={() => setShowHistory((v) => !v)}>
            {showHistory ? 'Hide' : 'Show'} decision history ({decided.length})
          </button>
          {showHistory && (
            <table className="w-full text-xs" data-testid="brand-review-history">
              <thead className="text-left text-[10px] uppercase text-on-surface-variant">
                <tr><th className="py-1">Record</th><th>Change</th><th>Decision</th><th>By</th><th>When</th><th>Note</th></tr>
              </thead>
              <tbody className="divide-y divide-surface-container-highest">
                {decided.map((r) => (
                  <tr key={r.id}>
                    <td className="py-1">{r.number || r.record_id.slice(0, 8)}</td>
                    <td>{r.current_brand || 'Unattributed'} &rarr; {r.proposed_brand}</td>
                    <td className="font-semibold">{STATUS_TEXT[r.status] ?? r.status}</td>
                    <td>{r.decided_by || '-'}{r.decided_by_role ? ` (${r.decided_by_role})` : ''}</td>
                    <td>{fmtTime(r.decided_at)}</td>
                    <td className="text-on-surface-variant">{r.decision_note || ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}

export default BrandReviewQueue;
