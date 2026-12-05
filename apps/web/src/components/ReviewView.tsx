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
} from 'lucide-react';
import { Clip, ClipLayout, CLIP_LAYOUT_OPTIONS, clipLayoutLabel } from '../types';
import { api } from '../api';
import { scoreTone, ScoreFilterKey, SCORE_FILTERS, matchesScoreFilter } from '../score';

interface ReviewViewProps {
  clips: Clip[];
  initialClipId?: number | null;
  isAdmin?: boolean;
  onReviewClip: (id: number, action: 'approve' | 'reject', meta?: any) => Promise<void>;
  onReRenderClip?: (id: number, headline: string, caption?: string, tags?: string, layout?: string) => Promise<any>;
  onBulkReRenderClips?: (ids: number[], layout: string) => Promise<{ queued_count: number; message: string }>;
  onDeleteClips: (ids: number[]) => Promise<{ deleted_count: number; deleted_ids: number[]; not_found_ids: number[] }>;
}

type FilterKey = 'pending_review' | 'approved' | 'published' | 'rejected' | 'all';

const STATUS_META: Record<Exclude<FilterKey, 'all'>, { label: string; dot: string; chip: string }> = {
  pending_review: { label: 'Pending', dot: 'bg-amber-400', chip: 'bg-amber-500/10 text-amber-300 border-amber-500/30' },
  approved: { label: 'Approved', dot: 'bg-emerald-400', chip: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30' },
  published: { label: 'Published', dot: 'bg-sky-400', chip: 'bg-sky-500/10 text-sky-300 border-sky-500/30' },
  rejected: { label: 'Rejected', dot: 'bg-rose-400', chip: 'bg-rose-500/10 text-rose-300 border-rose-500/30' },
};

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: 'pending_review', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'published', label: 'Published' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'all', label: 'All' },
];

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
  return (
    <div className="aspect-[9/16] w-full bg-vice-dark relative flex items-center justify-center">
      {status === 'loading' && <Loader2 className="w-4 h-4 text-slate-600 animate-spin" />}
      {status === 'error' && <LayoutTemplate className="w-4 h-4 text-slate-700" />}
      <img
        src={api.clipLayoutPreviewFrameUrl(clipId, layout)}
        alt={`${layout} layout preview`}
        loading="lazy"
        onLoad={() => setStatus('ready')}
        onError={() => setStatus('error')}
        className={`absolute inset-0 w-full h-full object-cover transition-opacity duration-300 ${
          status === 'ready' ? 'opacity-100' : 'opacity-0'
        }`}
      />
    </div>
  );
};

const StatChip: React.FC<{
  active: boolean;
  dot: string;
  label: string;
  count: number;
  onClick: () => void;
}> = ({ active, dot, label, count, onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className={`group flex items-center gap-2 px-3.5 py-2 rounded-xl border text-xs font-semibold transition-all ${
      active
        ? 'bg-gradient-to-r from-vice-pink/20 to-vice-purple/10 border-vice-pink/60 text-white shadow-lg shadow-vice-pink/10'
        : 'bg-vice-card border-vice-border text-slate-400 hover:text-slate-200 hover:border-slate-700'
    }`}
  >
    <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />
    <span>{label}</span>
    <span className={`ml-0.5 tabular-nums ${active ? 'text-white' : 'text-slate-500'}`}>{count}</span>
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
}) => {
  const [selectedClipId, setSelectedClipId] = useState<number | null>(initialClipId || clips[0]?.id || null);
  const [selectedClipIds, setSelectedClipIds] = useState<number[]>([]);
  const [filter, setFilter] = useState<FilterKey>(initialClipId ? 'all' : 'pending_review');
  const [scoreFilter, setScoreFilter] = useState<ScoreFilterKey>('all');
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editTags, setEditTags] = useState('');
  const [editLayout, setEditLayout] = useState<ClipLayout>('square');
  const [bulkLayout, setBulkLayout] = useState<ClipLayout>('square');
  const [isBulkRendering, setIsBulkRendering] = useState(false);
  const [bulkStatusMsg, setBulkStatusMsg] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isReRendering, setIsReRendering] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(Date.now());
  const [videoLoading, setVideoLoading] = useState(true);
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
    }
  }, [activeClip?.id, activeClip?.title]);

  // Reset fallback + spinner whenever the layout candidate or clip changes.
  useEffect(() => {
    setDraftFailed(false);
  }, [editLayout, activeClip?.id]);

  useEffect(() => {
    setVideoLoading(true);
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
        editLayout
      );
      setRefreshNonce(Date.now());
      if (updated) {
        setEditTitle(updated.title);
        if (updated.description) setEditDescription(updated.description);
        if (updated.tags) setEditTags(updated.tags);
        if (updated.clip_layout) setEditLayout(updated.clip_layout as ClipLayout);
      }
    } catch (err: any) {
      alert(err.message || 'Failed to re-render clip');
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
      alert(err.message || 'Approval failed');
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
      alert(err.message || 'Rejection failed');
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
      alert('Please select up to 10 clips at once so the server stays fast.');
      return;
    }
    setIsBulkRendering(true);
    setBulkStatusMsg(null);
    try {
      const res = await onBulkReRenderClips(selectedClipIds, bulkLayout);
      setBulkStatusMsg(`${res.message} Clips will refresh automatically as each finishes.`);
      setSelectedClipIds([]);
      setRefreshNonce(Date.now());
    } catch (err: any) {
      alert(err.message || 'Failed to queue bulk layout re-render');
    } finally {
      setIsBulkRendering(false);
    }
  };

  const handleDeleteSelected = async () => {
    if (selectedClipIds.length === 0) return;
    const confirmed = window.confirm(
      `Permanently delete ${selectedClipIds.length} selected clip${selectedClipIds.length === 1 ? '' : 's'} and their media?`
    );
    if (!confirmed) return;

    setIsDeleting(true);
    try {
      const result = await onDeleteClips(selectedClipIds);
      setSelectedClipIds([]);
      if (result.not_found_ids.length > 0) {
        alert(`${result.deleted_count} clips deleted. ${result.not_found_ids.length} were already unavailable.`);
      } else {
        alert(`${result.deleted_count} clips deleted.`);
      }
    } catch (err: any) {
      alert(err.message || 'Failed to delete selected clips');
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* ── Header ───────────────────────────────────────────── */}
      <div>
        <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-vice-cyan">
          <Video className="w-3.5 h-3.5" />
          Studio
        </div>
        <h1 className="mt-1 text-2xl font-black text-white tracking-tight">Clip Review Station</h1>
        <p className="text-xs text-slate-400">
          Frame, caption and approve your 9:16 highlights before they go live.
        </p>
      </div>

      {/* ── Filters ──────────────────────────────────────────── */}
      <div className="rounded-2xl bg-vice-card border border-vice-border p-3 flex flex-col xl:flex-row xl:items-center gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {FILTERS.map((f) => {
            const meta = f.key === 'all' ? null : STATUS_META[f.key];
            return (
              <StatChip
                key={f.key}
                active={filter === f.key}
                dot={meta ? meta.dot : 'bg-vice-purple'}
                label={f.label}
                count={counts[f.key]}
                onClick={() => setFilter(f.key)}
              />
            );
          })}
        </div>

        <div className="xl:ml-auto flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-500">
            <Sparkles className="w-3 h-3 text-vice-pink" />
            Score
          </label>
          <select
            value={scoreFilter}
            onChange={(e) => setScoreFilter(e.target.value as ScoreFilterKey)}
            className="px-3 py-1.5 rounded-xl bg-vice-dark border border-vice-border text-xs text-slate-200 focus:outline-none focus:border-vice-pink"
          >
            {SCORE_FILTERS.map((s) => (
              <option key={s.key} value={s.key}>{s.label}</option>
            ))}
          </select>
          <span className="text-[11px] font-semibold text-slate-400 tabular-nums pl-1">
            {filteredClips.length} shown
          </span>
        </div>
      </div>

      {filteredClips.length === 0 ? (
        <div className="p-16 rounded-3xl bg-vice-card border border-vice-border text-center space-y-3">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-vice-dark border border-vice-border flex items-center justify-center text-slate-500">
            <Inbox className="w-6 h-6" />
          </div>
          <h3 className="font-bold text-white">No clips here</h3>
          <p className="text-xs text-slate-400 max-w-sm mx-auto">
            {scoreFilter !== 'all'
              ? 'No clips clear the selected score bar. Lower the score filter to see more.'
              : filter === 'pending_review'
                ? 'All caught up. New highlights land here the moment a capture segment is scored.'
                : `Nothing in the ${filter.replace('_', ' ')} list yet.`}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,340px)_minmax(0,1fr)] gap-5 items-start">
          {/* ── Clip queue ─────────────────────────────────────── */}
          <div className="rounded-3xl bg-vice-card border border-vice-border overflow-hidden">
            <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-vice-border">
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAll}
                  disabled={isDeleting || filteredClips.length === 0}
                  className="accent-fuchsia-500 cursor-pointer"
                  aria-label="Select all visible clips"
                />
                {selectedClipIds.length > 0 ? `${selectedClipIds.length} selected` : `All ${filteredClips.length}`}
              </label>
              {isAdmin && (
                <button
                  type="button"
                  onClick={handleDeleteSelected}
                  disabled={isDeleting || selectedClipIds.length === 0}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-400 text-[11px] font-bold hover:bg-rose-500/20 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  {isDeleting ? 'Deleting…' : 'Delete'}
                </button>
              )}
            </div>

            {selectedClipIds.length > 0 && onBulkReRenderClips && (
              <div className="px-3 py-2.5 border-b border-vice-border bg-vice-dark/80 space-y-2">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-bold text-slate-300">Bulk layout change</span>
                  <span className={selectedClipIds.length > 10 ? 'text-rose-400 font-bold' : 'text-slate-400'}>
                    {selectedClipIds.length}/10 max
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={bulkLayout}
                    onChange={(e) => setBulkLayout(e.target.value as ClipLayout)}
                    className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg bg-vice-card border border-vice-border text-[11px] text-white focus:outline-none focus:border-vice-pink"
                  >
                    {CLIP_LAYOUT_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.short}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleBulkReRender}
                    disabled={isBulkRendering || selectedClipIds.length > 10}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gradient-to-r from-vice-pink to-vice-orange text-white text-[11px] font-bold hover:opacity-95 disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                  >
                    <RefreshCw className={`w-3 h-3 ${isBulkRendering ? 'animate-spin' : ''}`} />
                    {isBulkRendering ? 'Queuing...' : `Render (${selectedClipIds.length})`}
                  </button>
                </div>
              </div>
            )}

            {bulkStatusMsg && (
              <div className="px-3 py-2 border-b border-vice-border bg-emerald-500/10 text-emerald-300 text-[11px] font-medium">
                {bulkStatusMsg}
              </div>
            )}

            <div className="max-h-[260px] lg:max-h-[760px] overflow-y-auto p-2 space-y-1.5">
              {filteredClips.map((clip) => {
                const isActive = activeClip?.id === clip.id;
                const meta = STATUS_META[clip.approval_status as Exclude<FilterKey, 'all'>];
                const checked = selectedClipIds.includes(clip.id);

                return (
                  <div
                    key={clip.id}
                    onClick={() => handleSelectClip(clip)}
                    className={`group relative flex gap-3 p-2.5 rounded-2xl border cursor-pointer transition-all ${
                      isActive
                        ? 'bg-vice-hover border-vice-pink/60 shadow-lg shadow-vice-pink/10'
                        : 'bg-transparent border-transparent hover:bg-vice-hover hover:border-vice-border'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onClick={(event) => event.stopPropagation()}
                      onChange={() => toggleClipSelection(clip.id)}
                      disabled={isDeleting}
                      aria-label={`Select clip: ${clip.title}`}
                      className="absolute top-3 right-3 z-10 accent-fuchsia-500 cursor-pointer"
                    />

                    <div className="w-[58px] h-[84px] rounded-xl bg-vice-dark border border-slate-800 shrink-0 overflow-hidden relative">
                      <img
                        src={`/api/clips/${clip.id}/thumbnail`}
                        alt="thumbnail"
                        className="w-full h-full object-cover"
                        onError={(e) => {
                          if (clip.r2_thumbnail_url && e.currentTarget.src !== clip.r2_thumbnail_url) {
                            e.currentTarget.src = clip.r2_thumbnail_url;
                          }
                        }}
                      />
                      <span className="absolute bottom-1 right-1 text-[9px] font-black bg-black/85 px-1 py-0.5 rounded text-white tabular-nums">
                        {Math.round(clip.duration_seconds)}s
                      </span>
                    </div>

                    <div className="flex-1 min-w-0 flex flex-col justify-between py-0.5 pr-5">
                      <div className="space-y-1.5">
                        <span className={`inline-flex items-center gap-1.5 text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-full border ${meta.chip}`}>
                          <span className={`w-1 h-1 rounded-full ${meta.dot}`} />
                          {meta.label}
                        </span>
                        <h4 className="font-bold text-white text-xs leading-snug line-clamp-2">{clip.title}</h4>
                      </div>
                      <div className="flex items-center justify-between text-[10px] text-slate-500 pt-1.5">
                        <span className="truncate">{clipLayoutLabel(clip.clip_layout)}</span>
                        <span className="flex items-center gap-1.5 shrink-0 pl-2">
                          {typeof clip.score === 'number' && (
                            <span
                              className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full border font-black tabular-nums ${scoreTone(clip.score)}`}
                              title={`AI virality score ${Math.round(clip.score)}/100`}
                            >
                              <Sparkles className="w-2.5 h-2.5" />
                              {Math.round(clip.score)}
                            </span>
                          )}
                          <ChevronRight className={`w-3.5 h-3.5 shrink-0 transition-opacity ${isActive ? 'text-vice-pink opacity-100' : 'opacity-0 group-hover:opacity-60'}`} />
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* ── Review studio ──────────────────────────────────── */}
          {activeClip && (
            <div className="rounded-3xl bg-vice-card border border-vice-border overflow-hidden">
              {/* Studio header */}
              <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-vice-border bg-vice-dark/40">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className={`inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${STATUS_META[activeStatus].chip}`}>
                      <span className={`w-1 h-1 rounded-full ${STATUS_META[activeStatus].dot}`} />
                      {STATUS_META[activeStatus].label}
                    </span>
                    <span className="text-[10px] text-slate-500 flex items-center gap-1">
                      <Clock className="w-3 h-3" /> media TTL 24h
                    </span>
                    {typeof activeClip.score === 'number' && (
                      <span
                        className={`inline-flex items-center gap-1 text-[10px] font-black tabular-nums px-2 py-0.5 rounded-full border ${scoreTone(activeClip.score)}`}
                        title={`AI virality score ${Math.round(activeClip.score)}/100 · excitement ${Math.round(activeClip.excitement_score ?? 0)} · clarity ${Math.round(activeClip.clarity_score ?? 0)}`}
                      >
                        <Sparkles className="w-3 h-3" />
                        Score {Math.round(activeClip.score)}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-400 truncate" title={activeClip.title}>
                    {activeClip.title}
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <a
                    href={api.clipDownloadUrl(activeClip.id)}
                    download
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-vice-dark border border-vice-border text-[11px] font-bold text-white hover:border-vice-pink/60 hover:text-vice-pink transition-colors"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Download
                  </a>
                  <a
                    href={`/api/clips/${activeClip.id}/stream`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[11px] font-semibold text-slate-400 hover:text-vice-pink transition-colors"
                  >
                    Open MP4 ↗
                  </a>
                </div>
              </div>

              <div className="p-3 sm:p-5 grid grid-cols-1 xl:grid-cols-[minmax(0,280px)_minmax(0,1fr)] gap-5 sm:gap-6 items-start">
                {/* Preview */}
                <div className="flex flex-col items-center xl:sticky xl:top-4">
                  <div className="relative w-full max-w-[264px] mx-auto">
                    <div className="absolute -inset-3 rounded-[2rem] bg-gradient-to-br from-vice-pink/30 via-vice-purple/20 to-vice-cyan/20 blur-xl opacity-70" />
                    <div className="relative aspect-[9/16] rounded-[1.75rem] bg-black border border-slate-800 shadow-2xl overflow-hidden flex items-center justify-center">
                      <span className="absolute top-2 left-1/2 -translate-x-1/2 w-16 h-1.5 rounded-full bg-slate-700/80 z-20" />
                      {videoLoading && (
                        <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-black/70 text-slate-300">
                          <Loader2 className="w-5 h-5 animate-spin" />
                          <span className="text-[10px] font-semibold">
                            {showDraft ? 'Rendering fast preview…' : 'Loading clip…'}
                          </span>
                        </div>
                      )}
                      <video
                        key={previewKey}
                        controls
                        playsInline
                        preload="metadata"
                        autoPlay={showDraft}
                        muted={showDraft}
                        loop={showDraft}
                        className="w-full h-full object-cover"
                        poster={
                          showDraft
                            ? `${api.clipLayoutPreviewFrameUrl(activeClip.id, editLayout)}?v=${refreshNonce}`
                            : `/api/clips/${activeClip.id}/thumbnail?v=${refreshNonce}`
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
                            <source src={`/api/clips/${activeClip.id}/stream?v=${refreshNonce}`} type="video/mp4" />
                            {activeClip.r2_url && <source src={activeClip.r2_url} type="video/mp4" />}
                          </>
                        )}
                        Your browser does not support the video tag.
                      </video>
                    </div>
                  </div>

                  {showDraft && (
                    <span className="mt-3 inline-flex items-center gap-1 text-[10px] font-bold text-vice-cyan bg-vice-cyan/10 border border-vice-cyan/30 px-2 py-0.5 rounded-full">
                      <Eye className="w-3 h-3" /> Fast draft — not yet applied
                    </span>
                  )}
                </div>

                {/* Details */}
                <div className="space-y-6 min-w-0">
                  {/* Publishing kit */}
                  <section className="space-y-4">
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-bold uppercase tracking-[0.15em] text-slate-500">Publishing kit</span>
                      <div className="flex-1 h-px bg-vice-border" />
                    </div>

                    <div>
                      <div className="flex items-center justify-between">
                        <label className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Headline <span className="text-slate-600 normal-case">— burned on the clip</span>
                        </label>
                        <span className="text-[10px] text-slate-600 tabular-nums">{editTitle.length}/220</span>
                      </div>
                      <textarea
                        rows={2}
                        maxLength={220}
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        placeholder="e.g. ITCAP TOLD NGOZI WHY HE WOULD NEVER FORGIVE HER FOR HIDING THE TRUTH..."
                        className="w-full mt-1.5 px-3.5 py-2.5 rounded-xl bg-vice-dark border border-vice-border text-white text-sm font-semibold leading-snug focus:outline-none focus:border-vice-pink focus:ring-2 focus:ring-vice-pink/20 resize-none transition-all"
                      />
                    </div>

                    <div>
                      <div className="flex items-center justify-between">
                        <label className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Caption <span className="text-slate-600 normal-case">— post text</span>
                        </label>
                        <span className="text-[10px] text-slate-600 tabular-nums">{editDescription.length}/400</span>
                      </div>
                      <textarea
                        rows={3}
                        maxLength={400}
                        value={editDescription}
                        onChange={(e) => setEditDescription(e.target.value)}
                        placeholder="A scroll-stopping hook for TikTok / Reels…"
                        className="w-full mt-1.5 px-3.5 py-2.5 rounded-xl bg-vice-dark border border-vice-border text-white text-xs leading-relaxed focus:outline-none focus:border-vice-pink focus:ring-2 focus:ring-vice-pink/20 resize-none transition-all"
                      />
                    </div>

                    <div>
                      <label className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        Hashtags <span className="text-slate-600 normal-case">— optional</span>
                      </label>
                      <input
                        type="text"
                        value={editTags}
                        onChange={(e) => setEditTags(e.target.value)}
                        placeholder="#yourhashtags"
                        className="w-full mt-1.5 px-3.5 py-2.5 rounded-xl bg-vice-dark border border-vice-border text-white text-xs font-mono focus:outline-none focus:border-vice-pink focus:ring-2 focus:ring-vice-pink/20 transition-all"
                      />
                    </div>
                  </section>

                  {/* Framing */}
                  <section className="space-y-3">
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-bold uppercase tracking-[0.15em] text-slate-500">Framing</span>
                      <div className="flex-1 h-px bg-vice-border" />
                      <span className="text-[10px] text-slate-600">tap to preview</span>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                      {CLIP_LAYOUT_OPTIONS.map((option) => {
                        const selected = editLayout === option.value;
                        return (
                          <button
                            type="button"
                            key={option.value}
                            onClick={() => setEditLayout(option.value)}
                            title={option.label}
                            className={`relative rounded-xl overflow-hidden border text-left transition-all ${
                              selected
                                ? 'border-vice-pink ring-2 ring-vice-pink/40'
                                : 'border-vice-border hover:border-slate-600'
                            }`}
                          >
                            <LayoutPreviewThumb clipId={activeClip.id} layout={option.value} />
                            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/95 via-black/70 to-transparent px-1.5 pt-4 pb-1">
                              <p className="text-[9px] font-bold text-white leading-tight truncate">{option.short}</p>
                            </div>
                            {selected && (
                              <span className="absolute top-1 right-1 w-4 h-4 rounded-full bg-vice-pink flex items-center justify-center shadow">
                                <Check className="w-2.5 h-2.5 text-white" />
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    <p className="text-[10px] text-slate-500 leading-relaxed">
                      {CLIP_LAYOUT_OPTIONS.find((o) => o.value === editLayout)?.desc}
                    </p>
                  </section>

                  {/* Specs */}
                  <section className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {[
                      { k: 'Layout', v: clipLayoutLabel(editLayout) },
                      { k: 'Aspect', v: '9:16' },
                      { k: 'Length', v: `${Math.round(activeClip.duration_seconds)}s` },
                      { k: 'Retention', v: '24h' },
                    ].map((s) => (
                      <div key={s.k} className="px-3 py-2 rounded-xl bg-vice-dark border border-vice-border">
                        <p className="text-[9px] font-bold uppercase tracking-wider text-slate-500">{s.k}</p>
                        <p className="text-xs font-semibold text-white truncate mt-0.5">{s.v}</p>
                      </div>
                    ))}
                  </section>

                  {/* Re-render */}
                  {onReRenderClip && (
                    <button
                      type="button"
                      onClick={handleReRender}
                      disabled={isReRendering || !(editTitle || activeClip.title)}
                      className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-vice-dark border border-vice-border hover:border-vice-pink/50 text-slate-200 text-xs font-bold disabled:opacity-40 transition-all"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${isReRendering ? 'animate-spin' : ''}`} />
                      {isReRendering ? 'Rendering new cut…' : showDraft ? 'Apply Framing & Re-render' : 'Re-render Clip'}
                    </button>
                  )}
                </div>
              </div>

              {/* Sticky action bar */}
              <div className="sticky bottom-0 border-t border-vice-border bg-vice-card/95 backdrop-blur">
                {rejectOpen && (
                  <div className="px-5 pt-4 pb-3 space-y-3 border-b border-vice-border bg-rose-500/[0.04]">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-bold uppercase tracking-[0.15em] text-rose-300">
                        Why reject this clip?
                      </span>
                      <span className="text-[10px] text-slate-500">Teaches the AI to avoid repeats</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {REJECT_REASONS.map((r) => (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setRejectReason((prev) => (prev === r ? '' : r))}
                          className={`px-2.5 py-1 rounded-lg border text-[11px] font-semibold transition-colors ${
                            rejectReason === r
                              ? 'bg-rose-500/20 border-rose-500/50 text-rose-200'
                              : 'bg-vice-dark border-vice-border text-slate-400 hover:text-slate-200'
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
                      className="w-full px-3 py-2 rounded-lg bg-vice-dark border border-vice-border text-white text-xs focus:outline-none focus:border-rose-500/50"
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => submitReject(true)}
                        disabled={isProcessing}
                        className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25 text-xs font-bold disabled:opacity-50 transition-all"
                      >
                        <X className="w-3.5 h-3.5" />
                        Confirm reject &amp; next
                      </button>
                      <button
                        type="button"
                        onClick={() => submitReject(false)}
                        disabled={isProcessing}
                        className="px-3 py-2 rounded-xl bg-transparent border border-vice-border text-slate-400 hover:text-slate-200 text-xs font-bold disabled:opacity-50 transition-all"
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
                        className="ml-auto text-[11px] text-slate-500 hover:text-slate-300 font-semibold"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 px-5 py-4">
                  <button
                    onClick={() => setRejectOpen((open) => !open)}
                    disabled={isProcessing}
                    className={`flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border text-xs font-bold transition-all sm:w-auto ${
                      rejectOpen
                        ? 'bg-rose-500/15 border-rose-500/50 text-rose-300'
                        : 'bg-transparent border-vice-border text-slate-400 hover:text-rose-400 hover:border-rose-500/40'
                    }`}
                  >
                    <X className="w-4 h-4" />
                    Reject
                  </button>

                  <div className="flex-1" />

                  <button
                    onClick={() => handleApprove(true)}
                    disabled={isProcessing}
                    className="flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-vice-dark border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10 text-xs font-bold disabled:opacity-50 transition-all"
                  >
                    <CheckCheck className="w-4 h-4" />
                    Approve &amp; Next
                  </button>

                  <button
                    onClick={() => handleApprove(false)}
                    disabled={isProcessing}
                    className="flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-500 hover:opacity-95 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 disabled:opacity-50 transition-all"
                  >
                    <Check className="w-4 h-4" />
                    Approve &amp; Queue
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
