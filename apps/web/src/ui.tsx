import React from 'react';

type IconType = React.ComponentType<{ className?: string }>;

/** Shared surface style so every panel across the app is identical. */
export const cardCls = 'rounded-2xl bg-vice-card border border-vice-border';

/** Text / number / search input. */
export const inputCls =
  'px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-xs text-white placeholder-slate-500 focus:outline-none focus:border-vice-pink transition-colors';

/** Native select. */
export const selectCls =
  'px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-xs text-slate-200 focus:outline-none focus:border-vice-pink transition-colors';

/** Filled gradient call-to-action. */
export const btnPrimary =
  'inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-gradient-to-r from-vice-pink to-vice-orange hover:opacity-95 text-white text-xs font-bold shadow-lg shadow-vice-pink/20 disabled:opacity-50 transition-all';

/** Quiet secondary button. */
export const btnGhost =
  'inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-vice-dark border border-vice-border hover:bg-vice-hover text-slate-300 hover:text-white text-xs font-semibold disabled:opacity-50 transition-colors';

interface PageHeaderProps {
  icon: IconType;
  eyebrow: string;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  /** Optional leading control (e.g. a back button) shown before the title block. */
  leading?: React.ReactNode;
  /** Right-aligned actions (buttons, filters). */
  actions?: React.ReactNode;
}

/** Consistent page heading used at the top of every view. */
export const PageHeader: React.FC<PageHeaderProps> = ({
  icon: Icon,
  eyebrow,
  title,
  subtitle,
  leading,
  actions,
}) => (
  <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
    <div className={`flex min-w-0 ${leading ? 'items-center gap-3' : 'items-start'}`}>
      {leading}
      <div className="min-w-0">
        <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-vice-cyan">
          <Icon className="w-3.5 h-3.5" />
          {eyebrow}
        </div>
        <h1 className="mt-0.5 text-2xl font-black text-white tracking-tight">{title}</h1>
        {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
      </div>
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
  </div>
);
