import React from 'react';
import { ArrowDown, ArrowUp, ChevronRight, Eye, EyeOff, LucideIcon, RotateCcw, Save, Settings2, X } from 'lucide-react';
import type { DashRole, DashboardLayout, LayoutItem } from './registry';
import { move, widget } from './registry';
import type { Tone } from './tallyState';
import type { AttentionItem } from '../../context/AttentionContext';

const TONE: Record<string, string> = {
  primary: 'bg-primary/10 text-primary',
  emerald: 'bg-emerald-500/10 text-emerald-700',
  amber: 'bg-amber-500/15 text-amber-700',
  rose: 'bg-rose-500/10 text-rose-700',
  slate: 'bg-surface-container-high text-on-surface-variant',
};

/** A headline number. The value element keeps the `font-headline-lg` hook the tests read. */
export const KpiTile: React.FC<{
  title: string; value: React.ReactNode; hint?: React.ReactNode; icon: LucideIcon; tone?: keyof typeof TONE;
  onClick?: () => void; testId?: string; footer?: React.ReactNode;
}> = ({ title, value, hint, icon: Icon, tone = 'primary', onClick, testId, footer }) => (
  <div
    data-testid={testId}
    onClick={onClick}
    role={onClick ? 'button' : undefined}
    tabIndex={onClick ? 0 : undefined}
    onKeyDown={onClick ? (e) => { if (e.key === 'Enter') onClick(); } : undefined}
    className={`rounded-xl border border-outline-variant/60 bg-surface p-4 shadow-sm transition-all min-w-0 ${onClick ? 'cursor-pointer hover:-translate-y-0.5 hover:shadow-md' : ''}`}
  >
    <div className="flex items-center justify-between gap-2">
      <span className="truncate text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant">{title}</span>
      <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${TONE[tone]}`}><Icon className="h-4 w-4" /></span>
    </div>
    <div className="mt-2 font-headline-lg text-2xl font-bold tracking-tight text-on-surface tabular-nums break-words leading-tight">{value}</div>
    {hint && <div className="mt-1 text-xs text-on-surface-variant">{hint}</div>}
    {footer}
  </div>
);

/** A dashboard section: heading, one-line description, optional actions. */
export const DashSection: React.FC<{
  id: string; title: string; subtitle?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string;
}> = ({ id, title, subtitle, actions, children, className = '' }) => (
  <section data-testid={`section-${id}`} className={`rounded-2xl border border-outline-variant/60 bg-surface p-5 shadow-sm ${className}`}>
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-base font-bold text-on-surface">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-on-surface-variant">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
    {children}
  </section>
);

const ATTN: Record<Tone, string> = {
  ok: 'border-emerald-200 bg-emerald-50/70 text-emerald-900',
  warn: 'border-amber-300 bg-amber-50 text-amber-950',
  bad: 'border-rose-300 bg-rose-50 text-rose-950',
  none: 'border-outline-variant bg-surface-container-low text-on-surface',
};
const DOT: Record<Tone, string> = { ok: 'bg-emerald-500', warn: 'bg-amber-500', bad: 'bg-rose-500', none: 'bg-slate-400' };

/**
 * "Needs attention" items, shown in the notifications bell (header) - not on the dashboard itself.
 * Each item has its button (onAction) and, when dismissible, "Remind me later" (onDismiss).
 */
export const AttentionList: React.FC<{
  items: AttentionItem[]; onAction: (i: AttentionItem) => void; onDismiss: (i: AttentionItem) => void;
}> = ({ items, onAction, onDismiss }) => {
  if (!items.length) return null;
  return (
    <div className="space-y-2 p-3" data-testid="attention-strip" aria-label="Needs attention">
      {items.map((i) => (
        <div key={i.id} data-testid={`attention-${i.id}`} className={`rounded-xl border px-3 py-2.5 ${ATTN[i.tone]}`}>
          <div className="flex min-w-0 items-start gap-2">
            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${DOT[i.tone]} ${i.tone === 'ok' ? '' : 'animate-pulse'}`} />
            <div className="min-w-0 flex-1">
              <div className="text-xs font-semibold">{i.title}</div>
              {i.detail && <div className="mt-0.5 text-[11px] opacity-80">{i.detail}</div>}
              <div className="mt-1.5 flex flex-wrap items-center gap-3">
                {i.action && (
                  <button type="button" onClick={() => onAction(i)} aria-label={i.action.ariaLabel}
                          className="inline-flex items-center gap-1 rounded-lg border border-current/20 bg-white/60 px-2 py-0.5 text-[11px] font-semibold hover:bg-white">
                    {i.action.label} <ChevronRight className="h-3 w-3" />
                  </button>
                )}
                {i.dismissible && (
                  <button type="button" onClick={() => onDismiss(i)} aria-label={`Remind me later: ${i.title}`}
                          className="text-[11px] underline opacity-70 hover:opacity-100">Remind me later</button>
                )}
              </div>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
};

/** Edit mode: show / hide and reorder KPI cards and sections; Save, Cancel, Reset to default. */
export const CustomisePanel: React.FC<{
  role: DashRole; draft: DashboardLayout; onChange: (l: DashboardLayout) => void;
  onSave: () => void; onCancel: () => void; onReset: () => void; busy: boolean; error: string | null;
}> = ({ draft, onChange, onSave, onCancel, onReset, busy, error }) => {
  const list = (key: 'kpis' | 'sections', label: string) => {
    const items = draft[key];
    const set = (next: LayoutItem[]) => onChange({ ...draft, [key]: next });
    return (
      <div>
        <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-on-surface-variant">{label}</div>
        <ul className="space-y-1.5" data-testid={`customise-${key}`}>
          {items.map((it, i) => {
            const w = widget(it.id);
            if (!w) return null;
            return (
              <li key={it.id} className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 ${it.visible ? 'border-outline-variant bg-surface' : 'border-dashed border-outline-variant bg-surface-container-low opacity-70'}`}>
                <label className="flex min-w-0 cursor-pointer items-center gap-2.5">
                  <input type="checkbox" checked={it.visible} aria-label={`Show ${w.title}`}
                         onChange={(e) => set(items.map((x) => (x.id === it.id ? { ...x, visible: e.target.checked } : x)))} />
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold text-on-surface">{w.title}</span>
                    <span className="block truncate text-[11px] text-on-surface-variant">{w.description}</span>
                  </span>
                </label>
                <span className="flex shrink-0 items-center gap-1">
                  {it.visible ? <Eye className="h-3.5 w-3.5 text-on-surface-variant" /> : <EyeOff className="h-3.5 w-3.5 text-on-surface-variant" />}
                  <button type="button" aria-label={`Move ${w.title} up`} disabled={i === 0} onClick={() => set(move(items, i, -1))}
                          className="rounded p-1 hover:bg-surface-container-high disabled:opacity-30"><ArrowUp className="h-3.5 w-3.5" /></button>
                  <button type="button" aria-label={`Move ${w.title} down`} disabled={i === items.length - 1} onClick={() => set(move(items, i, 1))}
                          className="rounded p-1 hover:bg-surface-container-high disabled:opacity-30"><ArrowDown className="h-3.5 w-3.5" /></button>
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    );
  };
  return (
    <div className="rounded-2xl border-2 border-primary/40 bg-primary/5 p-5" data-testid="customise-panel">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Settings2 className="h-5 w-5 text-primary" />
          <div>
            <h2 className="text-base font-bold text-on-surface">Customise your dashboard</h2>
            <p className="text-xs text-on-surface-variant">Tick what you want to see and use the arrows to change the order. Only you see this layout. Important alerts always stay at the top.</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={onReset} disabled={busy}
                  className="inline-flex items-center gap-1 rounded-lg border border-outline-variant px-3 py-1.5 text-xs font-semibold hover:bg-surface-container-low disabled:opacity-50">
            <RotateCcw className="h-3.5 w-3.5" /> Reset to default
          </button>
          <button type="button" onClick={onCancel} disabled={busy}
                  className="inline-flex items-center gap-1 rounded-lg border border-outline-variant px-3 py-1.5 text-xs font-semibold hover:bg-surface-container-low disabled:opacity-50">
            <X className="h-3.5 w-3.5" /> Cancel
          </button>
          <button type="button" onClick={onSave} disabled={busy}
                  className="inline-flex items-center gap-1 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-on-primary hover:opacity-90 disabled:opacity-50">
            <Save className="h-3.5 w-3.5" /> Save layout
          </button>
        </div>
      </div>
      {error && <p className="mb-3 text-xs text-error" role="alert">{error}</p>}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {list('kpis', 'Headline cards')}
        {list('sections', 'Sections')}
      </div>
    </div>
  );
};
