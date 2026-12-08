import { History } from 'lucide-react';
import { SHOW_DISCONTINUED_BRANDS } from '../../utils/biFilters';

interface Props {
  /** true = discontinued brands included (history view). */
  includeInactive: boolean;
  onChange: (next: boolean) => void;
  /** Discontinued brand names reported by the API (hidden in the active scope). */
  hiddenBrands?: string[];
  disabled?: boolean;
  disabledReason?: string;
}

/**
 * Release 3.5: the one switch between "active brands only" (default) and "include discontinued brands (history)".
 * Used by the Dashboard and every Reports & Collections tab, so the brand scope means the same thing everywhere.
 */
export function BrandScopeToggle({ includeInactive, onChange, hiddenBrands, disabled, disabledReason }: Props) {
  if (!SHOW_DISCONTINUED_BRANDS) return null; // discontinued brands are shown nowhere
  const hidden = (hiddenBrands || []).filter(Boolean);
  const title = disabled
    ? disabledReason
    : includeInactive
    ? 'Discontinued brands are included in every figure (history view).'
    : hidden.length
    ? `Hidden: ${hidden.join(', ')}`
    : 'Only active brands are shown.';
  return (
    <label
      className={`inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-xs font-semibold select-none ${
        disabled
          ? 'border-outline-variant text-on-surface-variant/60 cursor-not-allowed'
          : includeInactive
          ? 'border-amber-400 bg-amber-50 text-amber-900 cursor-pointer'
          : 'border-outline-variant bg-surface text-on-surface-variant hover:bg-surface-container cursor-pointer'
      }`}
      title={title}
      data-testid="brand-scope-toggle"
    >
      <input
        type="checkbox"
        className="h-3.5 w-3.5 accent-amber-600"
        checked={includeInactive}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        aria-label="Include discontinued brands (history)"
      />
      <History className="w-3.5 h-3.5" />
      <span>Include discontinued brands</span>
    </label>
  );
}

export default BrandScopeToggle;
