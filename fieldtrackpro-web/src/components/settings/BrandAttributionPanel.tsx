import { useCallback, useEffect, useState } from 'react';
import { GitBranch, Play, RotateCcw, Search } from 'lucide-react';
import { apiClient } from '../../api/client';
import type {
  BrandAttributionRule,
  BrandReattributionResult,
  BrandReattributionRun,
} from '../../types';
import { Card } from '../ui/Card';
import { Button } from '../ui/Button';
import { ErrorBanner } from '../ui/ErrorBanner';
import { formatMoney as formatCurrency } from '../../utils/money';
import { BrandReviewQueue } from './BrandReviewQueue';

interface Props {
  /** Active master brands the admin may map to. */
  brandNames: string[];
  canEdit: boolean;
}

/**
 * Release 3.5: how Tally records get their brand, and the safe (dry-run first, audited, reversible) re-labelling of
 * history after a rule changes. Only brand labels change - never an amount, date or invoice.
 */
export function BrandAttributionPanel({ brandNames, canEdit }: Props) {
  const [rules, setRules] = useState<BrandAttributionRule[]>([]);
  const [runs, setRuns] = useState<BrandReattributionRun[]>([]);
  const [unattributed, setUnattributed] = useState<Array<{ ledger_group: string | null; invoices: number; amount: string }>>([]);
  const [preview, setPreview] = useState<BrandReattributionResult | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reviewKey, setReviewKey] = useState(0);
  const [draft, setDraft] = useState<{ match_type: 'VOUCHER_TYPE' | 'LEDGER_GROUP'; pattern: string; brand: string }>({
    match_type: 'LEDGER_GROUP', pattern: '', brand: '',
  });

  const load = useCallback(async () => {
    try {
      const [r, rn, u] = await Promise.all([
        apiClient.getBrandAttributionRules(),
        apiClient.getBrandReattributionRuns(),
        apiClient.getUnattributedBrandGroups(),
      ]);
      setRules(r);
      setRuns(rn);
      setUnattributed(u);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load brand attribution');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Request failed');
    } finally {
      setBusy(null);
    }
  };

  const runPreview = () => act('preview', async () => setPreview(await apiClient.previewBrandReattribution()));
  const runApply = () =>
    act('apply', async () => {
      const res = await apiClient.applyBrandReattribution();
      setPreview(null);
      const held = (res.review_invoices ?? 0) + (res.review_receipts ?? 0);
      setNotice(
        (res.run_id
          ? `Re-attribution applied: ${res.invoices} invoices and ${res.receipts} receipts re-labelled (run ${res.run_id.slice(0, 8)}).`
          : 'Nothing was re-labelled.') +
          (held ? ` ${held} brand change${held === 1 ? '' : 's'} held for review below (not applied).` : ''),
      );
      setReviewKey((k) => k + 1);
      await load();
    });
  const revert = (runId: string) =>
    act(`revert-${runId}`, async () => {
      const res = await apiClient.revertBrandReattributionRun(runId);
      setNotice(`Run reverted: ${res.reverted} changes undone${res.conflicts ? `, ${res.conflicts} skipped (changed since)` : ''}.`);
      await load();
    });
  const toggleRule = (r: BrandAttributionRule) =>
    act(`rule-${r.id}`, async () => {
      await apiClient.updateBrandAttributionRule(r.id, { is_active: !r.is_active });
      await load();
    });
  const addRule = () =>
    act('add', async () => {
      await apiClient.createBrandAttributionRule({ ...draft, is_active: true });
      setDraft({ ...draft, pattern: '' });
      setNotice('Rule added. Run a preview, then apply, to re-label existing records.');
      await load();
    });

  return (
    <Card variant="flat" className="space-y-4" data-testid="brand-attribution-panel">
      <div className="flex items-center gap-2">
        <GitBranch className="w-4 h-4 text-primary" />
        <h4 className="font-headline-sm text-sm font-bold text-primary">Brand attribution of Tally records</h4>
      </div>
      <p className="text-xs text-on-surface-variant">
        Order used for every invoice and receipt: Tally company (SGRG Technologies = RR) &rarr; voucher type rule
        (e.g. &quot;RR Sales&quot;) &rarr; brand set on the ledger in Outlet Mapping &rarr; confirmed ledger-group rule &rarr;
        the Tally agent&apos;s ledger brand &rarr; a brand named in the ledger group (&quot;Dharmendra (RR)&quot;). Anything else
        stays <strong>Unattributed</strong> until the client confirms it. Only the brand label changes; amounts never do.
      </p>
      <BrandReviewQueue key={reviewKey} />
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</div>}

      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="text-left text-on-surface-variant uppercase text-[10px] tracking-wider">
            <tr><th className="py-1.5">Type</th><th>Pattern</th><th>Brand</th><th>Status</th><th>Note</th><th /></tr>
          </thead>
          <tbody className="divide-y divide-surface-container-highest">
            {rules.map((r) => (
              <tr key={r.id}>
                <td className="py-1.5">{r.match_type === 'VOUCHER_TYPE' ? 'Voucher type' : 'Ledger group'}</td>
                <td className="font-mono">{r.pattern}</td>
                <td className="font-semibold">{r.brand}</td>
                <td>{r.is_active ? <span className="text-emerald-700 font-semibold">Active</span> : <span className="text-on-surface-variant">Inactive</span>}</td>
                <td className="text-on-surface-variant">{r.note || ''}</td>
                <td className="text-right">
                  {canEdit && (
                    <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => toggleRule(r)}>
                      {r.is_active ? 'Deactivate' : 'Activate'}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {canEdit && (
        <div className="flex flex-wrap items-end gap-2">
          <select
            aria-label="Rule type"
            className="h-8 rounded-lg border border-outline-variant bg-surface px-2 text-xs"
            value={draft.match_type}
            onChange={(e) => setDraft({ ...draft, match_type: e.target.value as 'VOUCHER_TYPE' | 'LEDGER_GROUP' })}
          >
            <option value="LEDGER_GROUP">Ledger group</option>
            <option value="VOUCHER_TYPE">Voucher type</option>
          </select>
          <input
            aria-label="Pattern"
            className="h-8 rounded-lg border border-outline-variant bg-surface px-2 text-xs w-56"
            placeholder="Exact Tally name, e.g. Sandeep Jha"
            value={draft.pattern}
            onChange={(e) => setDraft({ ...draft, pattern: e.target.value })}
          />
          <select
            aria-label="Brand"
            className="h-8 rounded-lg border border-outline-variant bg-surface px-2 text-xs"
            value={draft.brand}
            onChange={(e) => setDraft({ ...draft, brand: e.target.value })}
          >
            <option value="">Brand...</option>
            {brandNames.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
          <Button size="sm" variant="secondary" disabled={!draft.pattern.trim() || !draft.brand || busy !== null} onClick={addRule}>
            Add rule
          </Button>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-surface-container-highest pt-3">
        <Button size="sm" variant="outline" disabled={busy !== null} onClick={runPreview}>
          <Search className="w-3.5 h-3.5 mr-1" /> Preview re-attribution
        </Button>
        {canEdit && preview && (preview.invoices > 0 || preview.receipts > 0 || (preview.review?.length ?? 0) > 0) && (
          <Button size="sm" variant="primary" disabled={busy !== null} onClick={runApply}>
            <Play className="w-3.5 h-3.5 mr-1" /> Apply ({preview.invoices} invoices, {preview.receipts} receipts)
            {(preview.review?.length ?? 0) > 0 ? ` + hold ${preview.review!.length} for review` : ''}
          </Button>
        )}
      </div>
      {preview && (
        <div className="rounded-lg border border-outline-variant p-3 text-xs space-y-2" data-testid="reattribution-preview">
          {preview.by_change.length === 0 && !(preview.review?.length) ? (
            <p>Nothing to change: every record already follows the current rules.</p>
          ) : preview.by_change.length === 0 ? (
            <p>Nothing is re-labelled automatically.</p>
          ) : (
            <table className="w-full">
              <thead className="text-left text-[10px] uppercase text-on-surface-variant">
                <tr><th>Record</th><th>From</th><th>To</th><th>Rule</th><th className="text-right">Rows</th><th className="text-right">Amount</th></tr>
              </thead>
              <tbody>
                {preview.by_change.map((c, i) => (
                  <tr key={i}>
                    <td>{c.kind === 'INVOICE' ? 'Invoices' : 'Receipts'}</td>
                    <td>{c.from}</td>
                    <td className="font-semibold">{c.to}</td>
                    <td>{c.rule}</td>
                    <td className="text-right">{c.rows}</td>
                    <td className="text-right">{formatCurrency(c.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {(preview.review?.length ?? 0) > 0 && (
            <div className="rounded border border-amber-300 bg-amber-50/60 p-2 space-y-1" data-testid="reattribution-held">
              <p className="font-semibold text-amber-900">
                Held for admin review - NOT applied by this run ({preview.review!.length})
              </p>
              <p className="text-amber-900">
                These records already carry a brand; the new one comes only from the customer&apos;s Tally ledger. Apply
                lists them under &quot;Brand changes awaiting review&quot; for an Admin or Super Admin to confirm or reject.
              </p>
              <table className="w-full">
                <thead className="text-left text-[10px] uppercase text-on-surface-variant">
                  <tr><th>Record</th><th>Date</th><th>Tally ledger / group</th><th>From</th><th>To</th><th>Rule</th><th className="text-right">Amount</th></tr>
                </thead>
                <tbody>
                  {preview.review!.map((c) => (
                    <tr key={c.id}>
                      <td className="font-mono">{c.number || (c.kind === 'INVOICE' ? 'Invoice' : 'Receipt')}</td>
                      <td>{c.date ? new Date(c.date).toLocaleDateString('en-IN') : ''}</td>
                      <td>{c.ledger_name || '-'}{c.ledger_group ? ` / ${c.ledger_group}` : ''}</td>
                      <td>{c.from}</td>
                      <td className="font-semibold">{c.to}</td>
                      <td>{c.rule}</td>
                      <td className="text-right">{formatCurrency(c.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {(preview.rejected_kept ?? 0) > 0 && (
            <p className="text-on-surface-variant">{preview.rejected_kept} change(s) an admin already rejected are kept as they are.</p>
          )}
        </div>
      )}

      {runs.length > 0 && (
        <div className="space-y-1">
          <p className="text-[10px] uppercase tracking-wider text-on-surface-variant font-semibold">Applied runs</p>
          {runs.map((r) => (
            <div key={r.run_id} className="flex items-center justify-between text-xs">
              <span>
                {r.created_at ? new Date(r.created_at).toLocaleString('en-IN') : ''} · {r.changes} changes
                {r.reverted ? ` · reverted ${r.reverted}` : ''}
              </span>
              {canEdit && r.reverted < r.changes && (
                <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => revert(r.run_id)}>
                  <RotateCcw className="w-3.5 h-3.5 mr-1" /> Revert
                </Button>
              )}
            </div>
          ))}
        </div>
      )}

      {unattributed.length > 0 && (
        <div className="space-y-1" data-testid="unattributed-groups">
          <p className="text-[10px] uppercase tracking-wider text-on-surface-variant font-semibold">
            Still unattributed - awaiting client confirmation (nothing is assigned automatically)
          </p>
          <table className="w-full text-xs">
            <tbody>
              {unattributed.slice(0, 12).map((u, i) => (
                <tr key={i}>
                  <td>{u.ledger_group || '(no ledger group)'}</td>
                  <td className="text-right">{u.invoices} invoices</td>
                  <td className="text-right">{formatCurrency(u.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export default BrandAttributionPanel;
