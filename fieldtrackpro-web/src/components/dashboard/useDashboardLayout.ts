import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiClient } from '../../api/client';
import { DashRole, DashboardLayout, defaultLayout, mergeLayout } from './registry';

/**
 * The signed-in user's dashboard layout: loads the saved one (per user, on the server), keeps a working copy while
 * customising, and saves / cancels / resets it. Until the saved layout arrives the default is used.
 */
export function useDashboardLayout(role: DashRole | null) {
  const [saved, setSaved] = useState<Partial<DashboardLayout> | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [draft, setDraft] = useState<DashboardLayout | null>(null);   // non-null = customising
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    apiClient.getDashboardPreferences()
      .then((r) => { if (live) setSaved(r?.layout ?? null); })
      .catch(() => { if (live) setSaved(null); })
      .finally(() => { if (live) setLoaded(true); });
    return () => { live = false; };
  }, []);

  const layout = useMemo(() => (role ? mergeLayout(role, saved) : null), [role, saved]);
  const current = draft ?? layout;

  const start = useCallback(() => { if (layout) setDraft(layout); setError(null); }, [layout]);
  const cancel = useCallback(() => { setDraft(null); setError(null); }, []);
  const save = useCallback(async () => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      const r = await apiClient.saveDashboardPreferences(draft);
      setSaved(r.layout);
      setDraft(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save your dashboard');
    } finally {
      setBusy(false);
    }
  }, [draft]);
  const reset = useCallback(async () => {
    if (!role) return;
    setBusy(true);
    setError(null);
    try {
      await apiClient.resetDashboardPreferences();
      setSaved(null);
      setDraft(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not reset your dashboard');
    } finally {
      setBusy(false);
    }
  }, [role]);
  const isCustomised = useMemo(() => {
    if (!role || !layout) return false;
    return JSON.stringify(layout) !== JSON.stringify(defaultLayout(role));
  }, [role, layout]);

  return { layout: current, loaded, editing: draft !== null, draft, setDraft, start, cancel, save, reset, busy, error, isCustomised };
}
