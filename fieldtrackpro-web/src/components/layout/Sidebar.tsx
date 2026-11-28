import React, { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  LayoutDashboard,
  Users,
  CalendarClock,
  Building2,
  CalendarCheck,
  CalendarDays,
  Globe2,
  FileText,
  BarChart3,
  Settings,
  LogOut,
  ShieldCheck,
  Wallet,
  ClipboardList,
  SearchCheck,
  Camera,
  Link2,
  UserCheck,
  Activity,
  ChevronDown,
  MapPinned,
  Target,
  AlertTriangle,
  DollarSign,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { canViewAdmin, isAccountant, isAdmin, resolveRole } from '../../utils/roles';

interface SidebarProps {
  isOpen?: boolean;
  onClose?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ isOpen = false, onClose }) => {
  const { user, logout } = useAuth();
  const { pathname, search } = useLocation();
  // Admin pages are visible to administrators and the accountant (the accountant mostly reads).
  const userIsAdmin = canViewAdmin(user);
  const visitPlanningPath = userIsAdmin ? '/admin/visit-planning' : '/visit-planning';

  // Release 3.5: the same pages and permissions, grouped by what people do (no page removed, no route changed).
  // `tab` items open a Reports tab directly; they are active only on that tab.
  type NavItem = { name: string; path: string; icon: React.ElementType; roles: string[]; strictAdmin?: boolean; tab?: string };
  const navGroups: { id: string; title: string; items: NavItem[] }[] = [
    { id: 'home', title: '', items: [
      { name: 'Dashboard',            path: '/',          icon: LayoutDashboard, roles: ['ADMIN', 'EMPLOYEE'] },
    ] },
    { id: 'field', title: 'Field Operations', items: [
      { name: 'Visits',               path: '/visits',    icon: CalendarCheck,   roles: ['ADMIN', 'EMPLOYEE'] },
      { name: 'FOS Day View',         path: '/fos-day',   icon: MapPinned,       roles: ['ADMIN', 'EMPLOYEE'] },
      { name: 'Employee Daily Logs',  path: '/daily-logs',icon: CalendarClock,   roles: ['ADMIN'] },
      { name: 'Visit Planning',       path: visitPlanningPath, icon: CalendarDays, roles: ['ADMIN', 'EMPLOYEE'] },
      { name: 'Ad-hoc Review',        path: '/visits/adhoc-review', icon: SearchCheck, roles: ['ADMIN'] },
      { name: 'Map',                  path: '/map',       icon: Globe2,          roles: ['ADMIN'] },
    ] },
    { id: 'sales', title: 'Sales & Collections', items: [
      { name: 'Monthly Targets',      path: '/targets',   icon: Target,          roles: ['ADMIN', 'EMPLOYEE'] },
      { name: 'Payment Collections',  path: '/payments',  icon: Wallet,          roles: ['ADMIN'] },
      { name: 'Collections Workbench',path: '/reports',   icon: DollarSign,      roles: ['ADMIN'], tab: 'collections_workbench' },
      { name: 'Outstanding & Ageing', path: '/reports',   icon: AlertTriangle,   roles: ['ADMIN'], tab: 'outstanding' },
    ] },
    { id: 'outlets', title: 'Outlets', items: [
      { name: 'Customers',            path: '/customers', icon: Building2,       roles: ['ADMIN'] },
      { name: 'Outlet Verification',  path: '/customers/outlet-verification', icon: Camera, roles: ['ADMIN'] },
      { name: 'Outlet Mapping',       path: '/customers/outlet-mapping', icon: Link2, roles: ['ADMIN'] },
      { name: 'FOS Assignments',      path: '/customers/fos-assignments', icon: UserCheck, roles: ['ADMIN'] },
      { name: 'Customer Requirements',path: '/requirements', icon: ClipboardList, roles: ['ADMIN'] },
    ] },
    { id: 'team', title: 'Team', items: [
      { name: 'Employees',            path: '/employees', icon: Users,           roles: ['ADMIN'] },
      { name: 'Territories',          path: '/territories', icon: Globe2,        roles: ['ADMIN'] },
    ] },
    { id: 'reports', title: 'Reports & Analytics', items: [
      { name: 'Reports & Collections',path: '/reports',   icon: BarChart3,       roles: ['ADMIN'] },
    ] },
    { id: 'admin', title: 'Administration', items: [
      { name: 'Requirement Forms',    path: '/forms',     icon: FileText,        roles: ['ADMIN'] },
      { name: 'System Health',        path: '/system-health', icon: Activity,    roles: ['ADMIN'], strictAdmin: true },
    ] },
  ];

  const allowed = (item: NavItem) => {
    // Least privilege: no/unknown role sees nothing beyond the EMPLOYEE set. A Super Admin sees
    // everything an Admin sees (nav items are declared per ADMIN/EMPLOYEE tier).
    const tier = userIsAdmin ? 'ADMIN' : resolveRole(user?.role);
    if (item.strictAdmin && !isAdmin(user)) return false;
    return item.roles.includes(tier);
  };
  const visibleGroups = navGroups.map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length > 0);

  const COLLAPSE_KEY = 'fieldtrack_nav_collapsed';
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(localStorage.getItem(COLLAPSE_KEY) || '{}');
    } catch {
      return {};
    }
  });
  const toggleGroup = (id: string) =>
    setCollapsed((prev) => {
      const next = { ...prev, [id]: !prev[id] };
      try {
        localStorage.setItem(COLLAPSE_KEY, JSON.stringify(next));
      } catch {
        /* storage unavailable: the choice lasts for this page only */
      }
      return next;
    });
  const currentTab = new URLSearchParams(search).get('tab');
  const itemActive = (item: NavItem, isActive: boolean) => {
    if (item.path === '/reports') {
      const onReports = pathname === '/reports';
      if (item.tab) return onReports && currentTab === item.tab;
      return onReports && currentTab !== 'collections_workbench' && currentTab !== 'outstanding';
    }
    return (
      isActive &&
      !(item.path === '/visits' && pathname.startsWith('/visits/adhoc-review')) &&
      !(item.path === '/customers' &&
        (pathname.startsWith('/customers/outlet-verification') || pathname.startsWith('/customers/outlet-mapping') || pathname.startsWith('/customers/fos-assignments')))
    );
  };

  return (
    <>
      {/* Mobile Backdrop */}
      {isOpen && (
        <div
          onClick={onClose}
          className="fixed inset-0 bg-on-surface/40 backdrop-blur-xs z-40 md:hidden"
        />
      )}

      <aside
        className={`w-[240px] h-screen fixed left-0 top-0 bg-surface shadow-sm flex flex-col py-space-6 px-space-4 z-40 border-r border-surface-container-highest shrink-0 transition-transform duration-200 ease-in-out ${
          isOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        }`}
      >
        {/* Brand Header */}
        <div className="mb-space-6 px-space-2 flex flex-col items-start border-b border-surface-container-highest pb-space-4">
          <div className="flex items-center gap-space-2 mb-space-1">
            <div className="w-8 h-8 bg-primary-container rounded flex items-center justify-center text-secondary-container">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <h1 className="font-headline-md text-headline-md text-primary tracking-tight">FieldTrack Pro</h1>
          </div>
          <p className="font-label-md text-label-md text-on-surface-variant uppercase tracking-wider">
            {isAccountant(user) ? 'Accountant' : userIsAdmin ? 'Admin Dashboard' : 'Employee Portal'}
          </p>
        </div>

        {/* Navigation Menu */}
        <nav className="flex-1 flex flex-col gap-space-1 overflow-y-auto font-nav-link text-nav-link" aria-label="Main navigation">
          {visibleGroups.map((g) => (
            <div key={g.id} className="flex flex-col gap-0.5" data-testid={`nav-group-${g.id}`}>
              {g.title && (
                <button
                  type="button"
                  onClick={() => toggleGroup(g.id)}
                  aria-expanded={!collapsed[g.id]}
                  className="mt-space-2 flex items-center justify-between px-space-3 py-1 text-[10px] font-bold uppercase tracking-wider text-on-surface-variant/80 hover:text-on-surface"
                >
                  <span>{g.title}</span>
                  <ChevronDown className={`w-3 h-3 transition-transform ${collapsed[g.id] ? '-rotate-90' : ''}`} />
                </button>
              )}
              {!collapsed[g.id] && g.items.map((item) => (
                <NavLink
                  key={`${item.path}${item.tab ?? ''}`}
                  to={item.tab ? `${item.path}?tab=${item.tab}` : item.path}
                  onClick={onClose}
                  end={item.path === '/'}
                  className={({ isActive }) =>
                    `flex items-center gap-space-3 px-space-3 py-space-2 rounded-lg transition-colors ${
                      itemActive(item, isActive)
                        ? 'bg-primary-container text-secondary-container font-headline-sm border-r-4 border-secondary-container opacity-95 shadow-xs'
                        : 'text-on-surface-variant hover:bg-surface-container'
                    }`
                  }
                >
                  <item.icon className="w-4 h-4 shrink-0" />
                  <span>{item.name}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        {/* Bottom Tabs & User Profile */}
        <div className="mt-auto pt-space-4 border-t border-surface-container-highest flex flex-col gap-space-2">
          {userIsAdmin && (
            <NavLink
              to="/settings"
              onClick={onClose}
              className={({ isActive }) =>
                `flex items-center gap-space-3 px-space-3 py-space-2 rounded-lg font-nav-link text-nav-link transition-colors ${
                  isActive
                    ? 'bg-primary-container text-secondary-container font-headline-sm border-r-4 border-secondary-container'
                    : 'text-on-surface-variant hover:bg-surface-container'
                }`
              }
            >
              <Settings className="w-4 h-4 shrink-0" />
              <span>Settings</span>
            </NavLink>
          )}

          <NavLink
            to="/profile"
            onClick={onClose}
            className={({ isActive }) =>
              `flex items-center gap-space-2 px-space-3 py-space-2 rounded-lg border transition-colors ${
                isActive
                  ? 'bg-primary-container text-secondary-container border-secondary-container'
                  : 'bg-surface-container-low hover:bg-surface-container border-outline-variant'
              }`
            }
          >
            <div className="w-8 h-8 rounded-full bg-primary-fixed text-on-primary-fixed flex items-center justify-center font-headline-sm text-headline-sm uppercase shrink-0">
              {user?.email?.charAt(0).toUpperCase() || 'U'}
            </div>
            <div className="truncate min-w-0 flex-1">
              <p className="font-label-md text-label-md text-on-surface truncate">{user?.full_name || user?.email?.split('@')[0] || 'User'}</p>
              <p className="text-[11px] text-on-surface-variant font-caption truncate">{user?.email}</p>
            </div>
          </NavLink>

          <button
            onClick={() => void logout()}
            className="flex items-center gap-space-3 px-space-3 py-space-2 rounded-lg text-error font-button text-button uppercase hover:bg-error-tint transition-colors w-full"
          >
            <LogOut className="w-4 h-4 shrink-0" />
            <span>Logout</span>
          </button>
        </div>
      </aside>
    </>
  );
};
