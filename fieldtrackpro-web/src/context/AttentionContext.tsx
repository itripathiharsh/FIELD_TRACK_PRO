import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useAuth } from './AuthContext';

/**
 * "Needs attention" items (monthly close, Tally connection, system health, collections awaiting Tally, approvals,
 * missed visits). The dashboard works them out from the data it loads and publishes them here; the notifications
 * bell in the header shows them on every page. They are not shown on the dashboard itself. The last list is kept for
 * the browser session (per user), so the bell has it after a reload on any page; the dashboard refreshes it.
 */
export type AttentionTone = 'ok' | 'warn' | 'bad' | 'none';

export interface AttentionItem {
  id: string;
  tone: AttentionTone;
  title: string;
  detail?: string;
  /** Where the item's button goes (router path + optional router state). */
  action?: { label: string; to: string; state?: unknown; ariaLabel?: string };
  /** Offer "Remind me later": hides the item for this browser session. */
  dismissible?: boolean;
}

interface AttentionValue {
  items: AttentionItem[];
  publish: (items: AttentionItem[]) => void;
  dismiss: (id: string) => void;
}

const DISMISSED_KEY = 'fieldtrack_attention_dismissed';
const ITEMS_KEY = 'fieldtrack_attention_items';
const AttentionContext = createContext<AttentionValue | null>(null);

/** "Remind me later" choices of THIS user only (another user signing in on the same tab starts clean). */
const readDismissed = (userId?: string): string[] => {
  try {
    const saved = JSON.parse(sessionStorage.getItem(DISMISSED_KEY) || 'null');
    return userId && saved?.user === userId && Array.isArray(saved.ids) ? saved.ids : [];
  } catch {
    return [];
  }
};

export const AttentionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user } = useAuth();
  const [all, setAll] = useState<AttentionItem[]>([]);
  const [dismissed, setDismissed] = useState<string[]>(() => readDismissed(user?.id));

  // Only this user's last list (a different or no user: nothing from the previous one may be shown).
  useEffect(() => {
    let kept: AttentionItem[] = [];
    try {
      const saved = JSON.parse(sessionStorage.getItem(ITEMS_KEY) || 'null');
      if (user?.id && saved?.user === user.id && Array.isArray(saved.items)) kept = saved.items;
    } catch {
      /* nothing kept */
    }
    setAll(kept);
    setDismissed(readDismissed(user?.id));
  }, [user?.id]);

  const publish = useCallback((items: AttentionItem[]) => {
    setAll(items);
    try {
      if (user?.id) sessionStorage.setItem(ITEMS_KEY, JSON.stringify({ user: user.id, items }));
    } catch {
      /* storage unavailable: kept until reload */
    }
  }, [user?.id]);
  const dismiss = useCallback((id: string) => {
    setDismissed((prev) => {
      const next = prev.includes(id) ? prev : [...prev, id];
      try {
        if (user?.id) sessionStorage.setItem(DISMISSED_KEY, JSON.stringify({ user: user.id, ids: next }));
      } catch {
        /* storage unavailable: dismissed until reload */
      }
      return next;
    });
  }, [user?.id]);

  const value = useMemo(
    () => ({ items: all.filter((i) => !(i.dismissible && dismissed.includes(i.id))), publish, dismiss }),
    [all, dismissed, publish, dismiss],
  );
  return <AttentionContext.Provider value={value}>{children}</AttentionContext.Provider>;
};

const NOOP: AttentionValue = { items: [], publish: () => undefined, dismiss: () => undefined };

/** Outside the provider (isolated component tests) this is an empty, inert store. */
export const useAttention = (): AttentionValue => useContext(AttentionContext) ?? NOOP;
