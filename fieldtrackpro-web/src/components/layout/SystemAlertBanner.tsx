import React, { useEffect, useState } from 'react';
import { AlertOctagon, AlertTriangle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiClient } from '../../api/client';
import type { SystemAlert } from '../../types';

/** Admins only: one line above every page while monitoring alerts are open (critical in red, warnings in amber). */
export const SystemAlertBanner: React.FC<{ pollMs?: number }> = ({ pollMs = 120_000 }) => {
  const [alerts, setAlerts] = useState<SystemAlert[]>([]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const data = await apiClient.getSystemAlerts('active', 50);
        if (!cancelled) setAlerts(data);
      } catch {
        // Non-blocking: the System Health page shows errors.
      }
    };
    void load();
    const t = setInterval(load, pollMs);
    return () => {
      cancelled = true;
      clearInterval(t);
    };
  }, [pollMs]);

  const open = alerts.filter((a) => a.status === 'OPEN');
  if (open.length === 0) return null;
  const critical = open.filter((a) => a.severity === 'CRITICAL');
  const isCritical = critical.length > 0;
  const lead = (isCritical ? critical : open)[0];
  return (
    <div
      role="alert"
      data-testid="system-alert-banner"
      className={`mb-space-4 flex items-center justify-between gap-3 rounded-lg border px-4 py-2 text-sm ${
        isCritical ? 'border-rose-300 bg-rose-50 text-rose-900' : 'border-amber-300 bg-amber-50 text-amber-900'
      }`}
    >
      <span className="flex items-center gap-2 min-w-0">
        {isCritical ? <AlertOctagon className="w-4 h-4 shrink-0" /> : <AlertTriangle className="w-4 h-4 shrink-0" />}
        <span className="truncate">
          <span className="font-semibold">
            {critical.length > 0 ? `${critical.length} critical` : ''}
            {critical.length > 0 && open.length > critical.length ? ', ' : ''}
            {open.length > critical.length ? `${open.length - critical.length} warning` : ''}
            :
          </span>{' '}
          {lead.title}
        </span>
      </span>
      <Link to="/system-health" className="whitespace-nowrap font-semibold underline">View</Link>
    </div>
  );
};
