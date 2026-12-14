import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Scissors, Play, Pause, RotateCcw, Wand2, Loader2 } from 'lucide-react';
import { SegmentSearchItem, CLIP_LAYOUT_OPTIONS, ClipLayout } from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { btnGhost, btnPrimary, inputCls, selectCls } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Manual clip editor.

   A scrubber over the segment's own video with two draggable handles. The
   selection is the clip; Play previews exactly that window, so what the
   clipper hears is what gets cut.
   ───────────────────────────────────────────────────────────── */

export const MIN_CLIP_SECONDS = 30;
export const MAX_CLIP_SECONDS = 120;

/** Seconds as m:ss, used everywhere in the editor. */
export const fmtTime = (totalSeconds: number): string => {
  const safe = Math.max(0, Math.floor(totalSeconds || 0));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
};

interface ClipEditorOverlayProps {
  segment: SegmentSearchItem;
  defaultLayout?: string;
  onClose: () => void;
  onCreated: () => void;
}

export const ClipEditorOverlay: React.FC<ClipEditorOverlayProps> = ({
  segment,
  defaultLayout,
  onClose,
  onCreated,
}) => {
  const feedback = useFeedback();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const dragging = useRef<'start' | 'end' | null>(null);

  const duration = Math.max(1, Math.round(segment.duration_seconds || 0));
  const suggestedStart = Math.max(0, Math.min(
    segment.match_offset_sec ?? 0,
    Math.max(0, duration - MIN_CLIP_SECONDS),
  ));

  const [startSec, setStartSec] = useState<number>(suggestedStart);
  const [endSec, setEndSec] = useState<number>(Math.min(duration, suggestedStart + 45));
  const [headline, setHeadline] = useState<string>('');
  const [layout, setLayout] = useState<ClipLayout>((defaultLayout as ClipLayout) || 'square');
  const [playingSelection, setPlayingSelection] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [rendering, setRendering] = useState(false);
  const [videoReady, setVideoReady] = useState(false);

  const clipLength = Math.max(0, endSec - startSec);
  const tooShort = clipLength < MIN_CLIP_SECONDS;
  const tooLong = clipLength > MAX_CLIP_SECONDS;

  const pct = (value: number) => `${(value / duration) * 100}%`;

  const seekTo = useCallback((t: number) => {
    const v = videoRef.current;
    if (!v) return;
    try {
      v.currentTime = Math.max(0, Math.min(duration, t));
    } catch {
      /* metadata not ready yet */
    }
  }, [duration]);

  // Jump the player to the selection start so the clipper sees the moment
  // the clip will open on, not the beginning of the segment.
  useEffect(() => {
    if (videoReady) seekTo(startSec);
  }, [videoReady, startSec, seekTo]);

  // Stop playback at the end of the selection, so Play always previews exactly
  // the clip window rather than running on into unrelated footage.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onTime = () => {
      setCurrentTime(v.currentTime);
      if (playingSelection && v.currentTime >= endSec - 0.05) {
        v.pause();
        setPlayingSelection(false);
        v.currentTime = startSec;
      }
    };
    v.addEventListener('timeupdate', onTime);
    return () => v.removeEventListener('timeupdate', onTime);
  }, [playingSelection, endSec, startSec]);

  const togglePreview = () => {
    const v = videoRef.current;
    if (!v) return;
    if (playingSelection) {
      v.pause();
      setPlayingSelection(false);
      return;
    }
    v.currentTime = startSec;
    v.play().catch(() => undefined);
    setPlayingSelection(true);
  };

  const valueFromClientX = (clientX: number): number => {
    const track = trackRef.current;
    if (!track) return 0;
    const rect = track.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    return Math.round(ratio * duration);
  };

  const handlePointer = (which: 'start' | 'end') => (e: React.PointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    dragging.current = which;
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
  };

  const onTrackPointerMove = (e: React.PointerEvent) => {
    if (!dragging.current) return;
    const t = valueFromClientX(e.clientX);
    if (dragging.current === 'start') {
      setStartSec(Math.max(0, Math.min(t, endSec - 1)));
      seekTo(Math.max(0, Math.min(t, endSec - 1)));
    } else {
      setEndSec(Math.min(duration, Math.max(t, startSec + 1)));
      seekTo(Math.min(duration, Math.max(t, startSec + 1)));
    }
  };

  const endDrag = () => { dragging.current = null; };

  const handleTrackClick = (e: React.MouseEvent) => {
    if (dragging.current) return;
    seekTo(valueFromClientX(e.clientX));
  };

  const resetWindow = () => {
    setStartSec(suggestedStart);
    setEndSec(Math.min(duration, suggestedStart + Math.max(MIN_CLIP_SECONDS, Math.min(45, duration))));
    seekTo(suggestedStart);
  };

  const fillTranscript = () => {
    // Seed the headline with the words spoken around the match so the clipper
    // starts from something real instead of a blank box.
    const text = (segment.transcript_text || '').trim();
    if (!text) {
      feedback.info('This segment has no transcript to borrow a headline from.');
      return;
    }
    const source = segment.match_offset_sec != null ? text : text.slice(0, 140);
    const words = source.split(/\s+/).slice(0, 22).join(' ');
    setHeadline(words);
  };

  const handleRender = async () => {
    if (tooShort) {
      feedback.error(`Pick at least ${MIN_CLIP_SECONDS} seconds.`);
      return;
    }
    if (tooLong) {
      feedback.error(`Clips are capped at ${MAX_CLIP_SECONDS} seconds.`);
      return;
    }
    setRendering(true);
    try {
      const clip = await api.createManualClip(segment.id, {
        start_sec: startSec,
        end_sec: endSec,
        headline: headline.trim(),
        layout,
      });
      feedback.success('Clip cut and saved to this streamer’s collection.');
      onCreated();
      onClose();
      return clip;
    } catch (err: any) {
      feedback.error(err?.message || 'The clip could not be cut. Try a shorter window.');
    } finally {
      setRendering(false);
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const layoutOptions = useMemo(
    () => CLIP_LAYOUT_OPTIONS.filter((o) => o.value !== 'switch_default'),
    [],
  );

  const progressPct = duration > 0 ? (currentTime / duration) * 100 : 0;

  return (
    <div
      className="fixed inset-0 z-[65] flex items-start justify-center overflow-y-auto bg-black/75 p-3 backdrop-blur-sm sm:items-center sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="clip-editor-title"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line bg-panel2 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-tally/15 text-tally">
              <Scissors className="h-4 w-4" />
            </div>
            <div>
              <h2 id="clip-editor-title" className="font-display text-sm font-bold text-white">
                Clip this segment
              </h2>
              <p className="text-[11px] text-dim">
                {segment.streamer_name} · Seg #{segment.sequence_num} · {fmtTime(duration)} long
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs font-semibold text-dim hover:text-white"
          >
            Close
          </button>
        </div>

        <div className="space-y-4 p-4 sm:p-5">
          <div className="relative overflow-hidden rounded-xl border border-line bg-black">
            <video
              ref={videoRef}
              src={api.segmentStreamUrl(segment.id)}
              preload="metadata"
              playsInline
              onLoadedMetadata={() => { setVideoReady(true); seekTo(startSec); }}
              onClick={togglePreview}
              className="aspect-video w-full cursor-pointer bg-black"
            />
            <div className="absolute inset-x-0 bottom-0 h-1 bg-white/10">
              <div className="h-full bg-tally" style={{ width: `${progressPct}%` }} />
            </div>
          </div>

          {/* Selection track */}
          <div className="space-y-2">
            <div
              ref={trackRef}
              onPointerMove={onTrackPointerMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              onClick={handleTrackClick}
              className="relative h-16 w-full cursor-crosshair touch-none select-none rounded-xl border border-line bg-ink sm:h-14"
            >
              {/* selected window */}
              <div
                className="absolute inset-y-0 rounded-lg border-y-2 border-tally/80 bg-tally/15"
                style={{ left: pct(startSec), width: `${((endSec - startSec) / duration) * 100}%` }}
              />
              {/* playhead */}
              <div className="pointer-events-none absolute inset-y-0 w-px bg-white/70" style={{ left: `${progressPct}%` }} />

              {/* handles */}
              <div
                role="slider"
                aria-label="Clip start"
                aria-valuemin={0}
                aria-valuemax={duration}
                aria-valuenow={startSec}
                tabIndex={0}
                onPointerDown={handlePointer('start')}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowLeft') setStartSec((v) => Math.max(0, v - 1));
                  if (e.key === 'ArrowRight') setStartSec((v) => Math.min(endSec - 1, v + 1));
                }}
                className="absolute inset-y-0 -ml-5 flex w-10 cursor-ew-resize touch-none items-center justify-center"
                style={{ left: pct(startSec) }}
              >
                <span className="h-11 w-2.5 rounded-full bg-tally shadow sm:h-10 sm:w-2" />
              </div>
              <div
                role="slider"
                aria-label="Clip end"
                aria-valuemin={0}
                aria-valuemax={duration}
                aria-valuenow={endSec}
                tabIndex={0}
                onPointerDown={handlePointer('end')}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowLeft') setEndSec((v) => Math.max(startSec + 1, v - 1));
                  if (e.key === 'ArrowRight') setEndSec((v) => Math.min(duration, v + 1));
                }}
                className="absolute inset-y-0 -ml-5 flex w-10 cursor-ew-resize touch-none items-center justify-center"
                style={{ left: pct(endSec) }}
              >
                <span className="h-11 w-2.5 rounded-full bg-tally shadow sm:h-10 sm:w-2" />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-3">
                <span className="font-mono text-slate-300">Start {fmtTime(startSec)}</span>
                <span className="font-mono text-slate-300">End {fmtTime(endSec)}</span>
                <span className={`font-bold tabular-nums ${tooShort || tooLong ? 'text-rose-400' : 'text-emerald-400'}`}>
                  {clipLength}s
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button type="button" onClick={togglePreview} className={`${btnGhost} !px-3 !py-1.5 !text-xs`}>
                  {playingSelection ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                  {playingSelection ? 'Pause' : 'Preview'}
                </button>
                <button type="button" onClick={resetWindow} className={`${btnGhost} !px-3 !py-1.5 !text-xs`}>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reset
                </button>
              </div>
            </div>
            {(tooShort || tooLong) && (
              <p className="text-[11px] font-medium text-rose-300">
                {tooShort
                  ? `A clip must be at least ${MIN_CLIP_SECONDS}s so the moment has a setup and a payoff.`
                  : `A clip can be at most ${MAX_CLIP_SECONDS}s. Shorten the window.`}
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_200px]">
            <div>
              <label className="mb-1.5 flex items-center justify-between text-xs font-semibold text-dim">
                <span>Headline (burned on the clip)</span>
                <button
                  type="button"
                  onClick={fillTranscript}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-tally hover:underline"
                >
                  <Wand2 className="h-3 w-3" />
                  Use transcript
                </button>
              </label>
              <input
                type="text"
                value={headline}
                onChange={(e) => setHeadline(e.target.value)}
                maxLength={300}
                placeholder="Optional — leave blank for a plain cut"
                className={inputCls}
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-dim">Layout</label>
              <select value={layout} onChange={(e) => setLayout(e.target.value as ClipLayout)} className={`${selectCls} w-full`}>
                {layoutOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.short}</option>
                ))}
              </select>
            </div>
          </div>

          {segment.snippet && (
            <div className="rounded-xl border border-line bg-ink px-3 py-2 text-[11px] leading-relaxed text-dim">
              <span className="font-semibold text-slate-300">Around the match: </span>
              {segment.snippet}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line bg-panel2 px-5 py-3.5">
          <p className="text-[11px] text-faint">
            Saved to {segment.streamer_name}&apos;s collection for everyone with access.
          </p>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className={btnGhost}>Cancel</button>
            <button
              type="button"
              onClick={handleRender}
              disabled={rendering || tooShort || tooLong}
              className={btnPrimary}
            >
              {rendering ? <Loader2 className="h-4 w-4 animate-spin" /> : <Scissors className="h-4 w-4" />}
              {rendering ? 'Cutting clip…' : 'Cut & save clip'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
