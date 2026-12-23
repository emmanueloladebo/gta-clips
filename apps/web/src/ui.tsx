import React, { useEffect } from 'react';
import { createPortal } from 'react-dom';

type IconType = React.ComponentType<{ className?: string }>;

/* ─────────────────────────────────────────────────────────────
   Surfaces
   ───────────────────────────────────────────────────────────── */

/** Standard raised panel used for every card / section. */
export const cardCls = 'rounded-2xl bg-panel border border-line shadow-card';
/** Same panel but clickable — adds a hover edge. */
export const cardHoverCls = 'transition-colors hover:border-lineS';
/** Recessed inner surface (nesting inside a card). */
export const insetCls = 'rounded-xl bg-ink border border-line';

/* ─────────────────────────────────────────────────────────────
   Form controls
   ───────────────────────────────────────────────────────────── */

const focusRing = 'focus:outline-none focus:border-accent focus:ring-2 focus:ring-accent/15';

export const inputCls =
  `w-full px-3.5 py-2.5 rounded-xl bg-ink border border-line text-sm text-white placeholder-faint transition-all ${focusRing}`;

export const selectCls =
  `px-3.5 py-2.5 rounded-xl bg-ink border border-line text-sm text-white transition-all cursor-pointer ${focusRing}`;

export const textareaCls =
  `w-full px-3.5 py-2.5 rounded-xl bg-ink border border-line text-sm text-white placeholder-faint leading-relaxed resize-none transition-all ${focusRing}`;

export const labelCls = 'block text-xs font-semibold text-dim mb-1.5';

/* ─────────────────────────────────────────────────────────────
   Buttons
   ───────────────────────────────────────────────────────────── */

export const btnPrimary =
  'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-tally text-[#150a12] text-sm font-bold shadow-glow active:brightness-95 disabled:opacity-40 disabled:shadow-none disabled:cursor-not-allowed transition-colors hover:bg-tally-dim';

export const btnGhost =
  'inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl bg-panel border border-line text-sm font-semibold text-dim hover:text-white hover:border-lineS hover:bg-panel2 disabled:opacity-40 disabled:cursor-not-allowed transition-colors';

export const btnQuiet =
  'inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-sm font-medium text-dim hover:text-white hover:bg-panel2 transition-colors';

export const btnDanger =
  'inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-sm font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-40 transition-colors';

export const iconBtnCls =
  'inline-flex items-center justify-center h-8 w-8 rounded-lg text-dim hover:text-white hover:bg-panel2 transition-colors';

/* ─────────────────────────────────────────────────────────────
   Badge
   ───────────────────────────────────────────────────────────── */

export type Tone =
  | 'neutral'
  | 'tally'
  | 'violet'
  | 'pink'
  | 'cyan'
  | 'gold'
  | 'ok'
  | 'warn'
  | 'info'
  | 'danger';

const TONES: Record<Tone, string> = {
  neutral: 'bg-raise text-dim border-line',
  tally: 'bg-tally/10 text-tally border-tally/25',
  violet: 'bg-accent/15 text-accent border-accent/30',
  pink: 'bg-rose-500/10 text-rose-500 border-rose-500/25',
  cyan: 'bg-sky-500/10 text-sky-500 border-sky-500/25',
  gold: 'bg-amber-500/10 text-amber-500 border-amber-500/25',
  ok: 'bg-ok/10 text-ok border-ok/25',
  warn: 'bg-warn/10 text-warn border-warn/25',
  info: 'bg-info/10 text-info border-info/25',
  danger: 'bg-danger/10 text-danger border-danger/25',
};

/** Text colour for eyebrow / accent labels, keyed by tone. */
const ACCENT_TEXT: Record<Tone, string> = {
  neutral: 'text-dim',
  tally: 'text-tally',
  violet: 'text-accent',
  pink: 'text-rose-500',
  cyan: 'text-sky-500',
  gold: 'text-amber-500',
  ok: 'text-ok',
  warn: 'text-warn',
  info: 'text-info',
  danger: 'text-danger',
};

/** Brand identity per streaming platform. */
export const platformTone = (platform?: string): { tone: Tone; tile: string; label: string } => {
  if (platform === 'twitch') {
    return { tone: 'violet', tile: 'bg-violet-50 text-violet-800 border-violet-200', label: 'Twitch' };
  }
  if (platform === 'tiktok') {
    return { tone: 'cyan', tile: 'bg-cyan-50 text-cyan-800 border-cyan-200', label: 'TikTok' };
  }
  if (platform === 'youtube') {
    return { tone: 'pink', tile: 'bg-rose-50 text-rose-800 border-rose-200', label: 'YouTube' };
  }
  return { tone: 'neutral', tile: 'bg-slate-100 text-slate-700 border-slate-200', label: platform || '—' };
};

export const Badge: React.FC<{
  tone?: Tone;
  children: React.ReactNode;
  className?: string;
  dot?: string;
}> = ({ tone = 'neutral', children, className = '', dot }) => (
  <span
    className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${TONES[tone]} ${className}`}
  >
    {dot && <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />}
    {children}
  </span>
);

/* ─────────────────────────────────────────────────────────────
   Page header
   ───────────────────────────────────────────────────────────── */

interface PageHeaderProps {
  icon: IconType;
  eyebrow: string;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  leading?: React.ReactNode;
  actions?: React.ReactNode;
  accent?: Tone;
}

/** Consistent page heading at the top of every view. */
export const PageHeader: React.FC<PageHeaderProps> = ({
  icon: Icon,
  eyebrow,
  title,
  subtitle,
  leading,
  actions,
  accent = 'tally',
}) => (
  <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div className={`flex min-w-0 ${leading ? 'items-center gap-3' : 'items-start'}`}>
      {leading}
      <div className="min-w-0">
        <div className={`flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] sm:text-[11px] sm:tracking-[0.22em] ${ACCENT_TEXT[accent]}`}>
          <span className={`flex h-5 w-5 items-center justify-center rounded-md border ${TONES[accent]}`}>
            <Icon className="h-3 w-3" />
          </span>
          {eyebrow}
        </div>
        <h1 className="mt-1.5 font-display text-[22px] font-bold leading-[1.15] tracking-tight text-white sm:mt-2 sm:text-[30px]">
          {title}
        </h1>
        {subtitle && <p className="mt-1.5 max-w-2xl text-xs leading-relaxed text-dim sm:mt-1 sm:text-sm">{subtitle}</p>}
      </div>
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
  </header>
);

/** Small labelled divider used inside dense panels. */
export const SectionTitle: React.FC<{ children: React.ReactNode; right?: React.ReactNode }> = ({
  children,
  right,
}) => (
  <div className="flex items-center gap-3">
    <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-faint">{children}</span>
    <div className="h-px flex-1 bg-line" />
    {right}
  </div>
);

/* ─────────────────────────────────────────────────────────────
   Stat card
   ───────────────────────────────────────────────────────────── */

export const StatCard: React.FC<{
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon: IconType;
  tone?: Tone;
  onClick?: () => void;
}> = ({ label, value, hint, icon: Icon, tone = 'neutral', onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className={`group relative flex flex-col justify-between overflow-hidden rounded-2xl border border-line bg-panel p-5 text-left transition-colors hover:border-lineS ${
      onClick ? 'cursor-pointer' : 'cursor-default'
    }`}
  >
    <div className="relative flex items-start justify-between">
      <span className="text-xs font-medium text-dim">{label}</span>
      <span
        className={`flex h-8 w-8 items-center justify-center rounded-lg border ${TONES[tone]}`}
      >
        <Icon className="h-4 w-4" />
      </span>
    </div>
    <div className="relative mt-4 font-display text-[26px] font-bold leading-none tracking-tight text-white">
      {value}
    </div>
    {hint && <div className="relative mt-2 text-xs text-faint">{hint}</div>}
  </button>
);

/* ─────────────────────────────────────────────────────────────
   Segmented control
   ───────────────────────────────────────────────────────────── */

export const Segmented = <T extends string>({
  options,
  value,
  onChange,
  className = '',
}: {
  options: { key: T; label: React.ReactNode }[];
  value: T;
  onChange: (key: T) => void;
  className?: string;
}) => (
  <div className={`inline-flex items-center gap-1 rounded-xl border border-line bg-ink p-1 ${className}`}>
    {options.map((opt) => (
      <button
        key={opt.key}
        type="button"
        onClick={() => onChange(opt.key)}
        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
          value === opt.key ? 'bg-accent text-white' : 'text-dim hover:text-white'
        }`}
      >
        {opt.label}
      </button>
    ))}
  </div>
);

/* ─────────────────────────────────────────────────────────────
   Empty state
   ───────────────────────────────────────────────────────────── */

export const EmptyState: React.FC<{
  icon: IconType;
  title: string;
  children?: React.ReactNode;
  action?: React.ReactNode;
}> = ({ icon: Icon, title, children, action }) => (
  <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-line bg-panel px-6 py-16 text-center">
    <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-line bg-ink text-faint">
      <Icon className="h-6 w-6" />
    </div>
    <h3 className="font-display text-base font-semibold text-white">{title}</h3>
    {children && <p className="max-w-sm text-xs leading-relaxed text-dim">{children}</p>}
    {action && <div className="mt-1">{action}</div>}
  </div>
);

/* ─────────────────────────────────────────────────────────────
   Modal
   ───────────────────────────────────────────────────────────── */

export const Modal: React.FC<{
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: string;
}> = ({ open, onClose, title, description, children, footer, width = 'max-w-lg' }) => {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    // Keep the page behind the dialog still while it is open.
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = previousOverflow;
    };
  }, [open, onClose]);

  if (!open) return null;

  // Rendered into <body> so a transformed/animated ancestor can never trap the
  // overlay below the fold. This is why the dialog used to need a page scroll
  // to reach.
  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-end justify-center bg-slate-950/50 p-0 sm:items-center sm:p-4">
      <div
        className="absolute inset-0"
        onClick={onClose}
        aria-hidden
      />
      <div
        role="dialog"
        aria-modal="true"
        className={`relative z-10 flex max-h-[92dvh] w-full ${width} flex-col overflow-hidden rounded-t-3xl border border-line bg-panel shadow-pop sm:max-h-[85vh] sm:rounded-3xl`}
      >
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6 sm:py-5">
          <div className="min-w-0">
            <h2 className="font-display text-base font-semibold text-white">{title}</h2>
            {description && <p className="mt-1 text-xs leading-relaxed text-dim">{description}</p>}
          </div>
          <button type="button" onClick={onClose} className={iconBtnCls} aria-label="Close">
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6 6 18M6 6l12 12" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 sm:px-6 sm:py-5">{children}</div>
        {footer && <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line px-5 py-4 sm:px-6">{footer}</div>}
      </div>
    </div>,
    document.body
  );
};

/* ─────────────────────────────────────────────────────────────
   Toggle
   ───────────────────────────────────────────────────────────── */

export const Toggle: React.FC<{
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  label?: string;
}> = ({ checked, onChange, disabled, label }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors disabled:opacity-40 ${
      checked ? 'border-accent bg-accent' : 'border-line bg-raise'
    }`}
  >
    <span
      className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
        checked ? 'translate-x-[22px]' : 'translate-x-[3px]'
      }`}
    />
  </button>
);

/* ─────────────────────────────────────────────────────────────
   Skeleton
   ───────────────────────────────────────────────────────────── */

export const Skeleton: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div className={`animate-pulse rounded-xl bg-raise ${className}`} />
);
