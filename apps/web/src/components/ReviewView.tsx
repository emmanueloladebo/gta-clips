import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  Check,
  X,
  Clock,
  Loader2,
  RefreshCw,
  Trash2,
  LayoutTemplate,
  Video,
  CheckCheck,
  Inbox,
  ChevronLeft,
  ChevronRight,
  Download,
  Play,
  Copy,
  FileText,
  Type,
  Palette,
  SlidersHorizontal,
  Info,
  Gauge,
} from 'lucide-react';
import {
  Clip,
  ClipLayout,
  CLIP_LAYOUT_OPTIONS,
  HeadlineStyle,
  HEADLINE_STYLE_OPTIONS,
  clipLayoutLabel,
  clipLayoutAspect,
} from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { scoreTone, ScoreFilterKey, SCORE_FILTERS, matchesScoreFilter } from '../score';
import { Badge, cardCls, textareaCls, labelCls } from '../ui';
import type { Tone } from '../ui';

interface ReviewViewProps {
  clips: Clip[];
  initialClipId?: number | null;
  isAdmin?: boolean;
  onReviewClip: (id: number, action: 'approve' | 'reject', meta?: any) => Promise<void>;
  onReRenderClip?: (
    id: number,
    headline: string,
    caption?: string,
    tags?: string,
    layout?: string,
    headlineStyle?: string,
  ) => Promise<any>;
  onBulkReRenderClips?: (ids: number[], layout: string) => Promise<{ queued_count: number; message: string }>;
  onDeleteClips: (ids: number[]) => Promise<{ deleted_count: number; deleted_ids: number[]; not_found_ids: number[] }>;
  onBulkApproveClips?: (ids: number[]) => Promise<{
    approved_count: number;
    approved_ids: number[];
    blocked_ids: number[];
    not_found_ids: number[];
  }>;
}

type FilterKey = 'pending_review' | 'approved' | 'published' | 'rejected' | 'all';
type InspectorTab = 'copy' | 'style' | 'details';

const STATUS_META: Record<Exclude<FilterKey, 'all'>, { label: string; dot: string; tone: Tone }> = {
  pending_review: { label: 'Pending', dot: 'bg-amber-400', tone: 'warn' },
  approved: { label: 'Approved', dot: 'bg-emerald-400', tone: 'ok' },
  published: { label: 'Published', dot: 'bg-sky-400', tone: 'info' },
  rejected: { label: 'Rejected', dot: 'bg-rose-400', tone: 'danger' },
};

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: 'pending_review', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'published', label: 'Published' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'all', label: 'All' },
];

const MAX_BULK_DOWNLOAD = 40;
const DEFAULT_HEADLINE_STYLE: HeadlineStyle = 'white_card';

/**
 * Stable media version per clip. Changes when the file is re-rendered, so
 * cached thumbnails/proxies refresh without forcing a re-download on every visit.
 */
const clipMediaVersion = (clip: Clip): string =>
  `${clip.file_size_bytes || 0}-${clip.clip_layout || 'square'}`;

const REJECT_REASONS = [
  'Not a good moment',
  'Out of context',
  'Cuts off mid-thought',
  'Wrong speaker',
  'No hook / boring',
  'Poor audio',
];

const formatDuration = (sec: number) => {
  const total = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
};

const formatSize = (bytes: number) => {
  if (!bytes || bytes <= 0) return '—';
  const mb = bytes / (1024 * 1024);
  return `${mb.toFixed(1)} MB`;
};

const LayoutPreviewThumb: React.FC<{ clipId: number; layout: string; version: string }> = ({ clipId, layout, version }) => {
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const src = `${api.clipLayoutPreviewFrameUrl(clipId, layout)}?v=${encodeURIComponent(version)}`;
  useEffect(() => {
    setStatus('loading');
  }, [src]);
  const landscape = layout === 'switch_default';
  return (
    <div className={`relative flex ${landscape ? 'aspect-video' : 'aspect-[9/16]'} w-full items-center justify-center bg-ink`}>
      {status === 'loading' && <Loader2 className="h-4 w-4 animate-spin text-faint" />}
      {status === 'error' && <LayoutTemplate className="h-4 w-4 text-faint" />}
      <img
        src={src}
        alt={`${layout} layout preview`}
        loading="lazy"
        onLoad={() => setStatus('ready')}
        onError={() => setStatus('error')}
        className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-300 ${
          status === 'ready' ? 'opacity-100' : 'opacity-0'
        }`}
      />
    </div>
  );
};

const ScoreBar: React.FC<{ label: string; value: number }> = ({ label, value }) => {
  const clamped = Math.max(0, Math.min(100, Math.round(value)));
  const barColor =
    clamped >= 88 ? 'bg-emerald-400' : clamped >= 78 ? 'bg-amber-400' : 'bg-rose-400';
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[10px]">
        <span className="font-semibold uppercase tracking-wider text-faint">{label}</span>
        <span className="font-bold tabular-nums text-white">{clamped}</span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink">
        <div className={`h-full rounded-full transition-all duration-300 ${barColor}`} style={{ width: `${clamped}%` }} />
      </div>
    </div>
  );
};

export const ReviewView: React.FC<ReviewViewProps> = ({
  clips,
  initialClipId,
  isAdmin = true,
  onReviewClip,
  onReRenderClip,
  onBulkReRenderClips,
  onDeleteClips,
  onBulkApproveClips,
}) => {
  const feedback = useFeedback();
  const [selectedClipId, setSelectedClipId] = useState<number | null>(initialClipId || clips[0]?.id || null);
  const [selectedClipIds, setSelectedClipIds] = useState<number[]>([]);
  const [filter, setFilter] = useState<FilterKey>(initialClipId ? 'all' : 'pending_review');
  const [scoreFilter, setScoreFilter] = useState<ScoreFilterKey>('all');
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('copy');

  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editTags, setEditTags] = useState('');
  const [editLayout, setEditLayout] = useState<ClipLayout>('square');
  const [editHeadlineStyle, setEditHeadlineStyle] = useState<HeadlineStyle>(DEFAULT_HEADLINE_STYLE);
  const [savedHeadlineStyle, setSavedHeadlineStyle] = useState<HeadlineStyle>(DEFAULT_HEADLINE_STYLE);

  const [bulkLayout, setBulkLayout] = useState<ClipLayout>('square');
  const [isBulkRendering, setIsBulkRendering] = useState(false);
  const [bulkStatusMsg, setBulkStatusMsg] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isReRendering, setIsReRendering] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isBulkApproving, setIsBulkApproving] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [videoLoading, setVideoLoading] = useState(true);
  const [playerActive, setPlayerActive] = useState(false);
  const playerRef = useRef<HTMLVideoElement | null>(null);
  const [draftFailed, setDraftFailed] = useState(false);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const [rejectNote, setRejectNote] = useState('');

  const counts = useMemo(() => {
    const base = { pending_review: 0, approved: 0, published: 0, rejected: 0, all: clips.length };
    for (const c of clips) {
      if (c.approval_status in base) base[c.approval_status as Exclude<FilterKey, 'all'>] += 1;
    }
    return base;
  }, [clips]);

  const filteredClips = clips.filter(
    (c) => (filter === 'all' ? true : c.approval_status === filter) && matchesScoreFilter(c.score, scoreFilter),
  );

  const activeClip = filteredClips.find((c) => c.id === selectedClipId) || filteredClips[0];
  const activeIdx = activeClip ? filteredClips.findIndex((c) => c.id === activeClip.id) : -1;
  const activeStatus = (activeClip?.approval_status ?? 'pending_review') as Exclude<FilterKey, 'all'>;
  const activeStatusMeta = STATUS_META[activeStatus] ?? STATUS_META.pending_review;
  const visibleClipIds = filteredClips.map((clip) => clip.id);
  const allVisibleSelected = visibleClipIds.length > 0 && visibleClipIds.every((id) => selectedClipIds.includes(id));

  const committedLayout = (activeClip?.clip_layout as ClipLayout) || 'square';
  const draftActive = !!activeClip && editLayout !== committedLayout;
  const showDraft = draftActive && !draftFailed;
  const activeMediaVersion = activeClip ? clipMediaVersion(activeClip) : '0';
  // Only the active clip needs a per-session cache buster after re-render; the
  // queue thumbnails stay stable so approving/re-rendering does not re-download them.
  const activePreviewVersion = `${activeMediaVersion}-${refreshNonce}`;
  const draftFrameUrl = activeClip
    ? `${api.clipLayoutPreviewFrameUrl(activeClip.id, editLayout)}?v=${encodeURIComponent(activePreviewVersion)}`
    : '';
  const draftClipUrl = activeClip
    ? `${api.clipLayoutPreviewClipUrl(activeClip.id, editLayout)}?v=${encodeURIComponent(activePreviewVersion)}`
    : '';
  const previewKey = activeClip
    ? `video-${activeClip.id}-${showDraft ? `draft-${editLayout}` : 'full'}-${activePreviewVersion}`
    : 'none';
  const previewLayout = (showDraft ? editLayout : committedLayout) as ClipLayout;
  const landscapePreview = previewLayout === 'switch_default';

  const hasUnsavedVisualChange = !!activeClip && (
    editTitle.trim() !== (activeClip.title || '').trim() ||
    editLayout !== committedLayout ||
    editHeadlineStyle !== savedHeadlineStyle
  );

  useEffect(() => {
    if (initialClipId) {
      setSelectedClipId(initialClipId);
      setFilter('all');
    }
  }, [initialClipId]);

  useEffect(() => {
    setSelectedClipIds([]);
  }, [filter, scoreFilter]);

  useEffect(() => {
    if (activeClip) {
      setEditTitle(activeClip.title);
      setEditDescription(activeClip.description || '');
      setEditTags(activeClip.tags || '');
      setEditLayout((activeClip.clip_layout as ClipLayout) || 'square');
      setRejectOpen(false);
      setRejectReason('');
      setRejectNote('');
      api.markClipViewed(activeClip.id);
    }
  }, [activeClip?.id, activeClip?.title, activeClip?.clip_layout]);

  // Headline template selection is per-clip; reset it when moving to another clip.
  useEffect(() => {
    setEditHeadlineStyle(DEFAULT_HEADLINE_STYLE);
    setSavedHeadlineStyle(DEFAULT_HEADLINE_STYLE);
  }, [activeClip?.id]);

  useEffect(() => {
    setDraftFailed(false);
  }, [editLayout, activeClip?.id, activeMediaVersion]);

  useEffect(() => {
    setVideoLoading(true);
    setPlayerActive(false);
  }, [previewKey]);

  const handleSelectClip = (clip: Clip) => {
    setSelectedClipId(clip.id);
    setEditTitle(clip.title);
    setEditDescription(clip.description || '');
    setEditTags(clip.tags || '');
    setEditLayout((clip.clip_layout as ClipLayout) || 'square');
    setEditHeadlineStyle(DEFAULT_HEADLINE_STYLE);
    setSavedHeadlineStyle(DEFAULT_HEADLINE_STYLE);
  };

  const goToStep = (delta: number) => {
    if (activeIdx < 0 || filteredClips.length === 0) return;
    const nextIdx = Math.max(0, Math.min(filteredClips.length - 1, activeIdx + delta));
    if (filteredClips[nextIdx]) handleSelectClip(filteredClips[nextIdx]);
  };

  const goToNextClip = () => {
    if (activeIdx < 0) return;
    const next = filteredClips[activeIdx + 1];
    if (next) handleSelectClip(next);
    else setSelectedClipId(null);
  };

  const handleReRender = async () => {
    if (!activeClip || !onReRenderClip) return;
    const headline = editTitle.trim() || activeClip.title;
    if (!headline) return;
    setIsReRendering(true);
    try {
      const updated = await onReRenderClip(
        activeClip.id,
        headline,
        editDescription || activeClip.description || '',
        editTags || activeClip.tags || '',
        editLayout,
        editHeadlineStyle,
      );
      setSavedHeadlineStyle(editHeadlineStyle);
      setRefreshNonce(Date.now());
      feedback.success('Clip re-rendered with your updated headline & style.');
      if (updated) {
        setEditTitle(updated.title);
        if (updated.description) setEditDescription(updated.description);
        if (updated.tags) setEditTags(updated.tags);
        if (updated.clip_layout) setEditLayout(updated.clip_layout as ClipLayout);
      }
    } catch (err: any) {
      feedback.error(err.message || 'Failed to re-render clip');
    } finally {
      setIsReRendering(false);
    }
  };

  const handleApprove = async (advance = false) => {
    if (!activeClip) return;
    setIsProcessing(true);
    try {
      await onReviewClip(activeClip.id, 'approve', {
        custom_title: editTitle || activeClip.title,
        custom_description: editDescription || activeClip.description,
        custom_tags: editTags || activeClip.tags,
      });
      if (advance) goToNextClip();
    } catch (err: any) {
      feedback.error(err.message || 'Approval failed');
    } finally {
      setIsProcessing(false);
    }
  };

  const submitReject = async (advance = false) => {
    if (!activeClip) return;
    const reason = [rejectReason, rejectNote.trim()].filter(Boolean).join(' — ');
    setIsProcessing(true);
    try {
      await onReviewClip(activeClip.id, 'reject', { rejection_reason: reason || undefined });
      setRejectOpen(false);
      setRejectReason('');
      setRejectNote('');
      if (advance) goToNextClip();
    } catch (err: any) {
      feedback.error(err.message || 'Rejection failed');
    } finally {
      setIsProcessing(false);
    }
  };

  const toggleSelectAll = () => {
    setSelectedClipIds((current) =>
      allVisibleSelected
        ? current.filter((id) => !visibleClipIds.includes(id))
        : [...new Set([...current, ...visibleClipIds])],
    );
  };

  const toggleClipSelection = (id: number) => {
    setSelectedClipIds((current) =>
      current.includes(id) ? current.filter((selectedId) => selectedId !== id) : [...current, id],
    );
  };

  const handleBulkReRender = async () => {
    if (!onBulkReRenderClips || selectedClipIds.length === 0) return;
    if (selectedClipIds.length > 10) {
      feedback.info('Please select up to 10 clips at once so the server stays fast.');
      return;
    }
    setIsBulkRendering(true);
    setBulkStatusMsg(null);
    try {
      const res = await onBulkReRenderClips(selectedClipIds, bulkLayout);
      setBulkStatusMsg(`${res.message} Clips refresh automatically as each finishes.`);
      setSelectedClipIds([]);
      setRefreshNonce(Date.now());
    } catch (err: any) {
      feedback.error(err.message || 'Failed to queue bulk layout re-render');
    } finally {
      setIsBulkRendering(false);
    }
  };

  const handleBulkDownload = () => {
    if (selectedClipIds.length === 0) return;
    if (selectedClipIds.length > MAX_BULK_DOWNLOAD) {
      feedback.info(`Please download up to ${MAX_BULK_DOWNLOAD} clips at a time.`);
      return;
    }
    const link = document.createElement('a');
    link.href = api.bulkClipDownloadUrl(selectedClipIds);
    link.download = '';
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
  };

  const handleDeleteSelected = async () => {
    if (selectedClipIds.length === 0) return;
    const confirmed = await feedback.confirm({
      title: `Delete ${selectedClipIds.length} clip${selectedClipIds.length === 1 ? '' : 's'}?`,
      message: 'Their videos and thumbnails are removed permanently. This cannot be undone.',
      confirmLabel: 'Delete',
      danger: true,
    });
    if (!confirmed) return;

    setIsDeleting(true);
    try {
      const result = await onDeleteClips(selectedClipIds);
      setSelectedClipIds([]);
      if (result.not_found_ids.length > 0) {
        feedback.success(`${result.deleted_count} clips deleted. ${result.not_found_ids.length} were already unavailable.`);
      } else {
        feedback.success(`${result.deleted_count} clips deleted.`);
      }
    } catch (err: any) {
      feedback.error(err.message || 'Failed to delete selected clips');
    } finally {
      setIsDeleting(false);
    }
  };

  const handleBulkApprove = async () => {
    if (!onBulkApproveClips || selectedClipIds.length === 0) return;
    const pending = selectedClipIds.length;
    setIsBulkApproving(true);
    try {
      const result = await onBulkApproveClips(selectedClipIds);
      setSelectedClipIds([]);
      if (result.approved_count > 0) {
        feedback.success(`Approved ${result.approved_count} clip${result.approved_count === 1 ? '' : 's'}.`);
      }
      if (result.blocked_ids.length > 0) {
        feedback.error(
          `${result.blocked_ids.length} clip${result.blocked_ids.length === 1 ? '' : 's'} skipped — creator permission is not granted for that streamer.`,
        );
      }
      if (result.approved_count === 0 && result.blocked_ids.length === 0) {
        feedback.info(`Nothing to approve out of ${pending} selected.`);
      }
    } catch (err: any) {
      feedback.error(err.message || 'Bulk approval failed');
    } finally {
      setIsBulkApproving(false);
    }
  };

  const copyPostingPrompt = async (clipId: number) => {
    try {
      const data = await api.getClipPostingPrompt(clipId);
      await copyText('AI posting prompt', data.prompt);
    } catch (err: any) {
      feedback.error(err?.message || 'Could not load clip transcript prompt.');
    }
  };

  const copyText = async (label: string, value: string) => {
    const text = (value || '').trim();
    if (!text) {
      feedback.info(`${label} is empty for this clip.`);
      return;
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement('textarea');
        area.value = text;
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        document.execCommand('copy');
        area.remove();
      }
      feedback.success(`${label} copied.`);
    } catch {
      feedback.error(`Could not copy ${label.toLowerCase()}.`);
    }
  };

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)
      ) {
        return;
      }
      if (rejectOpen || isProcessing || isDeleting) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault();
        goToStep(e.key === 'ArrowRight' ? 1 : -1);
        return;
      }
      if (e.key === 'a' || e.key === 'A') {
        e.preventDefault();
        void handleApprove();
      } else if (e.key === 'r' || e.key === 'R') {
        e.preventDefault();
        setRejectOpen(true);
      } else if (e.key === 'd' || e.key === 'D') {
        e.preventDefault();
        if (activeClip) window.open(api.clipDownloadUrl(activeClip.id), '_blank', 'noopener');
      } else if (e.key === ' ') {
        // Let Space activate a focused button/link instead of toggling playback.
        if (target && (target.tagName === 'BUTTON' || target.tagName === 'A')) return;
        e.preventDefault();
        if (!playerActive) {
          setVideoLoading(true);
          setPlayerActive(true);
          return;
        }
        const video = playerRef.current;
        if (video) {
          if (video.paused) void video.play().catch(() => {});
          else video.pause();
        }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [
    filteredClips, activeClip?.id, activeIdx, rejectOpen, isProcessing, isDeleting,
    playerActive, editTitle, editDescription, editTags,
  ]);

  const readyScore = typeof activeClip?.ready_to_post_score === 'number'
    ? Math.round(activeClip.ready_to_post_score)
    : null;

  return (
    <div className="space-y-4">
      {/* ── Top Studio Header Bar ─────────────────────────────── */}
      <div className={`${cardCls} flex flex-col gap-3 p-3 sm:p-4 lg:flex-row lg:items-center lg:justify-between`}>
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-tally/15 text-tally border border-tally/25">
            <Video className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h1 className="font-display text-lg font-extrabold tracking-tight text-white leading-tight">
              Review Station
            </h1>
            <p className="text-[11px] text-dim">
              Pick a clip, style the headline, and ship — {filteredClips.length} in queue
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1 rounded-xl border border-line bg-ink p-1">
            {FILTERS.map((f) => {
              const meta = f.key === 'all' ? null : STATUS_META[f.key];
              const active = filter === f.key;
              return (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setFilter(f.key)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] font-bold transition-all ${
                    active
                      ? 'bg-panel2 text-white shadow-sm border border-lineS'
                      : 'text-dim hover:text-white border border-transparent'
                  }`}
                >
                  {meta && <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />}
                  <span>{f.label}</span>
                  <span className="tabular-nums text-[10px] text-faint">{counts[f.key]}</span>
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-1.5 rounded-xl border border-line bg-ink px-2.5 py-1">
            <Gauge className="h-3.5 w-3.5 text-tally" />
            <select
              value={scoreFilter}
              onChange={(e) => setScoreFilter(e.target.value as ScoreFilterKey)}
              className="bg-transparent text-[11px] font-bold text-white outline-none cursor-pointer"
              aria-label="Filter by score"
            >
              {SCORE_FILTERS.map((s) => (
                <option key={s.key} value={s.key} className="bg-panel text-white">
                  {s.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* ── Bulk Selection Strip (shown only when items ticked) ── */}
      {selectedClipIds.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-tally/35 bg-tally/10 px-4 py-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={toggleSelectAll}
              className="text-xs font-bold text-white underline-offset-2 hover:underline"
            >
              {selectedClipIds.length} selected · {allVisibleSelected ? 'Clear all' : 'Select all'}
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {onBulkReRenderClips && (
              <div className="flex items-center gap-1.5 rounded-xl border border-line bg-panel px-2 py-1">
                <select
                  value={bulkLayout}
                  onChange={(e) => setBulkLayout(e.target.value as ClipLayout)}
                  className="bg-transparent text-[11px] font-semibold text-white outline-none"
                >
                  {CLIP_LAYOUT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value} className="bg-panel text-white">{opt.short}</option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={handleBulkReRender}
                  disabled={isBulkRendering || selectedClipIds.length > 10}
                  className="rounded-lg bg-tally px-2.5 py-1 text-[10px] font-bold text-white hover:bg-tally-dim disabled:opacity-40"
                >
                  {isBulkRendering ? 'Queueing…' : `Apply (${selectedClipIds.length}/10)`}
                </button>
              </div>
            )}
            <button
              type="button"
              onClick={handleBulkDownload}
              disabled={isDeleting}
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel px-3 py-1.5 text-[11px] font-bold text-white hover:border-tally/50"
            >
              <Download className="h-3.5 w-3.5" /> ZIP
            </button>
            {onBulkApproveClips && (
              <button
                type="button"
                onClick={handleBulkApprove}
                disabled={isBulkApproving}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-[11px] font-bold text-emerald-300 hover:bg-emerald-500/25"
              >
                <CheckCheck className="h-3.5 w-3.5" /> {isBulkApproving ? 'Approving…' : 'Approve'}
              </button>
            )}
            {isAdmin && (
              <button
                type="button"
                onClick={handleDeleteSelected}
                disabled={isDeleting}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-[11px] font-bold text-rose-300 hover:bg-rose-500/25"
              >
                <Trash2 className="h-3.5 w-3.5" /> {isDeleting ? 'Deleting…' : 'Delete'}
              </button>
            )}
          </div>
        </div>
      )}

      {bulkStatusMsg && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs font-semibold text-emerald-300">
          {bulkStatusMsg}
        </div>
      )}

      {filteredClips.length === 0 ? (
        <div className={`${cardCls} flex flex-col items-center justify-center gap-3 px-6 py-20 text-center`}>
          <span className="flex h-14 w-14 items-center justify-center rounded-2xl border border-line bg-ink text-faint">
            <Inbox className="h-6 w-6" />
          </span>
          <h3 className="font-display text-base font-bold text-white">No clips in this view</h3>
          <p className="max-w-sm text-xs leading-relaxed text-dim">
            {scoreFilter !== 'all'
              ? 'No clips clear the selected score filter. Lower the bar to see more.'
              : filter === 'pending_review'
                ? 'All caught up. New highlights land here automatically as streams are processed.'
                : `Nothing in the ${filter.replace('_', ' ')} queue right now.`}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[290px_minmax(0,390px)_minmax(0,1fr)] lg:grid-cols-[260px_minmax(0,1fr)]">
          {/* ── PANE 1: Clip Queue (horizontal swipe on mobile, vertical rail on desktop) ── */}
          <aside className={`${cardCls} overflow-hidden lg:sticky lg:top-4`}>
            <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
              <label className="flex cursor-pointer items-center gap-2 text-[11px] font-bold text-slate-300">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAll}
                  className="h-3.5 w-3.5 cursor-pointer accent-[#FF4A2D]"
                  aria-label="Select all visible clips"
                />
                Queue ({filteredClips.length})
              </label>
              <span className="text-[10px] font-semibold text-faint tabular-nums">
                {activeIdx >= 0 ? `${activeIdx + 1} / ${filteredClips.length}` : ''}
              </span>
            </div>

            <div className="flex gap-2 overflow-x-auto p-2.5 lg:max-h-[calc(100vh-220px)] lg:flex-col lg:overflow-x-hidden lg:overflow-y-auto">
              {filteredClips.map((clip) => {
                const isActive = activeClip?.id === clip.id;
                const isChecked = selectedClipIds.includes(clip.id);
                const statusInfo = STATUS_META[clip.approval_status as Exclude<FilterKey, 'all'>];
                const clipReady = typeof clip.ready_to_post_score === 'number'
                  ? Math.round(clip.ready_to_post_score)
                  : null;
                return (
                  <div
                    key={clip.id}
                    onClick={() => handleSelectClip(clip)}
                    className={`group flex shrink-0 cursor-pointer items-start gap-2.5 rounded-xl border p-2 transition-all w-[220px] lg:w-full ${
                      isActive
                        ? 'border-tally/60 bg-tally/10 ring-1 ring-tally/30'
                        : 'border-line/70 bg-panel2/40 hover:border-lineS hover:bg-panel2'
                    }`}
                  >
                    <div className="relative h-20 w-12 shrink-0 overflow-hidden rounded-lg bg-ink border border-line">
                      <img
                        src={api.clipThumbUrl(clip.id, 180, clipMediaVersion(clip))}
                        alt=""
                        loading="lazy"
                        className="h-full w-full object-cover"
                      />
                      <span className="absolute bottom-1 right-1 rounded bg-black/80 px-1 py-0.5 text-[9px] font-bold tabular-nums text-white">
                        {formatDuration(clip.duration_seconds)}
                      </span>
                    </div>

                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="line-clamp-2 text-[11px] font-semibold leading-snug text-white">
                        {clip.title}
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {statusInfo && (
                          <span className={`h-1.5 w-1.5 rounded-full ${statusInfo.dot}`} title={statusInfo.label} />
                        )}
                        {clipReady !== null && (
                          <span className={`rounded px-1.5 py-0.5 text-[9px] font-bold tabular-nums ${
                            clipReady >= 88
                              ? 'bg-emerald-500/15 text-emerald-400'
                              : clipReady >= 78
                                ? 'bg-amber-500/15 text-amber-400'
                                : 'bg-ink text-dim'
                          }`}>
                            {clipReady} pts
                          </span>
                        )}
                        <span className="text-[9px] text-faint uppercase">{clipLayoutLabel(clip.clip_layout || 'square').split(' ')[0]}</span>
                      </div>
                    </div>

                    <input
                      type="checkbox"
                      checked={isChecked}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleClipSelection(clip.id)}
                      className="mt-1 h-3.5 w-3.5 shrink-0 cursor-pointer accent-[#FF4A2D]"
                      aria-label={`Select clip ${clip.id}`}
                    />
                  </div>
                );
              })}
            </div>
          </aside>

          {/* ── PANE 2: Cinema Preview Stage + Decision Dock ─────── */}
          {activeClip && (
            <section className="space-y-3 xl:sticky xl:top-4">
              <div className={`${cardCls} overflow-hidden`}>
                {/* Preview header */}
                <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
                  <div className="flex items-center gap-2 min-w-0">
                    <Badge tone={activeStatusMeta.tone}>{activeStatusMeta.label}</Badge>
                    {showDraft && (
                      <span className="rounded-md border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-amber-300">
                        Draft preview
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => goToStep(-1)}
                      disabled={activeIdx <= 0}
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-line bg-ink text-dim hover:text-white disabled:opacity-30"
                      aria-label="Previous clip"
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => goToStep(1)}
                      disabled={activeIdx >= filteredClips.length - 1}
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-line bg-ink text-dim hover:text-white disabled:opacity-30"
                      aria-label="Next clip"
                    >
                      <ChevronRight className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                {/* Dark cinema video stage */}
                <div className="flex items-center justify-center bg-[#07090f] p-4 sm:p-5">
                  <div
                    className={`relative w-full overflow-hidden rounded-2xl border border-line bg-black shadow-2xl ${
                      landscapePreview ? 'max-w-[360px] aspect-video' : 'max-w-[260px] sm:max-w-[280px] aspect-[9/16]'
                    }`}
                  >
                    {!playerActive ? (
                      <button
                        type="button"
                        onClick={() => {
                          setVideoLoading(true);
                          setPlayerActive(true);
                        }}
                        className="group relative flex h-full w-full items-center justify-center bg-black"
                        aria-label="Play clip preview"
                      >
                        <img
                          src={
                            showDraft
                              ? draftFrameUrl
                              : api.clipThumbUrl(activeClip.id, 600, activePreviewVersion)
                          }
                          alt={activeClip.title}
                          className="h-full w-full object-cover opacity-90 transition-opacity group-hover:opacity-100"
                        />
                        <span className="absolute flex h-14 w-14 items-center justify-center rounded-full bg-tally/95 text-white shadow-xl transition-transform group-hover:scale-105">
                          <Play className="ml-0.5 h-6 w-6 fill-current" />
                        </span>
                        <span className="absolute bottom-3 left-3 rounded-lg bg-black/75 px-2 py-1 text-[10px] font-bold tabular-nums text-white backdrop-blur-sm">
                          {formatDuration(activeClip.duration_seconds)}
                        </span>
                      </button>
                    ) : (
                      <>
                        {videoLoading && (
                          <div className="absolute inset-0 z-10 flex items-center justify-center bg-black/60">
                            <Loader2 className="h-6 w-6 animate-spin text-tally" />
                          </div>
                        )}
                        <video
                          key={previewKey}
                          ref={playerRef}
                          src={
                            showDraft
                              ? draftClipUrl
                              : api.clipPreviewUrl(activeClip.id, activePreviewVersion)
                          }
                          controls
                          autoPlay
                          playsInline
                          muted={showDraft}
                          loop={showDraft}
                          preload={showDraft ? 'metadata' : 'auto'}
                          onLoadedData={() => setVideoLoading(false)}
                          onError={() => {
                            setVideoLoading(false);
                            if (showDraft) setDraftFailed(true);
                          }}
                          className="h-full w-full object-contain bg-black"
                        />
                      </>
                    )}
                  </div>
                </div>

                {/* Quick Export & Copy Bar */}
                <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-panel2/50 px-3 py-2.5">
                  <a
                    href={api.clipDownloadUrl(activeClip.id)}
                    download
                    className="button-contrast inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-tally px-3 py-2 text-[11px] font-bold transition-colors hover:bg-tally-dim"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download
                  </a>
                  <button
                    type="button"
                    onClick={() => copyPostingPrompt(activeClip.id)}
                    title="Copy full word-for-word transcript & Nigerian clipper prompt for ChatGPT/Claude"
                    className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-tally/40 bg-tally/10 px-2.5 py-2 text-[11px] font-bold text-tally transition-colors hover:bg-tally/20"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    Prompt
                  </button>
                  <button
                    type="button"
                    onClick={() => copyText('Headline', editTitle || activeClip.title)}
                    title="Copy headline"
                    className="inline-flex items-center justify-center rounded-xl border border-line bg-ink px-2.5 py-2 text-[11px] font-semibold text-dim hover:text-white"
                  >
                    <Type className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => copyText('Caption', editDescription || activeClip.description || '')}
                    title="Copy caption"
                    className="inline-flex items-center justify-center rounded-xl border border-line bg-ink px-2.5 py-2 text-[11px] font-semibold text-dim hover:text-white"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>

                {/* Primary Decision Dock */}
                <div className="border-t border-line p-3 space-y-2.5">
                  {rejectOpen ? (
                    <div className="space-y-2.5 rounded-xl border border-rose-500/30 bg-rose-500/5 p-3">
                      <p className="text-[11px] font-bold text-rose-300">Why reject this clip?</p>
                      <div className="flex flex-wrap gap-1.5">
                        {REJECT_REASONS.map((r) => (
                          <button
                            key={r}
                            type="button"
                            onClick={() => setRejectReason(rejectReason === r ? '' : r)}
                            className={`rounded-lg border px-2 py-1 text-[10px] font-semibold transition-colors ${
                              rejectReason === r
                                ? 'border-rose-400 bg-rose-500/25 text-white'
                                : 'border-line bg-ink text-dim hover:text-white'
                            }`}
                          >
                            {r}
                          </button>
                        ))}
                      </div>
                      <input
                        type="text"
                        value={rejectNote}
                        onChange={(e) => setRejectNote(e.target.value)}
                        placeholder="Optional short note…"
                        className="w-full rounded-lg border border-line bg-ink px-2.5 py-1.5 text-xs text-white outline-none focus:border-rose-400"
                      />
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setRejectOpen(false)}
                          className="flex-1 rounded-xl border border-line bg-ink py-2 text-xs font-bold text-dim hover:text-white"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          onClick={() => submitReject(true)}
                          disabled={isProcessing}
                          className="flex-1 rounded-xl bg-rose-600 py-2 text-xs font-bold text-white hover:bg-rose-500 disabled:opacity-50"
                        >
                          {isProcessing ? 'Rejecting…' : 'Confirm reject'}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() => setRejectOpen(true)}
                        disabled={isProcessing}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2.5 text-xs font-bold text-rose-300 transition-colors hover:bg-rose-500/20 disabled:opacity-40"
                      >
                        <X className="h-4 w-4" />
                        Reject
                      </button>
                      <button
                        type="button"
                        onClick={() => handleApprove(true)}
                        disabled={isProcessing}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2.5 text-xs font-bold text-white transition-colors hover:bg-emerald-500 disabled:opacity-40"
                      >
                        {isProcessing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                        Approve & Next
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* ── PANE 3: Tabbed Studio Inspector ──────────────────── */}
          {activeClip && (
            <section className={`${cardCls} overflow-hidden lg:col-span-2 xl:col-span-1`}>
              {/* Inspector tab switcher */}
              <div className="flex items-center justify-between gap-2 border-b border-line bg-panel2/60 p-2">
                <div className="flex flex-1 items-center gap-1 rounded-xl border border-line bg-ink p-1">
                  {[
                    { key: 'copy' as InspectorTab, label: 'Headline & Copy', icon: Type },
                    { key: 'style' as InspectorTab, label: 'Style & Frame', icon: Palette },
                    { key: 'details' as InspectorTab, label: 'Details', icon: Info },
                  ].map((tab) => {
                    const Icon = tab.icon;
                    const active = inspectorTab === tab.key;
                    return (
                      <button
                        key={tab.key}
                        type="button"
                        onClick={() => setInspectorTab(tab.key)}
                        className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-bold transition-all ${
                          active
                            ? 'bg-panel2 text-white border border-lineS shadow-sm'
                            : 'text-dim hover:text-white border border-transparent'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        <span className="truncate">{tab.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="p-4 sm:p-5 space-y-5">
                {/* ── TAB 1: HEADLINE & COPY ── */}
                {inspectorTab === 'copy' && (
                  <>
                    {/* Ready to Post Score Card */}
                    {readyScore !== null && (
                      <div className="rounded-2xl border border-line bg-ink/70 p-4 space-y-3">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <Gauge className="h-4 w-4 text-tally" />
                            <span className="text-[11px] font-bold uppercase tracking-wider text-white">
                              Ready to Post Score
                            </span>
                          </div>
                          <span
                            className={`rounded-full px-3 py-0.5 text-xs font-extrabold tabular-nums ${
                              readyScore >= 88
                                ? 'border border-emerald-500/35 bg-emerald-500/15 text-emerald-400'
                                : readyScore >= 78
                                  ? 'border border-amber-500/35 bg-amber-500/15 text-amber-400'
                                  : 'border border-line bg-panel text-dim'
                            }`}
                          >
                            {readyScore} / 100
                          </span>
                        </div>
                        <div className="grid grid-cols-3 gap-3">
                          <ScoreBar label="Hook" value={activeClip.hook_score ?? activeClip.excitement_score ?? 80} />
                          <ScoreBar label="Audio" value={activeClip.audio_clarity_score ?? activeClip.clarity_score ?? 80} />
                          <ScoreBar label="Pacing" value={activeClip.pacing_score ?? 80} />
                        </div>
                      </div>
                    )}

                    {/* Context summary */}
                    {activeClip.context_summary && (
                      <div className="rounded-xl border border-line bg-panel2/60 p-3.5 space-y-1">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                          What happens in this clip
                        </span>
                        <p className="text-xs leading-relaxed text-dim">{activeClip.context_summary}</p>
                      </div>
                    )}

                    {/* Headline editor */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <label className={labelCls}>
                          Headline <span className="font-normal normal-case text-faint">— burned on video</span>
                        </label>
                        <span className="text-[10px] font-semibold tabular-nums text-faint">{editTitle.length}/220</span>
                      </div>
                      <textarea
                        rows={3}
                        maxLength={220}
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        placeholder="Write a scroll-stopping headline…"
                        className={`${textareaCls} font-semibold leading-snug`}
                      />

                      {activeClip.headline_options && activeClip.headline_options.length > 0 && (
                        <div className="space-y-1.5 pt-1">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                            Alternative angles (tap to swap)
                          </span>
                          <div className="space-y-1.5">
                            {activeClip.headline_options.map((opt, idx) => (
                              <button
                                key={`${opt.angle}-${idx}`}
                                type="button"
                                onClick={() => setEditTitle(opt.text)}
                                className="w-full rounded-xl border border-line bg-ink/80 px-3 py-2 text-left text-[11px] leading-snug text-dim transition-all hover:border-tally/50 hover:text-white"
                              >
                                <span className="mr-2 inline-block rounded-md border border-line bg-panel2 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-tally">
                                  {opt.angle}
                                </span>
                                {opt.text}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Caption */}
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <label className={labelCls}>
                          Caption <span className="font-normal normal-case text-faint">— post text</span>
                        </label>
                        <span className="text-[10px] tabular-nums text-faint">{editDescription.length}/400</span>
                      </div>
                      <textarea
                        rows={3}
                        maxLength={400}
                        value={editDescription}
                        onChange={(e) => setEditDescription(e.target.value)}
                        placeholder="A natural caption for TikTok / Reels…"
                        className={textareaCls}
                      />
                    </div>

                    {/* Hashtags */}
                    <div className="space-y-1.5">
                      <label className={labelCls}>
                        Hashtags <span className="font-normal normal-case text-faint">— optional</span>
                      </label>
                      <input
                        type="text"
                        value={editTags}
                        onChange={(e) => setEditTags(e.target.value)}
                        placeholder="#add #your #tags"
                        className={`${textareaCls} font-mono`}
                      />
                    </div>
                  </>
                )}

                {/* ── TAB 2: STYLE & FRAMING ── */}
                {inspectorTab === 'style' && (
                  <>
                    {/* Headline style template picker */}
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-white">
                          <Palette className="h-3.5 w-3.5 text-tally" />
                          Headline Template
                        </span>
                        <span className="text-[10px] text-faint">2x crisp render</span>
                      </div>
                      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                        {HEADLINE_STYLE_OPTIONS.map((tpl) => {
                          const selected = editHeadlineStyle === tpl.value;
                          return (
                            <button
                              key={tpl.value}
                              type="button"
                              onClick={() => setEditHeadlineStyle(tpl.value)}
                              className={`flex flex-col items-start gap-2 rounded-2xl border p-3 text-left transition-all ${
                                selected
                                  ? 'border-tally bg-tally/10 ring-1 ring-tally/40'
                                  : 'border-line bg-ink/70 hover:border-lineS'
                              }`}
                            >
                              <div className="flex w-full items-center justify-between">
                                <span
                                  className={`inline-flex items-center rounded-lg px-2.5 py-1 text-xs font-extrabold leading-none ${tpl.swatchClass}`}
                                >
                                  Aa
                                </span>
                                {selected && (
                                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-tally text-white">
                                    <Check className="h-2.5 w-2.5" />
                                  </span>
                                )}
                              </div>
                              <div>
                                <p className="text-xs font-bold text-white leading-tight">{tpl.label}</p>
                                <p className="text-[10px] text-faint">{tpl.hint}</p>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* Video framing picker */}
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-white">
                          <SlidersHorizontal className="h-3.5 w-3.5 text-tally" />
                          Video Framing
                        </span>
                        <span className="text-[10px] text-faint">tap to preview</span>
                      </div>
                      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                        {CLIP_LAYOUT_OPTIONS.map((option) => {
                          const selected = editLayout === option.value;
                          return (
                            <button
                              type="button"
                              key={option.value}
                              onClick={() => setEditLayout(option.value)}
                              title={option.label}
                              className={`relative overflow-hidden rounded-xl border text-left transition-all ${
                                selected ? 'border-tally ring-2 ring-tally/40' : 'border-line hover:border-lineS'
                              }`}
                            >
                              <LayoutPreviewThumb clipId={activeClip.id} layout={option.value} version={activeMediaVersion} />
                              <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-2 pb-1.5 pt-5">
                                <p className="truncate text-[10px] font-bold text-white">{option.short}</p>
                              </div>
                              {selected && (
                                <span className="absolute right-1.5 top-1.5 flex h-4 w-4 items-center justify-center rounded-full bg-tally shadow">
                                  <Check className="h-2.5 w-2.5 text-white" />
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                      <p className="text-[11px] leading-relaxed text-dim">
                        {CLIP_LAYOUT_OPTIONS.find((o) => o.value === editLayout)?.desc}
                      </p>
                    </div>
                  </>
                )}

                {/* ── TAB 3: DETAILS & SHORTCUTS ── */}
                {inspectorTab === 'details' && (
                  <>
                    <div className="grid grid-cols-2 gap-2.5">
                      {[
                        { k: 'Duration', v: formatDuration(activeClip.duration_seconds) },
                        { k: 'Resolution', v: activeClip.resolution || '1080×1920' },
                        { k: 'Aspect Ratio', v: clipLayoutAspect(activeClip.clip_layout || 'square') },
                        { k: 'File Size', v: formatSize(activeClip.file_size_bytes) },
                        { k: 'Layout', v: clipLayoutLabel(activeClip.clip_layout || 'square') },
                        { k: 'AI Score', v: activeClip.score ? `${Math.round(activeClip.score)} / 100` : '—' },
                      ].map((spec) => (
                        <div key={spec.k} className="rounded-xl border border-line bg-ink/70 p-3">
                          <span className="block text-[10px] font-bold uppercase tracking-wider text-faint">{spec.k}</span>
                          <span className="mt-1 block text-xs font-bold text-white">{spec.v}</span>
                        </div>
                      ))}
                    </div>

                    <div className="rounded-2xl border border-line bg-panel2/60 p-4 space-y-2.5">
                      <div className="flex items-center gap-2 text-xs font-bold text-white">
                        <Clock className="h-3.5 w-3.5 text-tally" />
                        Keyboard Shortcuts
                      </div>
                      <div className="grid grid-cols-2 gap-2 text-[11px] text-dim">
                        <div><kbd className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-[10px] text-white">A</kbd> Approve clip</div>
                        <div><kbd className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-[10px] text-white">R</kbd> Reject clip</div>
                        <div><kbd className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-[10px] text-white">← →</kbd> Switch clip</div>
                        <div><kbd className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-[10px] text-white">D</kbd> Download</div>
                        <div><kbd className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-[10px] text-white">Space</kbd> Play / Pause</div>
                      </div>
                    </div>

                    {typeof activeClip.score === 'number' && (
                      <div className="rounded-xl border border-line bg-ink/70 p-3 flex items-center justify-between">
                        <span className="text-[11px] font-semibold text-dim">Original AI virality rating</span>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-bold tabular-nums ${scoreTone(activeClip.score)}`}
                        >
                          {Math.round(activeClip.score)}%
                        </span>
                      </div>
                    )}
                  </>
                )}

                {/* Sticky Apply / Re-render Footer inside Inspector */}
                {onReRenderClip && (
                  <div className="border-t border-line pt-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <p className="text-[11px] text-dim">
                      {hasUnsavedVisualChange
                        ? 'Changes ready — click Re-render to burn onto the video.'
                        : 'Edit headline, pick a style template, or change framing above.'}
                    </p>
                    <button
                      type="button"
                      onClick={handleReRender}
                      disabled={isReRendering}
                      className="button-contrast inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-tally px-4 py-2.5 text-xs font-bold transition-colors hover:bg-tally-dim disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${isReRendering ? 'animate-spin' : ''}`} />
                      {isReRendering ? 'Re-rendering…' : 'Apply & Re-render'}
                    </button>
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
};
