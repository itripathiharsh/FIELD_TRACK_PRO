/**
 * Release 3.5: the dashboard widget registry - ONE list of every KPI card and section, with the roles that may see it
 * and whether it is shown by default. Each user's saved layout (GET/PUT /dashboard/preferences) only stores
 * {id, visible} in order; it is merged with this registry, so a widget the user may not see is never shown, a
 * removed widget is ignored and a new widget appears with its default.
 *
 * The "Needs attention" strip (monthly close, Tally status, collections awaiting Tally, approvals) is NOT a widget:
 * critical financial and system warnings stay visible whatever the user hides.
 */
export type DashRole = 'ADMIN' | 'TEAM_LEADER' | 'FOS';
export type WidgetKind = 'kpi' | 'section';

export interface WidgetDef {
  id: string;
  kind: WidgetKind;
  title: string;
  description: string;
  roles: DashRole[];
  defaultVisible: boolean;
}

export const WIDGETS: WidgetDef[] = [
  // ---- KPI cards ----
  { id: 'sales', kind: 'kpi', title: 'Sales', description: 'Tally invoices for the selected period', roles: ['ADMIN'], defaultVisible: true },
  { id: 'collection', kind: 'kpi', title: 'Collected', description: 'Money received (Tally receipts + verified field collections)', roles: ['ADMIN'], defaultVisible: true },
  { id: 'outstanding', kind: 'kpi', title: 'Outstanding', description: 'Unpaid bills, as in Outstanding & Ageing', roles: ['ADMIN'], defaultVisible: true },
  { id: 'overdue90', kind: 'kpi', title: 'Over 90 days', description: 'Unpaid for more than 90 days', roles: ['ADMIN'], defaultVisible: true },
  { id: 'visits', kind: 'kpi', title: 'Visits', description: 'Visits in the selected period, completed and active', roles: ['ADMIN'], defaultVisible: true },
  { id: 'geo', kind: 'kpi', title: 'Geo compliance', description: 'Visits checked in at the outlet without a location flag', roles: ['ADMIN'], defaultVisible: true },
  { id: 'tally_split', kind: 'kpi', title: 'Posted vs awaiting Tally', description: 'Verified collections already in Tally vs still to be posted', roles: ['ADMIN'], defaultVisible: false },
  { id: 'field_team', kind: 'kpi', title: 'Field team', description: 'Field staff registered', roles: ['ADMIN'], defaultVisible: false },
  { id: 'outlets', kind: 'kpi', title: 'Outlets', description: 'Outlets in scope', roles: ['ADMIN'], defaultVisible: false },
  { id: 'my_visits', kind: 'kpi', title: 'My visits today', description: 'Visits planned for you today', roles: ['TEAM_LEADER', 'FOS'], defaultVisible: true },
  { id: 'my_completed', kind: 'kpi', title: 'Completed today', description: 'Visits you finished today', roles: ['TEAM_LEADER', 'FOS'], defaultVisible: true },
  { id: 'my_collection', kind: 'kpi', title: 'Collected today', description: 'Collections you recorded today', roles: ['TEAM_LEADER', 'FOS'], defaultVisible: true },
  { id: 'my_outlets', kind: 'kpi', title: 'My outlets', description: 'Outlets assigned to you', roles: ['TEAM_LEADER', 'FOS'], defaultVisible: true },

  // ---- sections ----
  { id: 'targets', kind: 'section', title: 'Target vs achievement', description: 'This month: targets and actual sales / collections from Tally', roles: ['ADMIN', 'TEAM_LEADER', 'FOS'], defaultVisible: true },
  { id: 'team_fos', kind: 'section', title: 'My team', description: 'Each of your field officers: target, actual and outlet planning', roles: ['TEAM_LEADER'], defaultVisible: true },
  { id: 'today_field', kind: 'section', title: 'Today in the field', description: 'Who started, visits and collections today, items to review', roles: ['ADMIN'], defaultVisible: true },
  { id: 'brands', kind: 'section', title: 'Brand performance', description: 'Sales, collected and outstanding per brand', roles: ['ADMIN'], defaultVisible: true },
  { id: 'ageing', kind: 'section', title: 'Outstanding by age', description: 'Unpaid money by age of the bill (click to filter)', roles: ['ADMIN'], defaultVisible: true },
  { id: 'top_fos', kind: 'section', title: 'Top field officers', description: 'Sales and outstanding of their outlets', roles: ['ADMIN'], defaultVisible: true },
  { id: 'exceptions', kind: 'section', title: 'Field exceptions to review', description: 'GPS, breakdown or closed-outlet reports from staff', roles: ['ADMIN'], defaultVisible: true },
  { id: 'recent_visits', kind: 'section', title: 'Recent visits', description: 'Latest visits and their check-in', roles: ['ADMIN', 'TEAM_LEADER', 'FOS'], defaultVisible: true },
  { id: 'my_outlet_targets', kind: 'section', title: 'My outlet targets', description: 'Your outlets: target vs actual this month', roles: ['FOS'], defaultVisible: true },
  { id: 'shortcuts', kind: 'section', title: 'Shortcuts', description: 'Quick links to frequent pages', roles: ['ADMIN', 'TEAM_LEADER', 'FOS'], defaultVisible: false },
];

export interface LayoutItem { id: string; visible: boolean }
export interface DashboardLayout { version: number; kpis: LayoutItem[]; sections: LayoutItem[] }

export function widgetsFor(role: DashRole, kind?: WidgetKind): WidgetDef[] {
  return WIDGETS.filter((w) => w.roles.includes(role) && (!kind || w.kind === kind));
}

export function defaultLayout(role: DashRole): DashboardLayout {
  const items = (kind: WidgetKind) => widgetsFor(role, kind).map((w) => ({ id: w.id, visible: w.defaultVisible }));
  return { version: 1, kpis: items('kpi'), sections: items('section') };
}

/** Saved order / visibility, restricted to what this role may see; widgets not in the saved list keep their default
 *  visibility and are added after the saved ones, in registry order. */
export function mergeLayout(role: DashRole, saved: Partial<DashboardLayout> | null | undefined): DashboardLayout {
  const base = defaultLayout(role);
  if (!saved) return base;
  const merge = (allowed: LayoutItem[], got: LayoutItem[] | undefined): LayoutItem[] => {
    const ok = new Map(allowed.map((i) => [i.id, i]));
    const out: LayoutItem[] = [];
    for (const g of got || []) {
      if (g && ok.has(g.id) && !out.some((o) => o.id === g.id)) out.push({ id: g.id, visible: !!g.visible });
    }
    for (const a of allowed) if (!out.some((o) => o.id === a.id)) out.push(a);
    return out;
  };
  return { version: 1, kpis: merge(base.kpis, saved.kpis), sections: merge(base.sections, saved.sections) };
}

export function move<T>(list: T[], index: number, delta: number): T[] {
  const to = index + delta;
  if (to < 0 || to >= list.length) return list;
  const next = list.slice();
  const [it] = next.splice(index, 1);
  next.splice(to, 0, it);
  return next;
}

export function widget(id: string): WidgetDef | undefined {
  return WIDGETS.find((w) => w.id === id);
}
