import React from 'react';
import {
  Radio,
  Users,
  FolderOpen,
  Film,
  Send,
  HardDrive,
  Sliders,
  LogOut,
  Search,
  BookOpen,
  CreditCard,
  ShieldCheck,
  ClipboardList,
} from 'lucide-react';
import { StorageUsage, UserProfile } from '../types';
import { Badge } from '../ui';
import { Logo } from './Logo';

interface SidebarProps {
  currentTab: string;
  onTabChange: (tab: string) => void;
  pendingClipsCount: number;
  liveStreamersCount: number;
  totalClipsCount?: number;
  isAdmin?: boolean;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  storage?: StorageUsage | null;
  user?: UserProfile | null;
  onLogout?: () => void;
}

type NavItem = {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: string | null;
  badgeTone?: 'tally' | 'info' | 'neutral';
  adminOnly?: boolean;
};

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  onTabChange,
  pendingClipsCount,
  liveStreamersCount,
  totalClipsCount = 0,
  isAdmin = true,
  mobileOpen = false,
  onCloseMobile,
  storage,
  user,
  onLogout,
}) => {
  const isTrial = Boolean(!isAdmin && user?.access_type === 'trial');

  const workspaceItems: NavItem[] = [
    {
      id: 'overview',
      label: 'Overview',
      icon: Radio,
      badge: liveStreamersCount > 0 ? `${liveStreamersCount} live` : null,
      badgeTone: 'tally',
    },
    { id: 'streamers', label: 'Streamers', icon: Users },
    {
      id: 'collections',
      label: 'Collections',
      icon: FolderOpen,
      badge: totalClipsCount > 0 ? `${totalClipsCount}` : null,
      badgeTone: 'neutral',
    },
    {
      id: 'review',
      label: 'Review',
      icon: Film,
      badge: pendingClipsCount > 0 ? `${pendingClipsCount}` : null,
      badgeTone: 'tally',
    },
    {
      id: 'segments',
      label: 'Segments',
      icon: Search,
      badge: isTrial ? 'Paid' : null,
      badgeTone: 'neutral',
    },
    { id: 'guide', label: 'Guide', icon: BookOpen },
  ];

  const operationsItems: NavItem[] = [
    { id: 'billing', label: 'Billing', icon: CreditCard },
    { id: 'publishing', label: 'Publishing', icon: Send, adminOnly: true },
    { id: 'storage', label: 'Storage', icon: HardDrive, adminOnly: true },
  ];

  // Admin work is grouped into focused pages reached from one entry point, so
  // the sidebar does not grow a row for every management screen.
  const adminItems: NavItem[] = [
    { id: 'admin', label: 'Admin', icon: ShieldCheck, adminOnly: true },
    { id: 'operations', label: 'Operations', icon: ClipboardList, adminOnly: true },
  ];

  const visibleOperations = operationsItems.filter((i) => isAdmin || !i.adminOnly);
  const visibleAdmin = adminItems.filter((i) => isAdmin || !i.adminOnly);
  // "More" on mobile must open whichever management group exists.
  const moreMenu = [...visibleOperations, ...visibleAdmin];
  const quickTabs = workspaceItems.slice(0, 4);

  const r2Pct = storage
    ? Math.min(100, Math.round((storage.r2_used_bytes / storage.r2_hard_limit_bytes) * 100))
    : 0;
  const r2Used = storage ? (storage.r2_used_bytes / 1024 ** 3).toFixed(1) : '0.0';
  const r2Max = storage ? (storage.r2_hard_limit_bytes / 1024 ** 3).toFixed(0) : '10';

  const handleSelect = (id: string) => {
    onTabChange(id);
    onCloseMobile?.();
  };

  const initials = (user?.username || 'OP').slice(0, 2).toUpperCase();

  const NavButton: React.FC<{ item: NavItem }> = ({ item }) => {
    const Icon = item.icon;
    const isActive = currentTab === item.id;
    return (
      <button
        type="button"
        onClick={() => handleSelect(item.id)}
        aria-current={isActive ? 'page' : undefined}
        className={`group relative flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-medium transition-colors ${
          isActive
            ? 'bg-accent/20 text-white shadow-[inset_0_0_0_1px_rgba(123,44,191,0.28)]'
            : 'text-dim hover:bg-white/[0.045] hover:text-white'
        }`}
      >
        {isActive && (
          <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-tally" />
        )}
        <Icon
          className={`h-4 w-4 shrink-0 ${
            isActive ? 'text-tally' : 'text-faint group-hover:text-dim'
          }`}
        />
        <span className="flex-1">{item.label}</span>
        {item.badge && (
          <Badge
            tone={item.badgeTone === 'tally' ? 'tally' : item.badgeTone === 'info' ? 'info' : 'neutral'}
          >
            {item.badge}
          </Badge>
        )}
      </button>
    );
  };

  const CapturePanel: React.FC = () => (
    <div className="rounded-2xl border border-line bg-panel p-3.5">
      <div className="flex items-center justify-between">
        <span className="text-[10px] font-bold uppercase tracking-[0.18em] text-faint">Capture</span>
        <Badge
          tone={liveStreamersCount > 0 ? 'tally' : 'neutral'}
          dot={liveStreamersCount > 0 ? 'bg-tally animate-pulse-soft' : 'bg-faint'}
        >
          {liveStreamersCount > 0 ? `${liveStreamersCount} live` : 'idle'}
        </Badge>
      </div>
      <div className="mt-3 space-y-1.5">
        <div className="flex items-center justify-between text-[11px]">
          <span className="text-dim">R2 archive</span>
          <span className="font-medium tabular-nums text-white">
            {r2Used} / {r2Max} GiB
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink">
          <div
            className={`h-full rounded-full transition-all ${
              storage?.r2_hard_limit_exceeded
                ? 'bg-rose-500'
                : storage?.r2_soft_limit_exceeded
                  ? 'bg-amber-400'
                  : 'bg-tally'
            }`}
            style={{ width: `${r2Pct}%` }}
          />
        </div>
      </div>
    </div>
  );

  const AccountRow: React.FC<{ onSignOut?: () => void }> = ({ onSignOut }) => (
    <div className="flex items-center gap-3 rounded-xl border border-line bg-panel p-2.5">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-accent/30 bg-accent/20 text-[11px] font-bold text-white">
        {initials}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-xs font-semibold text-white">{user?.username || 'Operator'}</div>
        <div className="truncate text-[10px] text-faint">
          {user?.is_admin ? 'Administrator' : isTrial ? 'Clipper · Trial' : 'Clipper'}
        </div>
      </div>
      {onSignOut && (
        <button
          type="button"
          onClick={onSignOut}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-dim transition-colors hover:bg-raise hover:text-white"
          title="Sign out"
          aria-label="Sign out"
        >
          <LogOut className="h-4 w-4" />
        </button>
      )}
    </div>
  );

  return (
    <>
      {/* Mobile scrim */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-[2px] lg:hidden"
          onClick={onCloseMobile}
          aria-hidden
        />
      )}

      {/* Desktop rail + mobile drawer */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-[264px] shrink-0 flex-col border-r border-line bg-rail transition-transform duration-200 ease-out lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex h-[72px] items-center justify-between px-4">
          <Logo className="h-16 w-auto" />
          <button
            type="button"
            onClick={onCloseMobile}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-dim hover:bg-raise hover:text-white lg:hidden"
            aria-label="Close navigation"
          >
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6 6 18M6 6l12 12" strokeLinecap="round" />
            </svg>
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-3 pb-4 pt-2">
          <div className="space-y-1">
            <p className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-[0.2em] text-faint">
              Studio
            </p>
            {workspaceItems.map((item) => (
              <NavButton key={item.id} item={item} />
            ))}
          </div>

          {visibleOperations.length > 0 && (
            <div className="space-y-1">
              <p className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-[0.2em] text-faint">
                Operations
              </p>
              {visibleOperations.map((item) => (
                <NavButton key={item.id} item={item} />
              ))}
            </div>
          )}

          {visibleAdmin.length > 0 && (
            <div className="space-y-1">
              <p className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-[0.2em] text-faint">
                Administration
              </p>
              {visibleAdmin.map((item) => (
                <NavButton key={item.id} item={item} />
              ))}
            </div>
          )}

          {isAdmin && <CapturePanel />}
        </div>

        <div className="border-t border-line p-3">
          <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-[10px] font-medium text-faint">
            <a href="#/status" className="hover:text-white">Status</a>
            <a href="#/support" className="hover:text-white">Support</a>
            <a href="#/refunds" className="hover:text-white">Refunds</a>
            <a href="#/terms" className="hover:text-white">Terms</a>
            <a href="#/about" className="hover:text-white">About</a>
          </div>
          <AccountRow onSignOut={onLogout} />
        </div>
      </aside>

      {/* Mobile bottom tab bar */}
      <nav className="fixed inset-x-0 bottom-0 z-30 flex items-center justify-around border-t border-line bg-panel/95 px-1 py-1.5 backdrop-blur lg:hidden">
        {quickTabs.map((item) => {
          const Icon = item.icon;
          const isActive = currentTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => handleSelect(item.id)}
              aria-current={isActive ? 'page' : undefined}
              className={`relative flex flex-1 flex-col items-center gap-1 rounded-xl px-1 py-1.5 text-[10px] font-semibold transition-colors ${
                isActive ? 'text-white' : 'text-faint hover:text-dim'
              }`}
            >
              <Icon className={`h-[18px] w-[18px] ${isActive ? 'text-tally' : ''}`} />
              <span className="truncate">{item.label}</span>
              {item.badge && (
                <span className="absolute right-2 top-1 h-1.5 w-1.5 rounded-full bg-tally" />
              )}
            </button>
          );
        })}
        {moreMenu.length > 0 && (
          <button
            type="button"
            onClick={() => handleSelect(moreMenu[moreMenu.length - 1].id)}
            className="relative flex flex-1 flex-col items-center gap-1 rounded-xl px-1 py-1.5 text-[10px] font-semibold text-faint transition-colors hover:text-dim"
          >
            <Sliders className="h-[18px] w-[18px]" />
            <span>More</span>
          </button>
        )}
      </nav>
    </>
  );
};
