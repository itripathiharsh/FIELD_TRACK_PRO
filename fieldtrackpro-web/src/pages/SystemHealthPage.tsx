import React, { useCallback, useEffect, useState } from 'react';
import { AlertOctagon, AlertTriangle, CheckCircle2, HelpCircle, RefreshCw, BellOff } from 'lucide-react';
import { PageHeader } from '../components/ui/PageHeader';
import { Button } from '../components/ui/Button';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { apiClient } from '../api/client';
import { formatIstDateTime } from '../utils/date';
import type { CheckStatus, MonitoringCheck, MonitoringStatus, SystemAlert } from '../types';

const CATEGORY_LABELS: Record<string, string> = {
  backend: 'Backend API',
  database: 'Database',
  tally: 'Tally agent',
  backup: 'Nightly backup',
  disk: 'Disk',
  uploads: 'Photo uploads',
  visits: 'Visits & workdays',
  monitoring: 'Monitoring',
};

const statusStyle: Record<CheckStatus, string> = {
  CRITICAL: 'border-rose-300 bg-rose-50 text-rose-900',
  WARNING: 'border-amber-300 bg-amber-50 text-amber-900',
  OK: 'border-emerald-200 bg-emerald-50 text-emerald-900',
  UNKNOWN: 'border-outline-variant bg-surface-container-low text-on-surface-variant',
};

const StatusIcon: React.FC<{ status: CheckStatus }> = ({ status }) => {
  if (status === 'CRITICAL') return <AlertOctagon className="w-4 h-4 text-rose-600 shrink-0" aria-label="Critical" />;
  if (status === 'WARNING') return <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" aria-label="Warning" />;
  if (status === 'OK') return <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" aria-label="OK" />;
  return <HelpCircle className="w-4 h-4 text-on-surface-variant shrink-0" aria-label="Unknown" />;
};

const AlertCard: React.FC<{ alert: SystemAlert; onAck?: (id: string) => void; busy?: boolean }> = ({ alert, onAck, busy }) => {
  const critical = alert.severity === 'CRITICAL';
  return (
    <li
      data-testid={`alert-${alert.alert_key}`}
      className={`rounded-lg border p-4 ${alert.status === 'RESOLVED' ? statusStyle.UNKNOWN : critical ? statusStyle.CRITICAL : statusStyle.WARNING}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2 min-w-0">
          <StatusIcon status={alert.status === 'RESOLVED' ? 'OK' : alert.severity} />
          <div className="min-w-0">
            <p className="font-semibold text-sm">
              <span className={`mr-2 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${critical ? 'bg-rose-600 text-white' : 'bg-amber-500 text-white'}`}>
                {alert.severity === 'CRITICAL' ? 'Critical' : 'Warning'}
              </span>
              {alert.title}
            </p>
            <p className="mt-1 text-sm whitespace-pre-line">{alert.message}</p>
            {alert.action && alert.status !== 'RESOLVED' && (
              <p className="mt-2 text-xs"><span className="font-semibold">What to do: </span>{alert.action}</p>
            )}
            <p className="mt-2 text-[11px] opacity-80">
              First seen {formatIstDateTime(alert.first_seen_at)} · last seen {formatIstDateTime(alert.last_seen_at)}
              {alert.occurrences > 1 ? ` · seen in ${alert.occurrences} checks` : ''}
              {alert.status === 'ACKNOWLEDGED' && alert.acknowledged_at ? ` · acknowledged ${formatIstDateTime(alert.acknowledged_at)}` : ''}
              {alert.resolved_at ? ` · resolved ${formatIstDateTime(alert.resolved_at)}` : ''}
            </p>
          </div>
        </div>
        {alert.status === 'OPEN' && onAck && (
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onAck(alert.id)}>
            Acknowledge
          </Button>
        )}
        {alert.status === 'ACKNOWLEDGED' && <span className="text-[11px] font-semibold whitespace-nowrap">Acknowledged</span>}
      </div>
    </li>
  );
};

export const SystemHealthPage: React.FC = () => {
  const [status, setStatus] = useState<MonitoringStatus | null>(null);
  const [active, setActive] = useState<SystemAlert[]>([]);
  const [resolved, setResolved] = useState<SystemAlert[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [ackBusy, setAckBusy] = useState<string | null>(null);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    setError(null);
    try {
      const [st, act, res] = await Promise.all([
        apiClient.getMonitoringStatus(refresh),
        apiClient.getSystemAlerts('active'),
        apiClient.getSystemAlerts('resolved', 20),
      ]);
      setStatus(st);
      setActive(act);
      setResolved(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the system status.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  const acknowledge = async (id: string) => {
    setAckBusy(id);
    try {
      const updated = await apiClient.acknowledgeSystemAlert(id);
      setActive((prev) => prev.map((a) => (a.id === id ? updated : a)));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not acknowledge the alert.');
    } finally {
      setAckBusy(null);
    }
  };

  const critical = active.filter((a) => a.severity === 'CRITICAL');
  const warnings = active.filter((a) => a.severity !== 'CRITICAL');
  const checksByCategory = (status?.checks ?? []).reduce<Record<string, MonitoringCheck[]>>((acc, c) => {
    (acc[c.category] ||= []).push(c);
    return acc;
  }, {});
  const pushOff = status?.push_notifications?.startsWith('NOT_CONFIGURED');

  return (
    <div>
      <PageHeader
        title="System Health"
        subtitle="Backend, database, Tally agent, backups, disk, photo uploads and stale visits. Checked every 5 minutes."
        actions={
          <Button variant="outline" onClick={() => void load(true)} disabled={loading}>
            <RefreshCw className={`w-4 h-4 mr-2 ${loading ? 'animate-spin' : ''}`} /> Check now
          </Button>
        }
      />
      {error && <ErrorBanner message={error} />}

      {status && (
        <div
          data-testid="overall-status"
          className={`mb-space-4 rounded-lg border px-4 py-3 text-sm ${statusStyle[status.overall]}`}
        >
          <div className="flex items-center gap-2 font-semibold">
            <StatusIcon status={status.overall} />
            {status.overall === 'OK' ? 'All systems normal' : `${status.open_critical} critical, ${status.open_warning} warning`}
          </div>
          <p className="mt-1 text-xs opacity-80">Last check: {status.checked_at ? formatIstDateTime(status.checked_at) : 'not yet run'}</p>
        </div>
      )}

      {pushOff && (
        <div data-testid="push-not-configured" className="mb-space-4 flex items-start gap-2 rounded-lg border border-outline-variant bg-surface-container-low px-4 py-3 text-xs text-on-surface-variant">
          <BellOff className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            Phone push notifications are <span className="font-semibold">not configured</span> (no Firebase credentials on the server).
            Alerts appear here and in the notification bell only. An outage of the whole server cannot raise an alert here;
            it is reported once the server is back.
          </span>
        </div>
      )}

      <section className="mb-space-6">
        <h2 className="mb-2 text-sm font-bold uppercase tracking-wide text-rose-700">Critical ({critical.length})</h2>
        {critical.length === 0 ? (
          <p className="text-sm text-on-surface-variant">No critical alerts.</p>
        ) : (
          <ul className="space-y-3">{critical.map((a) => <AlertCard key={a.id} alert={a} onAck={acknowledge} busy={ackBusy === a.id} />)}</ul>
        )}
      </section>

      <section className="mb-space-6">
        <h2 className="mb-2 text-sm font-bold uppercase tracking-wide text-amber-700">Warnings ({warnings.length})</h2>
        {warnings.length === 0 ? (
          <p className="text-sm text-on-surface-variant">No warnings.</p>
        ) : (
          <ul className="space-y-3">{warnings.map((a) => <AlertCard key={a.id} alert={a} onAck={acknowledge} busy={ackBusy === a.id} />)}</ul>
        )}
      </section>

      <section className="mb-space-6">
        <h2 className="mb-2 text-sm font-bold uppercase tracking-wide text-on-surface-variant">Checks</h2>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {Object.entries(checksByCategory).map(([cat, checks]) => (
            <div key={cat} className="rounded-lg border border-outline-variant bg-surface p-3">
              <p className="mb-2 text-xs font-bold uppercase tracking-wide text-on-surface-variant">{CATEGORY_LABELS[cat] ?? cat}</p>
              <ul className="space-y-2">
                {checks.map((c) => (
                  <li key={c.key} data-testid={`check-${c.key}`} className={`rounded border px-2 py-1.5 text-xs ${statusStyle[c.status]}`}>
                    <div className="flex items-center gap-1.5 font-semibold"><StatusIcon status={c.status} />{c.title}</div>
                    <p className="mt-0.5">{c.message}</p>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      {resolved.length > 0 && (
        <details className="mb-space-6">
          <summary className="cursor-pointer text-sm font-bold uppercase tracking-wide text-on-surface-variant">
            Recently resolved ({resolved.length})
          </summary>
          <ul className="mt-3 space-y-2">{resolved.map((a) => <AlertCard key={a.id} alert={a} />)}</ul>
        </details>
      )}
    </div>
  );
};

export default SystemHealthPage;
