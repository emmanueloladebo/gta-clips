import React from 'react';
import { Menu, X, Scissors } from 'lucide-react';
import { HealthStatus } from '../types';
import { ThemeToggle, Theme } from './ThemeToggle';

interface HeaderProps {
  health: HealthStatus | null;
  currentSection: string;
  mobileMenuOpen?: boolean;
  onToggleMobileMenu?: () => void;
  liveCount?: number;
  theme: Theme;
  onToggleTheme: () => void;
}

/**
 * Two-part mobile header.
 *
 * Top strip: menu, centred brand, theme. Nothing else, so the logo has room.
 * Bottom strip: where you are on the left, what the pipeline is doing on the
 * right. Account, storage and changelog live in the drawer.
 */
export const Header: React.FC<HeaderProps> = ({
  health,
  currentSection,
  mobileMenuOpen = false,
  onToggleMobileMenu,
  liveCount = 0,
  theme,
  onToggleTheme,
}) => {
  const workersActive = health?.workers_active ?? 1;

  return (
    <div className="sticky top-0 z-30 border-b border-line bg-panel lg:hidden">
      <div className="grid h-14 grid-cols-[40px_1fr_40px] items-center gap-3 px-3">
        <div className="flex justify-start">
          {onToggleMobileMenu && (
            <button
              type="button"
              onClick={onToggleMobileMenu}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-line bg-panel2 text-dim transition-colors hover:text-white"
              aria-label="Toggle navigation menu"
            >
              {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
          )}
        </div>

        <div className="flex min-w-0 items-center justify-center gap-2">
          <div className="brand-mark flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-tally">
            <Scissors className="h-3 w-3" />
          </div>
          <span className="truncate font-display text-sm font-bold tracking-tight text-white">
            Clip Studio
          </span>
        </div>

        <div className="flex justify-end">
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </div>
      </div>

      <div className="flex h-9 items-center justify-between gap-3 border-t border-line bg-ink/50 px-4">
        <p className="truncate text-[10px] font-bold uppercase tracking-[0.18em] text-faint">
          {currentSection}
        </p>
        <span className="inline-flex shrink-0 items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-dim">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              liveCount > 0 ? 'bg-tally animate-pulse-soft' : 'bg-faint'
            }`}
          />
          {liveCount > 0 ? `${liveCount} live` : `${workersActive} worker`}
        </span>
      </div>
    </div>
  );
};
