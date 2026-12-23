import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Clapperboard, Gauge, LayoutTemplate, Loader2, Play, RotateCcw } from 'lucide-react';
import { api } from '../api';
import { Modal } from '../ui';
import {
  Clip,
  ClipLayout,
  CLIP_LAYOUT_OPTIONS,
  EDIT_TEMPLATES,
  EditStyle,
  EditTemplateOption,
  HeadlineStyle,
  HEADLINE_STYLE_OPTIONS,
  clipLayoutAspect,
} from '../types';

/* ─────────────────────────────────────────────────────────────
   Dropdown picker
   ───────────────────────────────────────────────────────────── */

export interface DropdownOption<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

interface DropdownProps<T extends string> {
  value: T;
  options: DropdownOption<T>[];
  onChange: (value: T) => void;
  ariaLabel: string;
  icon?: React.ReactNode;
  align?: 'left' | 'right';
  className?: string;
  menuClassName?: string;
}

export function Dropdown<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  icon,
  align = 'left',
  className = '',
  menuClassName = '',
}: DropdownProps<T>) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const selected = options.find((o) => o.value === value) ?? options[0];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div
      ref={rootRef}
      className={`relative ${className}`}
      data-picker-open={open ? 'true' : undefined}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        className={`inline-flex w-full items-center justify-between gap-2 rounded-xl border bg-ink px-3 py-2 text-xs font-semibold text-white transition-colors ${
          open ? 'border-tally/60' : 'border-line hover:border-lineS'
        }`}
      >
        <span className="inline-flex min-w-0 items-center gap-1.5">
          {icon && <span className="shrink-0 text-tally">{icon}</span>}
          <span className="truncate">{selected?.label}</span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-faint transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label={ariaLabel}
          className={`absolute z-40 mt-1.5 w-max min-w-full max-w-[280px] animate-fade-up overflow-hidden rounded-2xl border border-line bg-panel p-1.5 shadow-pop ${
            align === 'right' ? 'right-0' : 'left-0'
          } ${menuClassName}`}
        >
          {options.map((opt) => {
            const active = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={active}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`flex w-full items-start justify-between gap-3 rounded-xl px-2.5 py-2 text-left text-xs transition-colors ${
                  active ? 'bg-tally/[0.08] text-white' : 'text-dim hover:bg-panel2 hover:text-white'
                }`}
              >
                <span className="min-w-0">
                  <span className="block truncate font-semibold">{opt.label}</span>
                  {opt.hint && (
                    <span className="mt-0.5 block text-[10px] leading-snug text-faint">{opt.hint}</span>
                  )}
                </span>
                {active && <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tally" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   Layout preview frame
   ───────────────────────────────────────────────────────────── */

export const LayoutPreviewThumb: React.FC<{
  clipId: number;
  layout: ClipLayout;
  version: string;
  className?: string;
}> = ({ clipId, layout, version, className = 'h-24' }) => {
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const src = `${api.clipLayoutPreviewFrameUrl(clipId, layout)}?v=${encodeURIComponent(version)}`;

  useEffect(() => {
    setStatus('loading');
  }, [src]);

  return (
    <div
      className={`relative flex w-full items-center justify-center overflow-hidden bg-[#0a0d0f] ${className}`}
    >
      {status === 'loading' && <Loader2 className="h-4 w-4 animate-spin text-slate-500" />}
      {status === 'error' && <LayoutTemplate className="h-4 w-4 text-slate-500" />}
      <img
        src={src}
        alt=""
        loading="lazy"
        onLoad={() => setStatus('ready')}
        onError={() => setStatus('error')}
        className={`absolute inset-0 h-full w-full object-contain transition-opacity duration-300 ${
          status === 'ready' ? 'opacity-100' : 'opacity-0'
        }`}
      />
    </div>
  );
};

/* ─────────────────────────────────────────────────────────────
   Headline style picker
   ───────────────────────────────────────────────────────────── */

export const HeadlineStylePicker: React.FC<{
  value: HeadlineStyle;
  onChange: (value: HeadlineStyle) => void;
}> = ({ value, onChange }) => (
  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
    {HEADLINE_STYLE_OPTIONS.map((tpl) => {
      const selected = value === tpl.value;
      return (
        <button
          key={tpl.value}
          type="button"
          aria-pressed={selected}
          onClick={() => onChange(tpl.value)}
          className={`group relative flex flex-col gap-2.5 rounded-2xl border p-3 text-left transition-all ${
            selected
              ? 'border-tally bg-tally/[0.07] ring-1 ring-tally/25'
              : 'border-line bg-ink/50 hover:border-lineS hover:bg-panel2/60'
          }`}
        >
          {selected && (
            <span className="button-contrast absolute right-2.5 top-2.5 flex h-5 w-5 items-center justify-center rounded-full bg-tally shadow">
              <Check className="h-3 w-3" />
            </span>
          )}
          <span className="flex h-12 items-center justify-center overflow-hidden rounded-xl border border-line/70 bg-panel2/70 px-2">
            <span
              className={`media-contrast inline-flex max-w-full items-center truncate rounded-lg px-3 py-1.5 text-sm font-extrabold leading-none ${tpl.swatchClass}`}
            >
              Aa
            </span>
          </span>
          <span className="block pr-5">
            <span className="block truncate text-[11px] font-bold leading-tight text-white">
              {tpl.label}
            </span>
            <span className="mt-0.5 block truncate text-[10px] leading-tight text-faint">
              {tpl.hint}
            </span>
          </span>
        </button>
      );
    })}
  </div>
);

/* ─────────────────────────────────────────────────────────────
   Video framing picker
   ───────────────────────────────────────────────────────────── */

export const LayoutPicker: React.FC<{
  clipId: number;
  value: ClipLayout;
  committed?: ClipLayout;
  version: string;
  onChange: (value: ClipLayout) => void;
}> = ({ clipId, value, committed, version, onChange }) => (
  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
    {CLIP_LAYOUT_OPTIONS.map((option) => {
      const selected = value === option.value;
      return (
        <button
          key={option.value}
          type="button"
          title={option.label}
          aria-pressed={selected}
          onClick={() => onChange(option.value)}
          className={`group relative overflow-hidden rounded-2xl border text-left transition-all ${
            selected
              ? 'border-tally ring-2 ring-tally/25'
              : 'border-line bg-ink/50 hover:border-lineS'
          }`}
        >
          <div className="relative">
            <LayoutPreviewThumb clipId={clipId} layout={option.value} version={version} className="h-24" />
            <span className="media-contrast absolute left-1.5 top-1.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[9px] font-bold tabular-nums text-white">
              {clipLayoutAspect(option.value)}
            </span>
            {selected && (
              <span className="button-contrast absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-tally shadow">
                <Check className="h-3 w-3" />
              </span>
            )}
          </div>
          <div
            className={`flex items-center justify-between gap-1.5 border-t px-2.5 py-2 ${
              selected ? 'border-tally/25 bg-tally/[0.06]' : 'border-line bg-panel2/40'
            }`}
          >
            <span className="truncate text-[10px] font-bold leading-tight text-white">
              {option.short}
            </span>
            {committed === option.value && (
              <span className="shrink-0 text-[9px] font-semibold uppercase tracking-wide text-faint">
                Current
              </span>
            )}
          </div>
        </button>
      );
    })}
  </div>
);

/* ─────────────────────────────────────────────────────────────
   Finishing edits picker (premade visual + sound edits)
   ───────────────────────────────────────────────────────────── */

export const EditTemplatePicker: React.FC<{
  value: EditStyle | null;
  committed?: EditStyle | null;
  onChange: (value: EditStyle | null) => void;
}> = ({ value, committed, onChange }) => {
  const [preview, setPreview] = useState<EditTemplateOption | null>(null);

  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
        {EDIT_TEMPLATES.map((tpl) => {
          const selected = value === tpl.key;
          return (
            <button
              key={tpl.key}
              type="button"
              title={`${tpl.name} — ${tpl.tagline}`}
              aria-pressed={selected}
              onClick={() => {
                onChange(tpl.key);
                setPreview(tpl);
              }}
              className={`group relative overflow-hidden rounded-2xl border text-left transition-all ${
                selected
                  ? 'border-tally ring-2 ring-tally/25'
                  : 'border-line bg-ink/50 hover:border-lineS'
              }`}
            >
              <div className="relative aspect-[9/14] overflow-hidden bg-ink">
                <img
                  src={tpl.poster}
                  alt=""
                  loading="lazy"
                  className="h-full w-full object-cover object-top transition-transform duration-300 group-hover:scale-[1.03]"
                />
                <span className="media-contrast absolute inset-0 flex items-center justify-center bg-black/20 transition-colors group-hover:bg-black/35">
                  <span className="flex h-9 w-9 items-center justify-center rounded-full bg-black/70 text-white ring-1 ring-white/30">
                    <Play className="ml-0.5 h-4 w-4 fill-current" />
                  </span>
                </span>
                <span className="media-contrast absolute left-1.5 top-1.5 inline-flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-white">
                  <Clapperboard className="h-2.5 w-2.5" />
                  Edit
                </span>
                {selected && (
                  <span className="button-contrast absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-tally shadow">
                    <Check className="h-3 w-3" />
                  </span>
                )}
              </div>
              <div
                className={`space-y-0.5 border-t px-2.5 py-2 ${
                  selected ? 'border-tally/25 bg-tally/[0.06]' : 'border-line bg-panel2/40'
                }`}
              >
                <div className="flex items-center justify-between gap-1.5">
                  <span className="truncate text-[11px] font-bold leading-tight text-white">
                    {tpl.name}
                  </span>
                  {committed === tpl.key && (
                    <span className="shrink-0 text-[9px] font-semibold uppercase tracking-wide text-faint">
                      Current
                    </span>
                  )}
                </div>
                <p className="line-clamp-2 text-[10px] leading-snug text-faint">{tpl.tagline}</p>
              </div>
            </button>
          );
        })}
      </div>

      <button
        type="button"
        onClick={() => onChange(null)}
        aria-pressed={value === null}
        className={`inline-flex w-full items-center justify-center gap-1.5 rounded-xl border px-3 py-2 text-[11px] font-semibold transition-colors ${
          value === null
            ? 'border-lineS bg-panel2 text-white'
            : 'border-line bg-ink/40 text-dim hover:border-lineS hover:text-white'
        }`}
      >
        <RotateCcw className="h-3 w-3" />
        No finishing edit (clean)
      </button>

      <Modal
        open={!!preview}
        onClose={() => setPreview(null)}
        title={preview ? `${preview.name} — edit preview` : 'Edit preview'}
        description={
          preview
            ? 'Sample clip showing the finishing pass. Sound effects are included; unmute the player to hear them.'
            : undefined
        }
        width="max-w-2xl"
        footer={
          <>
            <button
              type="button"
              onClick={() => setPreview(null)}
              className="rounded-xl border border-line bg-panel px-4 py-2 text-xs font-semibold text-dim hover:text-white"
            >
              Close
            </button>
            {preview && (
              <button
                type="button"
                onClick={() => {
                  onChange(preview.key);
                  setPreview(null);
                }}
                className="button-contrast inline-flex items-center gap-1.5 rounded-xl bg-tally px-4 py-2 text-xs font-bold text-white hover:bg-tally-dim"
              >
                <Check className="h-3.5 w-3.5" />
                Use {preview.name}
              </button>
            )}
          </>
        }
      >
        {preview && (
          <div className="grid gap-5 sm:grid-cols-[230px_minmax(0,1fr)]">
            <div className="overflow-hidden rounded-2xl border border-line bg-black">
              <video
                key={preview.demo}
                src={preview.demo}
                poster={preview.poster}
                controls
                autoPlay
                loop
                playsInline
                muted
                className="aspect-[9/16] w-full object-cover"
              />
            </div>
            <div className="min-w-0 space-y-4">
              <div>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-tally/25 bg-tally/10 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-tally">
                  <Clapperboard className="h-3 w-3" />
                  {preview.name}
                </span>
                <h3 className="mt-3 font-display text-lg font-bold tracking-tight text-white">
                  {preview.tagline}
                </h3>
                <p className="mt-2 text-xs leading-relaxed text-dim">{preview.description}</p>
              </div>
              <div className="rounded-xl border border-line bg-ink/60 p-3">
                <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-faint">Best for</p>
                <p className="mt-1 text-xs font-medium text-white">{preview.bestFor}</p>
              </div>
              <div className="rounded-xl border border-line bg-ink/60 p-3">
                <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-faint">How to apply</p>
                <p className="mt-1 text-xs leading-relaxed text-dim">
                  Keep this edit selected, close the preview, then press{' '}
                  <span className="font-semibold text-white">Apply &amp; re-render</span> to render it
                  onto the active clip.
                </p>
              </div>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

/* ─────────────────────────────────────────────────────────────
   Ready-to-post score breakdown
   ───────────────────────────────────────────────────────────── */

export const ScoreBreakdown: React.FC<{ clip: Clip; readyScore: number }> = ({ clip, readyScore }) => {
  const metrics: { label: string; value: number }[] = [];
  const hook = clip.hook_score ?? clip.excitement_score;
  const audio = clip.audio_clarity_score ?? clip.clarity_score;
  if (typeof hook === 'number') metrics.push({ label: 'Hook', value: hook });
  if (typeof audio === 'number') metrics.push({ label: 'Audio', value: audio });
  if (typeof clip.pacing_score === 'number') metrics.push({ label: 'Pacing', value: clip.pacing_score });

  const chip =
    readyScore >= 88
      ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
      : readyScore >= 78
        ? 'border-amber-200 bg-amber-50 text-amber-800'
        : 'border-rose-200 bg-rose-50 text-rose-800';

  return (
    <div className="rounded-2xl border border-line bg-ink/60 p-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-faint">Ready to post</p>
          <p className="mt-1 font-display text-3xl font-bold leading-none tracking-tight text-white">
            {readyScore}
            <span className="ml-1 font-sans text-xs font-medium text-faint">/ 100</span>
          </p>
        </div>
        <span className={`flex h-9 w-9 items-center justify-center rounded-xl border ${chip}`}>
          <Gauge className="h-4 w-4" />
        </span>
      </div>

      {metrics.length > 0 && (
        <div className="mt-4 space-y-2.5">
          {metrics.map((m) => {
            const clamped = Math.max(0, Math.min(100, Math.round(m.value)));
            const bar =
              clamped >= 88 ? 'bg-emerald-500' : clamped >= 78 ? 'bg-amber-500' : 'bg-rose-500';
            return (
              <div key={m.label} className="flex items-center gap-3">
                <span className="w-12 shrink-0 text-[10px] font-bold uppercase tracking-wider text-faint">
                  {m.label}
                </span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-raise">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${bar}`}
                    style={{ width: `${clamped}%` }}
                  />
                </div>
                <span className="w-7 shrink-0 text-right text-[11px] font-bold tabular-nums text-white">
                  {clamped}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
