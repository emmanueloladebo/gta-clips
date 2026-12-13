import React from 'react';
import { Menu, X, Scissors, LogOut, HardDrive, Megaphone } from 'lucide-react';
import { StorageUsage, HealthStatus } from '../types';
import { ThemeToggle, Theme } from './ThemeToggle';

interface HeaderProps {
  storage: StorageUsage | null;
  health: HealthStatus | null;
  onLogout: () => void;
  mobileMenuOpen?: boolean;
  onToggleMobileMenu?: () => void;
  liveCount?: number;
  theme: Theme;
  onToggleTheme: () => void;
  isAdmin?: boolean;
  onOpenChangelog?: () => void;
}

/**
 * Slim mobile-only top strip. On desktop the full-height sidebar carries the
 * brand, capture status and account details, so this bar is hidden at lg+.
 */
export const Header: React.FC<HeaderProps> = ({
  storage,
  health,
  onLogout,
  mobileMenuOpen = false,
  onToggleMobileMenu,
  liveCount = 0,
  theme,
  onToggleTheme,
  isAdmin = true,
  onOpenChangelog,
}) => {
  const r2Pct = storage
    ? Math.min(100, Math.round((storage.r2_used_bytes / storage.r2_hard_limit_bytes) * 100))
    : 0;
  const workersActive = health?.workers_active ?? 1;

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-2 border-b border-line bg-panel px-3 sm:gap-3 lg:hidden">
      <div className="flex min-w-0 items-center gap-2.5">
        {onToggleMobileMenu && (
          <button
            type="button"
            onClick={onToggleMobileMenu}
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-line bg-panel2 text-dim hover:text-white"
            aria-label="Toggle navigation menu"
          >
            {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        )}
        <div className="flex items-center gap-2">
          <div className="brand-mark relative flex h-8 w-8 items-center justify-center rounded-lg bg-tally">
            <Scissors className="h-3.5 w-3.5" />
          </div>
          <span className="whitespace-nowrap font-display text-sm font-bold tracking-tight text-white">Clip Studio</span>
        </div>
      </div>

      <div className="flex items-center gap-1.5 sm:gap-2">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-panel2 px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-dim sm:px-2.5">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              liveCount > 0 ? 'bg-tally animate-pulse-soft' : 'bg-faint'
            }`}
          />
          {liveCount > 0 ? `${liveCount} live` : `${workersActive} worker`}
        </span>

        {isAdmin && (
          <span
            className="hidden items-center gap-1.5 rounded-full border border-line bg-panel2 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-dim sm:inline-flex"
            title="R2 archive usage"
          >
            <HardDrive className="h-3 w-3" />
            {r2Pct}%
          </span>
        )}

        {onOpenChangelog && (
          <button
            type="button"
            onClick={onOpenChangelog}
            className="hidden h-9 w-9 items-center justify-center rounded-xl border border-line bg-panel2 text-dim hover:text-white sm:inline-flex"
            title="What's new"
          >
            <Megaphone className="h-4 w-4" />
          </button>
        )}

        <ThemeToggle theme={theme} onToggle={onToggleTheme} />

        <button
          type="button"
          onClick={onLogout}
          className="hidden h-9 w-9 items-center justify-center rounded-xl border border-line bg-panel2 text-dim hover:text-white sm:inline-flex"
          title="Sign out"
        >
          <LogOut className="h-4 w-4" />
        </button>
      </div>
    </header>
  );
};
