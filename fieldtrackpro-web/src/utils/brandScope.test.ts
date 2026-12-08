import { describe, expect, it } from 'vitest';
import { applicableFilters, buildReportRequest, describeAppliedFilters, emptyReportFilters } from './reportFilters';
import { SHOW_DISCONTINUED_BRANDS, brandOptions, brandScopeNote, includeInactiveFromSearch, writeBrandScopeToSearch } from './biFilters';

const lookups = { zones: [], areas: [], employees: [] };

describe('3.5 brand scope (shared by Dashboard and Reports)', () => {
  it('every money tab takes the scope; the default sends nothing (= active brands only)', () => {
    for (const tab of ['financial_bi', 'collections_workbench', 'outstanding', 'outlets', 'monthly'] as const) {
      expect(applicableFilters(tab)).toContain('brandScope');
      expect(buildReportRequest(tab, emptyReportFilters).params.include_inactive_brands).toBeUndefined();
      expect(buildReportRequest(tab, { ...emptyReportFilters, includeInactiveBrands: true }).params.include_inactive_brands).toBe('true');
    }
    // visit / staff reports have no brand dimension
    expect(applicableFilters('visits')).not.toContain('brandScope');
    expect(buildReportRequest('visits', { ...emptyReportFilters, includeInactiveBrands: true }).params.include_inactive_brands).toBeUndefined();
  });

  it('the same params drive the export and the applied-filters strip', () => {
    const req = buildReportRequest('outstanding', { ...emptyReportFilters, includeInactiveBrands: true });
    expect(describeAppliedFilters(req, lookups)).toContainEqual({ label: 'Brands', value: 'Including discontinued (history)' });
    expect(describeAppliedFilters(buildReportRequest('outstanding', emptyReportFilters), lookups)).toEqual([]);
  });

  it('URL round trip and plain-language note', () => {
    const sp = writeBrandScopeToSearch(new URLSearchParams('tab=outstanding'), true);
    expect(sp.toString()).toBe('tab=outstanding&brands=all');
    // Release 3.5 default: discontinued brands are shown nowhere - ?brands=all is ignored and no note names them.
    expect(SHOW_DISCONTINUED_BRANDS).toBe(false);
    expect(includeInactiveFromSearch(sp)).toBe(false);
    expect(includeInactiveFromSearch(writeBrandScopeToSearch(sp, false))).toBe(false);
    expect(brandScopeNote(false, ['Oppo', 'Philips'])).toBe('');
    expect(brandScopeNote(true, ['Oppo'])).toBe('');
  });

  it('discontinued brands are labelled in the brand filter', () => {
    const opts = brandOptions([
      { name: 'RR', records: 76, unattributed: false, active: true },
      { name: 'Oppo', records: 9000, unattributed: false, active: false },
    ]);
    expect(opts.map((o) => o.label)).toEqual(['RR', 'Oppo (discontinued)']);
  });
});
