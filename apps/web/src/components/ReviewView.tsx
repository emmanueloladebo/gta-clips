import React, { useState, useEffect, useMemo } from 'react';
import {
  Check,
  X,
  Clock,
  Loader2,
  RefreshCw,
  Trash2,
  LayoutTemplate,
  Eye,
  Video,
  CheckCheck,
  Inbox,
  ChevronRight,
  Download,
  Sparkles,
  Play,
  Copy,
  FileText,
  Type,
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
import { PageHeader, Badge, cardCls, selectCls, textareaCls, labelCls } from '../ui';
import type { Tone } from '../ui';

interface ReviewViewProps {
  clips: Clip[];
  initialClipId?: number | null;
  isAdmin?: boolean;
  onReviewClip: (id: number, action: 'approve' | 'reject', meta?: any) => Promise<void>;
  onReRenderClip?: (id: number, headline: string, caption?: string, tags?: string, layout?: string, headlineStyle?: string) => Promise<any>;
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

/** Quick pick reasons captured on reject; fed back to the scorer as feedback. */
const REJECT_REASONS = [
  'Not a good moment',
  'Out of context',
  'Cuts off mid-thought',
  'Wrong speaker',
  'No hook / boring',
  'Poor audio',
];

/** Small layout sample rendered by the API on demand (fast, cached). */
const LayoutPreviewThumb: React.FC<{ clipId: number; layout: string }> = ({ clipId, layout }) => {
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const landscape = layout === 'switch_default';
  return (
    <div className={`relative flex ${landscape ? 'aspect-video' : 'aspect-[9/16]'} w-full items-center justify-center bg-ink`}>
      {status === 'loading' && <Loader2 className="h-4 w-4 animate-spin text-faint" />}
      {status === 'error' && <LayoutTemplate className="h-4 w-4 text-faint" />}
      <img
        src={api.clipLayoutPreviewFrameUrl(clipId, layout)}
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

const FilterChip: React.FC<{
  active: boolean;
  dot?: string;
  label: string;
  count: number;
  onClick: () => void;
}> = ({ active, dot, label, count, onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition-colors ${
      active
        ? 'border-tally/50 bg-tally/10 text-white'
        : 'border-line bg-panel2 text-dim hover:border-lineS hover:text-white'
    }`}
  >
    {dot && <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />}
    <span>{label}</span>
    <span className={`tabular-nums ${active ? 'text-white' : 'text-faint'}`}>{count}</span>
  </button>
);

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
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editTags, setEditTags] = useState('');
  const [editLayout, setEditLayout] = useState<ClipLayout>('square');
  const [editHeadlineStyle, setEditHeadlineStyle] = useState<HeadlineStyle>('white_card');
  const [bulkLayout, setBulkLayout] = useState<ClipLayout>('square');
  const [isBulkRendering, setIsBulkRendering] = useState(false);
  const [bulkStatusMsg, setBulkStatusMsg] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isReRendering, setIsReRendering] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isBulkApproving, setIsBulkApproving] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(Date.now());
  const [videoLoading, setVideoLoading] = useState(true);
  // Click-to-play facade: no video bytes are fetched until the operator taps
  // play, so browsing clips does not download media on mobile data.
  const [playerActive, setPlayerActive] = useState(false);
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
    (c) => (filter === 'all' ? true : c.approval_status === filter) && matchesScoreFilter(c.score, scoreFilter)
  );

  const activeClip = filteredClips.find((c) => c.id === selectedClipId) || filteredClips[0];
  const activeStatus = (activeClip?.approval_status ?? 'pending_review') as Exclude<FilterKey, 'all'>;
  const visibleClipIds = filteredClips.map((clip) => clip.id);
  const allVisibleSelected = visibleClipIds.length > 0 && visibleClipIds.every((id) => selectedClipIds.includes(id));

  // Fast layout preview: show a low-res draft of a not-yet-applied layout in the phone frame.
  const committedLayout = (activeClip?.clip_layout as ClipLayout) || 'square';
  const draftActive = !!activeClip && editLayout !== committedLayout;
  const showDraft = draftActive && !draftFailed;
  const previewKey = activeClip
    ? `video-${activeClip.id}-${showDraft ? `draft-${editLayout}` : 'full'}-${refreshNonce}`
    : 'none';
  const previewLayout = (showDraft ? editLayout : committedLayout) as ClipLayout;
  const landscapePreview = previewLayout === 'switch_default';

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
  }, [activeClip?.id, activeClip?.title]);

  // Reset fallback + spinner whenever the layout candidate or clip changes.
  useEffect(() => {
    setDraftFailed(false);
  }, [editLayout, activeClip?.id]);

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
  };

  const goToNextClip = () => {
    const next = filteredClips.find((c) => c.id !== activeClip?.id);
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
        editHeadlineStyle
      );
      setRefreshNonce(Date.now());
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
    setSelectedClipIds((current) => (
      allVisibleSelected
        ? current.filter((id) => !visibleClipIds.includes(id))
        : [...new Set([...current, ...visibleClipIds])]
    ));
  };

  const toggleClipSelection = (id: number) => {
    setSelectedClipIds((current) => (
      current.includes(id) ? current.filter((selectedId) => selectedId !== id) : [...current, id]
    ));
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
    // The server answers with an attachment, so the browser saves the ZIP and
    // this page (and its selection) stays exactly as it is.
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
          `${result.blocked_ids.length} clip${result.blocked_ids.length === 1 ? '' : 's'} skipped — creator permission is not granted for that streamer.`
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

  /** Copy a clip's text to the clipboard, with a fallback for insecure origins. */
  const copyPostingPrompt = async (clipId: number) => {
    try {
      const data = await api.getClipPostingPrompt(clipId);
      await copyText('AI posting prompt', data.prompt);
      feedback.success('AI prompt + transcript copied — paste into ChatGPT or Claude!');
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

  // Keyboard shortcuts: A approve, R reject, arrow keys move, D download,
  // Space play/pause. Skipped while typing in a field or with a dialog open.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) {
        return;
      }
      if (rejectOpen || isProcessing || isDeleting) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault();
        const idx = filteredClips.findIndex((c) => c.id === activeClip?.id);
        if (idx < 0) return;
        const nextIdx = e.key === 'ArrowRight' ? Math.min(filteredClips.length - 1, idx + 1) : Math.max(0, idx - 1);
        if (filteredClips[nextIdx]) handleSelectClip(filteredClips[nextIdx]);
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
        e.preventDefault();
        setPlayerActive((v) => !v);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [
    filteredClips, activeClip?.id, rejectOpen, isProcessing, isDeleting,
    playerActive, editTitle, editDescription, editTags,
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Video}
        eyebrow="Studio"
        accent="tally"
        title="Review Station"
        subtitle="Frame, caption and approve your vertical highlights before they ship."
        actions={
          <span className="text-xs font-semibold text-faint tabular-nums">
            {filteredClips.length} clip{filteredClips.length === 1 ? '' : 's'} in view
          </span>
        }
      />

      {/* ── Filter bar ───────────────────────────────────────── */}
      <div className={`${cardCls} flex flex-col gap-3 p-3 xl:flex-row xl:items-center`}>
        <div className="flex flex-wrap items-center gap-2">
          {FILTERS.map((f) => {
            const meta = f.key === 'all' ? null : STATUS_META[f.key];
            return (
              <FilterChip
                key={f.key}
                active={filter === f.key}
                dot={meta ? meta.dot : undefined}
                label={f.label}
                count={counts[f.key]}
                onClick={() => setFilter(f.key)}
              />
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 xl:ml-auto">
          <label className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-faint">
            <Sparkles className="h-3 w-3 text-tally" />
            Score
          </label>
          <select
            value={scoreFilter}
            onChange={(e) => setScoreFilter(e.target.value as ScoreFilterKey)}
            className={selectCls}
          >
            {SCORE_FILTERS.map((s) => (
              <option key={s.key} value={s.key}>{s.label}</option>
            ))}
          </select>
        </div>
      </div>

      {filteredClips.length === 0 ? (
        <div className={`${cardCls} flex flex-col items-center justify-center gap-3 px-6 py-16 text-center`}>
          <span className="flex h-14 w-14 items-center justify-center rounded-2xl border border-line bg-ink text-faint">
            <Inbox className="h-6 w-6" />
          </span>
          <h3 className="font-display text-base font-semibold text-white">No clips here</h3>
          <p className="max-w-sm text-xs leading-relaxed text-dim">
            {scoreFilter !== 'all'
              ? 'No clips clear the selected score bar. Lower the score filter to see more.'
              : filter === 'pending_review'
                ? 'All caught up. New highlights land here the moment a capture segment is scored.'
                : `Nothing in the ${filter.replace('_', ' ')} list yet.`}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,340px)_minmax(0,1fr)]">
          {/* ── Queue ─────────────────────────────────────────── */}
          <div className={`${cardCls} overflow-hidden lg:sticky lg:top-6`}>
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-line px-4 py-3">
              <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAll}
                  disabled={isDeleting || filteredClips.length === 0}
                  className="h-3.5 w-3.5 cursor-pointer accent-[#FF4A2D]"
                  aria-label="Select all visible clips"
                />
                {selectedClipIds.length > 0 ? `${selectedClipIds.length} selected` : `All ${filteredClips.length}`}
              </label>
              <div className="flex flex-wrap items-center gap-1.5">
                {selectedClipIds.length > 0 && (
                  <button
                    type="button"
                    onClick={handleBulkDownload}
                    disabled={isDeleting}
                    title="Download the selected clips as one ZIP at full quality"
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-line bg-ink px-2.5 py-1.5 text-[11px] font-bold text-white transition-colors hover:border-tally/50 hover:text-tally disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download ZIP
                  </button>
                )}
                {isAdmin && (
                  <button
                    type="button"
                    onClick={handleDeleteSelected}
                    disabled={isDeleting || selectedClipIds.length === 0}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-bold text-rose-400 transition-colors hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    {isDeleting ? 'Deleting…' : 'Delete'}
                  </button>
                )}
                {onBulkApproveClips && (
                  <button
                    type="button"
                    onClick={handleBulkApprove}
                    disabled={isBulkApproving || selectedClipIds.length === 0}
                    title="Approve every selected clip that is still pending"
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] font-bold text-emerald-300 transition-colors hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <CheckCheck className="h-3.5 w-3.5" />
                    {isBulkApproving ? 'Approving…' : `Approve${selectedClipIds.length > 0 ? ` (${selectedClipIds.length})` : ''}`}
                  </button>
                )}
              </div>
            </div>

            {selectedClipIds.length > 0 && onBulkReRenderClips && (
              <div className="space-y-2 border-b border-line bg-ink/60 px-3 py-2.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-bold text-slate-300">Bulk layout change</span>
                  <span className={selectedClipIds.length > 10 ? 'font-bold text-rose-400' : 'text-faint'}>
                    {selectedClipIds.length}/10 max
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={bulkLayout}
                    onChange={(e) => setBulkLayout(e.target.value as ClipLayout)}
                    className={`${selectCls} min-w-0 flex-1`}
                  >
                    {CLIP_LAYOUT_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.short}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleBulkReRender}
                    disabled={isBulkRendering || selectedClipIds.length > 10}
                    className="button-contrast inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-tally px-3 py-2 text-[11px] font-bold transition-colors hover:bg-tally-dim disabled:opacity-40"
                  >
                    <RefreshCw className={`h-3 w-3 ${isBulkRendering ? 'animate-spin' : ''}`} />
                    {isBulkRendering ? 'Queuing…' : `Render (${selectedClipIds.length})`}
                  </button>
                </div>
              </div>
            )}

            {bulkStatusMsg && (
              <div className="border-b border-line bg-emerald-500/10 px-3 py-2 text-[11px] font-medium text-emerald-300">
                {bulkStatusMsg}
              </div>
            )}

            <div className="max-h-[300px] space-y-1.5 overflow-y-auto p-2 lg:max-h-[760px]">
              {filteredClips.map((clip) => {
                const isActive = activeClip?.id === clip.id;
                const meta = STATUS_META[clip.approval_status as Exclude<FilterKey, 'all'>];
                const checked = selectedClipIds.includes(clip.id);

                return (
                  <div
                    key={clip.id}
                    onClick={() => handleSelectClip(clip)}
                    className={`group relative flex cursor-pointer gap-3 rounded-2xl border p-2.5 transition-colors ${
                      isActive ? 'border-tally/50 bg-tally/[0.07]' : 'border-transparent hover:border-line hover:bg-panel2'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onClick={(event) => event.stopPropagation()}
                      onChange={() => toggleClipSelection(clip.id)}
                      disabled={isDeleting}
                      aria-label={`Select clip: ${clip.title}`}
                      className="absolute right-3 top-3 z-10 h-3.5 w-3.5 cursor-pointer accent-[#FF4A2D]"
                    />

                    <div
                      className={`relative h-[84px] shrink-0 overflow-hidden rounded-xl border border-line bg-ink ${
                        clipLayoutAspect(clip.clip_layout) === '16:9' ? 'w-[150px]' : 'w-[58px]'
                      }`}
                    >
                      <img
                        src={api.clipThumbUrl(clip.id, 160, clip.file_size_bytes)}
                        alt="thumbnail"
                        loading="lazy"
                        decoding="async"
                        className="h-full w-full object-cover"
                        onError={(e) => {
                          if (clip.r2_thumbnail_url && e.currentTarget.src !== clip.r2_thumbnail_url) {
                            e.currentTarget.src = clip.r2_thumbnail_url;
                          }
                        }}
                      />
                      <span className="absolute bottom-1 right-1 rounded bg-black/85 px-1 py-0.5 text-[9px] font-bold tabular-nums text-white">
                        {Math.round(clip.duration_seconds)}s
                      </span>
                    </div>

                    <div className="flex min-w-0 flex-1 flex-col justify-between py-0.5 pr-5">
                      <div className="space-y-1.5">
                        <Badge tone={meta.tone} dot={meta.dot}>{meta.label}</Badge>
                        <h4 className="line-clamp-2 text-xs font-semibold leading-snug text-white">{clip.title}</h4>
                      </div>
                      <div className="flex items-center justify-between pt-1.5 text-[10px] text-faint">
                        <span className="truncate">{clipLayoutLabel(clip.clip_layout)}</span>
                        <span className="flex shrink-0 items-center gap-1.5 pl-2">
                          {typeof clip.score === 'number' && (
                            <span
                              className={`inline-flex items-center gap-0.5 rounded-full border px-1.5 py-0.5 font-bold tabular-nums ${scoreTone(clip.score)}`}
                              title={`AI virality score ${Math.round(clip.score)}/100`}
                            >
                              <Sparkles className="h-2.5 w-2.5" />
                              {Math.round(clip.score)}
                            </span>
                          )}
                          <ChevronRight className={`h-3.5 w-3.5 shrink-0 transition-opacity ${isActive ? 'text-tally opacity-100' : 'opacity-0 group-hover:opacity-60'}`} />
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* ── Studio ────────────────────────────────────────── */}
          {activeClip && (
            <div className={`${cardCls} overflow-hidden`}>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-panel2/50 px-5 py-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={STATUS_META[activeStatus].tone} dot={STATUS_META[activeStatus].dot}>
                      {STATUS_META[activeStatus].label}
                    </Badge>
                    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-faint">
                      <Clock className="h-3 w-3" /> media TTL 24h
                    </span>
                    {typeof activeClip.score === 'number' && (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold tabular-nums ${scoreTone(activeClip.score)}`}
                        title={`AI virality score ${Math.round(activeClip.score)}/100 · excitement ${Math.round(activeClip.excitement_score ?? 0)} · clarity ${Math.round(activeClip.clarity_score ?? 0)}`}
                      >
                        <Sparkles className="h-3 w-3" />
                        Score {Math.round(activeClip.score)}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 truncate text-xs text-dim" title={activeClip.title}>
                    {activeClip.title}
                  </p>
                </div>
                <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
                  <div className="flex w-full flex-wrap items-center gap-1.5 sm:w-auto">
                    <button
                      type="button"
                      onClick={() => copyText('Headline', activeClip.title)}
                      title="Copy the headline text"
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-line bg-ink px-2 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:text-white sm:flex-none"
                    >
                      <Type className="h-3 w-3" />
                      Headline
                    </button>
                    <button
                      type="button"
                      onClick={() => copyText('Caption', activeClip.description || '')}
                      title="Copy the caption text"
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-line bg-ink px-2 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:text-white sm:flex-none"
                    >
                      <Copy className="h-3 w-3" />
                      Caption
                    </button>
                    <button
                      type="button"
                      onClick={() => copyPostingPrompt(activeClip.id)}
                      title="Copy AI posting prompt & transcript (paste into ChatGPT or Claude)"
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-tally/40 bg-tally/10 px-2 py-1.5 text-[11px] font-semibold text-tally transition-colors hover:bg-tally/20 sm:flex-none"
                    >
                      <FileText className="h-3 w-3" />
                      Transcript Prompt
                    </button>
                    <button
                      type="button"
                      onClick={() => copyText('Caption and hashtags', [activeClip.description, activeClip.tags].filter(Boolean).join('\n\n'))}
                      title="Copy caption and hashtags together, ready to paste"
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-line bg-ink px-2 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:text-white sm:flex-none"
                    >
                      <Copy className="h-3 w-3" />
                      All
                    </button>
                  </div>
                  <a
                    href={api.clipDownloadUrl(activeClip.id)}
                    download
                    className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-line bg-ink px-3 py-1.5 text-[11px] font-bold text-white transition-colors hover:border-tally/50 hover:text-tally sm:flex-none"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download
                  </a>
                  <a
                    href={`/api/clips/${activeClip.id}/stream`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[11px] font-semibold text-faint transition-colors hover:text-tally"
                  >
                    Open MP4 ↗
                  </a>
                </div>
              </div>

              <div className="grid grid-cols-1 items-start gap-6 p-3 sm:p-5 xl:grid-cols-[minmax(0,280px)_minmax(0,1fr)]">
                {/* Preview */}
                <div className="flex flex-col items-center xl:sticky xl:top-4">
                  <div className={`relative mx-auto w-full ${landscapePreview ? 'max-w-[420px]' : 'max-w-[264px]'}`}>
                    <div className={`media-contrast relative flex ${landscapePreview ? 'aspect-video' : 'aspect-[9/16]'} items-center justify-center overflow-hidden rounded-[1.25rem] border border-line bg-black`}>
                      {!landscapePreview && (
                        <span className="absolute left-1/2 top-2 z-20 h-1.5 w-16 -translate-x-1/2 rounded-full bg-white/15" />
                      )}
                      {videoLoading && (showDraft || playerActive) && (
                        <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-black/70 text-slate-300">
                          <Loader2 className="h-5 w-5 animate-spin" />
                          <span className="text-[10px] font-semibold">
                            {showDraft ? 'Rendering fast preview…' : 'Loading clip…'}
                          </span>
                        </div>
                      )}
                      {!showDraft && !playerActive ? (
                        <button
                          type="button"
                          onClick={() => { setVideoLoading(true); setPlayerActive(true); }}
                          className="group absolute inset-0 flex items-center justify-center"
                          aria-label="Play clip"
                        >
                          <img
                            src={`/api/clips/${activeClip.id}/thumbnail?w=540&v=${refreshNonce}`}
                            alt=""
                            loading="eager"
                            decoding="async"
                            className="absolute inset-0 h-full w-full object-cover"
                          />
                              <span className="relative z-10 flex items-center gap-2 rounded-full bg-black/75 px-4 py-2.5 text-xs font-bold text-white transition-transform group-hover:scale-105">
                            <Play className="h-4 w-4 fill-current" />
                            Play
                          </span>
                          <span className="absolute bottom-2 left-1/2 -translate-x-1/2 text-[9px] font-semibold text-white/60">
                            Low-data preview
                          </span>
                        </button>
                      ) : (
                        <video
                          key={previewKey}
                          controls
                          playsInline
                          preload={showDraft ? 'metadata' : 'auto'}
                          autoPlay
                          muted={showDraft}
                          loop={showDraft}
                          className="h-full w-full object-cover"
                          poster={
                            showDraft
                              ? `${api.clipLayoutPreviewFrameUrl(activeClip.id, editLayout)}?v=${refreshNonce}`
                              : `/api/clips/${activeClip.id}/thumbnail?w=540&v=${refreshNonce}`
                          }
                          onLoadedData={() => setVideoLoading(false)}
                          onError={() => {
                            if (showDraft) setDraftFailed(true);
                            else setVideoLoading(false);
                          }}
                        >
                          {showDraft ? (
                            <source src={`${api.clipLayoutPreviewClipUrl(activeClip.id, editLayout)}?v=${refreshNonce}`} type="video/mp4" />
                          ) : (
                            <>
                              <source src={api.clipPreviewUrl(activeClip.id, refreshNonce)} type="video/mp4" />
                              {activeClip.r2_url && <source src={activeClip.r2_url} type="video/mp4" />}
                            </>
                          )}
                          Your browser does not support the video tag.
                        </video>
                      )}
                    </div>
                  </div>

                  {showDraft && (
                    <span className="mt-3 inline-flex items-center gap-1 rounded-full border border-tally/30 bg-tally/10 px-2 py-0.5 text-[10px] font-bold text-[#FF8A73]">
                      <Eye className="h-3 w-3" /> Fast draft — not yet applied
                    </span>
                  )}
                </div>

                {/* Details */}
                <div className="min-w-0 space-y-6">
                  {/* Publishing kit */}
                  <section className="space-y-4">
                    <div className="flex items-center gap-3">
                      <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-faint">Publishing kit</span>
                      <div className="h-px flex-1 bg-line" />
                    </div>

                    {typeof activeClip.ready_to_post_score === 'number' && (
                      <div className="rounded-xl border border-line bg-panel2/80 p-3 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                            Ready to Post score
                          </span>
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-xs font-bold tabular-nums ${
                              activeClip.ready_to_post_score >= 88
                                ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                : activeClip.ready_to_post_score >= 78
                                ? 'bg-amber-500/15 text-amber-400 border border-amber-500/30'
                                : 'bg-panel text-dim border border-line'
                            }`}
                          >
                            {Math.round(activeClip.ready_to_post_score)} / 100
                          </span>
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-[11px]">
                          <div className="rounded-lg bg-panel px-2.5 py-1.5 border border-line">
                            <span className="block text-[9px] uppercase tracking-wider text-faint">Hook</span>
                            <span className="font-bold text-white tabular-nums">{Math.round(activeClip.hook_score ?? activeClip.excitement_score ?? 80)}</span>
                          </div>
                          <div className="rounded-lg bg-panel px-2.5 py-1.5 border border-line">
                            <span className="block text-[9px] uppercase tracking-wider text-faint">Audio</span>
                            <span className="font-bold text-white tabular-nums">{Math.round(activeClip.audio_clarity_score ?? activeClip.clarity_score ?? 80)}</span>
                          </div>
                          <div className="rounded-lg bg-panel px-2.5 py-1.5 border border-line">
                            <span className="block text-[9px] uppercase tracking-wider text-faint">Pacing</span>
                            <span className="font-bold text-white tabular-nums">{Math.round(activeClip.pacing_score ?? 80)}</span>
                          </div>
                        </div>
                      </div>
                    )}

                    {activeClip.context_summary && (
                      <div className="rounded-xl border border-line bg-panel2/80 p-3 space-y-1">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                          What happens in this clip (Context)
                        </span>
                        <p className="text-xs leading-relaxed text-dim">{activeClip.context_summary}</p>
                      </div>
                    )}

                    <div>
                      <div className="flex items-center justify-between">
                        <label className={labelCls}>
                          Headline <span className="font-normal normal-case text-faint">— burned on the clip</span>
                        </label>
                        <span className="text-[10px] tabular-nums text-faint">{editTitle.length}/220</span>
                      </div>
                      <textarea
                        rows={2}
                        maxLength={220}
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        placeholder="e.g. HE TOLD HER WHY HE WOULD NEVER FORGIVE HER FOR HIDING THE TRUTH…"
                        className={`${textareaCls} mt-1.5 font-semibold`}
                      />
                      {activeClip.headline_options && activeClip.headline_options.length > 0 && (
                        <div className="mt-2 space-y-1.5">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                            Alternative angles (click to use)
                          </span>
                          <div className="space-y-1.5">
                            {activeClip.headline_options.map((opt, idx) => (
                              <button
                                key={`${opt.angle}-${idx}`}
                                type="button"
                                onClick={() => setEditTitle(opt.text)}
                                className="w-full rounded-lg border border-line bg-panel2/70 px-2.5 py-2 text-left text-[11px] leading-snug text-dim hover:border-tally/50 hover:text-white transition"
                              >
                                <span className="mr-2 inline-block rounded bg-panel px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-tally border border-line">
                                  {opt.angle}
                                </span>
                                {opt.text}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      <div className="mt-3 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-faint">
                            Headline style template
                          </span>
                          <span className="text-[10px] text-faint">applied on re-render</span>
                        </div>
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                          {HEADLINE_STYLE_OPTIONS.map((tpl) => {
                            const selected = editHeadlineStyle === tpl.value;
                            return (
                              <button
                                key={tpl.value}
                                type="button"
                                onClick={() => setEditHeadlineStyle(tpl.value)}
                                className={`flex flex-col items-start gap-1.5 rounded-xl border p-2.5 text-left transition-all ${
                                  selected
                                    ? 'border-tally bg-tally/10 ring-1 ring-tally/40'
                                    : 'border-line bg-panel2/60 hover:border-lineS'
                                }`}
                              >
                                <span
                                  className={`inline-flex items-center rounded-md px-2 py-0.5 text-[10px] font-extrabold leading-tight ${tpl.swatchClass}`}
                                >
                                  Aa
                                </span>
                                <div>
                                  <p className="text-[11px] font-bold leading-tight text-white">{tpl.label}</p>
                                  <p className="text-[9px] leading-tight text-faint">{tpl.hint}</p>
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>

                    <div>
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
                        placeholder="A scroll-stopping hook for TikTok / Reels…"
                        className={`${textareaCls} mt-1.5`}
                      />
                    </div>

                    <div>
                      <label className={labelCls}>
                        Hashtags <span className="font-normal normal-case text-faint">— optional</span>
                      </label>
                      <input
                        type="text"
                        value={editTags}
                        onChange={(e) => setEditTags(e.target.value)}
                        placeholder="#yourhashtags"
                        className={`${textareaCls} mt-1.5 font-mono`}
                      />
                    </div>
                  </section>

                  {/* Framing */}
                  <section className="space-y-3">
                    <div className="flex items-center gap-3">
                      <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-faint">Framing</span>
                      <div className="h-px flex-1 bg-line" />
                      <span className="text-[10px] text-faint">tap to preview</span>
                    </div>

                    <div className="grid grid-cols-2 items-start gap-2 sm:grid-cols-3 md:grid-cols-4">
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
                            <LayoutPreviewThumb clipId={activeClip.id} layout={option.value} />
                            <div className="absolute inset-x-0 bottom-0 bg-black/80 px-1.5 pb-1 pt-4">
                              <p className="truncate text-[9px] font-bold leading-tight text-white">{option.short}</p>
                            </div>
                            {selected && (
                              <span className="absolute right-1 top-1 flex h-4 w-4 items-center justify-center rounded-full bg-tally shadow">
                                <Check className="h-2.5 w-2.5 text-white" />
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    <p className="text-[10px] leading-relaxed text-faint">
                      {CLIP_LAYOUT_OPTIONS.find((o) => o.value === editLayout)?.desc}
                    </p>
                  </section>

                  {/* Specs */}
                  <section className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {[
                      { k: 'Layout', v: clipLayoutLabel(editLayout) },
                      { k: 'Aspect', v: clipLayoutAspect(editLayout) },
                      { k: 'Length', v: `${Math.round(activeClip.duration_seconds)}s` },
                      { k: 'Retention', v: '24h' },
                    ].map((s) => (
                      <div key={s.k} className="rounded-xl border border-line bg-ink px-3 py-2">
                        <p className="text-[9px] font-bold uppercase tracking-wider text-faint">{s.k}</p>
                        <p className="mt-0.5 truncate text-xs font-semibold text-white">{s.v}</p>
                      </div>
                    ))}
                  </section>

                  {/* Re-render */}
                  {onReRenderClip && (
                    <button
                      type="button"
                      onClick={handleReRender}
                      disabled={isReRendering || !(editTitle || activeClip.title)}
                      className="flex w-full items-center justify-center gap-2 rounded-xl border border-line bg-panel2 py-2.5 text-xs font-bold text-slate-200 transition-colors hover:border-tally/50 hover:text-white disabled:opacity-40"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${isReRendering ? 'animate-spin' : ''}`} />
                      {isReRendering ? 'Rendering new cut…' : showDraft ? 'Apply Framing & Re-render' : 'Re-render Clip'}
                    </button>
                  )}
                </div>
              </div>

              {/* Sticky action bar */}
              <div className="sticky bottom-0 border-t border-line bg-panel">
                {rejectOpen && (
                  <div className="space-y-3 border-b border-line bg-rose-500/[0.04] px-5 pb-3 pt-4">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-rose-300">
                        Why reject this clip?
                      </span>
                      <span className="text-[10px] text-faint">Teaches the AI to avoid repeats</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {REJECT_REASONS.map((r) => (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setRejectReason((prev) => (prev === r ? '' : r))}
                          className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                            rejectReason === r
                              ? 'border-rose-500/50 bg-rose-500/20 text-rose-200'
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
                      placeholder="Optional note…"
                      className="w-full rounded-lg border border-line bg-ink px-3 py-2 text-xs text-white placeholder-faint focus:border-rose-500/50 focus:outline-none"
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => submitReject(true)}
                        disabled={isProcessing}
                        className="flex items-center justify-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-4 py-2 text-xs font-bold text-rose-300 transition-colors hover:bg-rose-500/25 disabled:opacity-50"
                      >
                        <X className="h-3.5 w-3.5" />
                        Confirm reject &amp; next
                      </button>
                      <button
                        type="button"
                        onClick={() => submitReject(false)}
                        disabled={isProcessing}
                        className="rounded-xl border border-line px-3 py-2 text-xs font-bold text-dim transition-colors hover:text-white disabled:opacity-50"
                      >
                        Reject only
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRejectOpen(false);
                          setRejectReason('');
                          setRejectNote('');
                        }}
                        className="ml-auto text-[11px] font-semibold text-faint hover:text-slate-300"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
                <div className="flex flex-col items-stretch gap-2.5 px-5 py-4 sm:flex-row sm:items-center">
                  <button
                    onClick={() => setRejectOpen((open) => !open)}
                    disabled={isProcessing}
                    className={`flex items-center justify-center gap-2 rounded-xl border px-4 py-2.5 text-xs font-bold transition-colors sm:w-auto ${
                      rejectOpen
                        ? 'border-rose-500/50 bg-rose-500/15 text-rose-300'
                        : 'border-line text-dim hover:border-rose-500/40 hover:text-rose-400'
                    }`}
                  >
                    <X className="h-4 w-4" />
                    Reject
                  </button>

                  <div className="hidden flex-1 sm:block" />

                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    <button
                      onClick={() => handleApprove(true)}
                      disabled={isProcessing}
                      className="flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-xl border border-emerald-500/40 bg-ink px-4 py-2.5 text-xs font-bold text-emerald-300 transition-colors hover:bg-emerald-500/10 disabled:opacity-50 sm:flex-none"
                    >
                      <CheckCheck className="h-4 w-4" />
                      Approve &amp; Next
                    </button>

                    <button
                      onClick={() => handleApprove(false)}
                      disabled={isProcessing}
                      className="button-contrast flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-xl bg-emerald-700 px-5 py-2.5 text-xs font-bold transition-colors hover:bg-emerald-800 disabled:opacity-50 sm:flex-none"
                    >
                      <Check className="h-4 w-4" />
                      Approve &amp; Queue
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
