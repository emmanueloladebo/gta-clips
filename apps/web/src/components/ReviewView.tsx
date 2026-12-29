import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  Clock,
  Copy,
  Download,
  FileText,
  Gauge,
  Inbox,
  Info,
  Loader2,
  Palette,
  Play,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Trash2,
  Type,
  Video,
  X,
} from 'lucide-react';
import {
  Clip,
  ClipLayout,
  CLIP_LAYOUT_OPTIONS,
  EditStyle,
  HeadlineStyle,
  clipLayoutLabel,
  clipLayoutAspect,
  editTemplateLabel,
} from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { ScoreFilterKey, SCORE_FILTERS, matchesScoreFilter, scoreTone } from '../score';
import { Badge, EmptyState, Modal, cardCls, inputCls, textareaCls } from '../ui';
import type { Tone } from '../ui';
import {
  Dropdown,
  DropdownOption,
  EditTemplatePicker,
  HeadlineStylePicker,
  LayoutPicker,
  ScoreBreakdown,
} from './ReviewControls';

interface ReviewViewProps {
  clips: Clip[];
  initialClipId?: number | null;
  isAdmin?: boolean;
  isTrial?: boolean;
  hiddenTrialClips?: number;
  onOpenBilling?: () => void;
  onReviewClip: (id: number, action: 'approve' | 'reject', meta?: any) => Promise<void>;
  onReRenderClip?: (
    id: number,
    headline: string,
    caption?: string,
    tags?: string,
    layout?: string,
    headlineStyle?: string,
    editStyle?: string,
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

const TABS: { key: InspectorTab; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: 'copy', label: 'Copy', icon: Type },
  { key: 'style', label: 'Style', icon: Palette },
  { key: 'details', label: 'Details', icon: Info },
];

const SCORE_OPTIONS: DropdownOption<ScoreFilterKey>[] = SCORE_FILTERS.map((s) => ({
  value: s.key,
  label: s.label,
}));

const BULK_LAYOUT_OPTIONS: DropdownOption<ClipLayout>[] = CLIP_LAYOUT_OPTIONS.map((o) => ({
  value: o.value,
  label: o.short,
}));

const MAX_BULK_DOWNLOAD = 40;
const DEFAULT_HEADLINE_STYLE: HeadlineStyle = 'white_card';

/** Stable media version per clip: changes when the rendered file changes. */
const clipMediaVersion = (clip: Clip): string =>
  `${clip.file_size_bytes || 0}-${clip.clip_layout || 'square'}-${clip.edit_style || 'clean'}`;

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
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
};

const formatSize = (bytes: number) => {
  if (!bytes || bytes <= 0) return '—';
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const formatDate = (value?: string) => {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime())
    ? '—'
    : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};

const readyChipCls = (score: number) =>
  score >= 88
    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
    : score >= 78
      ? 'border-amber-200 bg-amber-50 text-amber-800'
      : 'border-rose-200 bg-rose-50 text-rose-800';

export const ReviewView: React.FC<ReviewViewProps> = ({
  clips,
  initialClipId,
  isAdmin = true,
  isTrial = false,
  hiddenTrialClips = 0,
  onOpenBilling,
  onReviewClip,
  onReRenderClip,
  onBulkReRenderClips,
  onDeleteClips,
  onBulkApproveClips,
}) => {
  const feedback = useFeedback();
  const [selectedClipId, setSelectedClipId] = useState<number | null>(
    initialClipId || clips[0]?.id || null,
  );
  const [selectedClipIds, setSelectedClipIds] = useState<number[]>([]);
  const [filter, setFilter] = useState<FilterKey>(initialClipId ? 'all' : 'pending_review');
  const [scoreFilter, setScoreFilter] = useState<ScoreFilterKey>('all');
  const [query, setQuery] = useState('');
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('copy');

  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editTags, setEditTags] = useState('');
  const [editLayout, setEditLayout] = useState<ClipLayout>('square');
  const [editHeadlineStyle, setEditHeadlineStyle] = useState<HeadlineStyle>(DEFAULT_HEADLINE_STYLE);
  const [savedHeadlineStyle, setSavedHeadlineStyle] = useState<HeadlineStyle>(DEFAULT_HEADLINE_STYLE);
  const [editEditStyle, setEditEditStyle] = useState<EditStyle | null>(null);
  const [savedEditStyle, setSavedEditStyle] = useState<EditStyle | null>(null);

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
  const inspectorBodyRef = useRef<HTMLDivElement | null>(null);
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

  const normalizedQuery = query.trim().toLowerCase();
  const displayClips = normalizedQuery
    ? filteredClips.filter((c) =>
        [c.title, c.description, c.tags, c.context_summary].some((v) =>
          (v || '').toLowerCase().includes(normalizedQuery),
        ),
      )
    : filteredClips;

  const activeClip = displayClips.find((c) => c.id === selectedClipId) || displayClips[0];
  const activeIdx = activeClip ? displayClips.findIndex((c) => c.id === activeClip.id) : -1;
  const activeStatus = (activeClip?.approval_status ?? 'pending_review') as Exclude<FilterKey, 'all'>;
  const activeStatusMeta = STATUS_META[activeStatus] ?? STATUS_META.pending_review;
  const visibleClipIds = displayClips.map((clip) => clip.id);
  const allVisibleSelected =
    visibleClipIds.length > 0 && visibleClipIds.every((id) => selectedClipIds.includes(id));

  const committedLayout = (activeClip?.clip_layout as ClipLayout) || 'square';
  const draftActive = !!activeClip && editLayout !== committedLayout;
  const showDraft = draftActive && !draftFailed;
  const activeMediaVersion = activeClip ? clipMediaVersion(activeClip) : '0';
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
  const selectedLayoutOption = CLIP_LAYOUT_OPTIONS.find((o) => o.value === editLayout);

  const copyDirty = !!activeClip && editTitle.trim() !== (activeClip.title || '').trim();
  const styleDirty =
    !!activeClip &&
    (editLayout !== committedLayout ||
      editHeadlineStyle !== savedHeadlineStyle ||
      editEditStyle !== savedEditStyle);
  const hasUnsavedVisualChange = copyDirty || styleDirty;

  const readyScore =
    typeof activeClip?.ready_to_post_score === 'number'
      ? Math.round(activeClip.ready_to_post_score)
      : null;

  useEffect(() => {
    if (initialClipId) {
      setSelectedClipId(initialClipId);
      setFilter('all');
      setQuery('');
    }
  }, [initialClipId]);

  useEffect(() => {
    setSelectedClipIds([]);
  }, [filter, scoreFilter, query]);

  useEffect(() => {
    if (activeClip) {
      setEditTitle(activeClip.title);
      setEditDescription(activeClip.description || '');
      setEditTags(activeClip.tags || '');
      setEditLayout((activeClip.clip_layout as ClipLayout) || 'square');
      setEditEditStyle((activeClip.edit_style as EditStyle | null) || null);
      setSavedEditStyle((activeClip.edit_style as EditStyle | null) || null);
      setRejectOpen(false);
      setRejectReason('');
      setRejectNote('');
      api.markClipViewed(activeClip.id).catch(() => {});
    }
  }, [activeClip?.id, activeClip?.title, activeClip?.clip_layout, activeClip?.edit_style]);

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

  useEffect(() => {
    if (inspectorBodyRef.current) inspectorBodyRef.current.scrollTop = 0;
  }, [inspectorTab, activeClip?.id]);

  const handleSelectClip = (clip: Clip) => {
    if (clip.id === activeClip?.id) {
      setSelectedClipId(clip.id);
      return;
    }
    setSelectedClipId(clip.id);
    setEditTitle(clip.title);
    setEditDescription(clip.description || '');
    setEditTags(clip.tags || '');
    setEditLayout((clip.clip_layout as ClipLayout) || 'square');
    setEditEditStyle((clip.edit_style as EditStyle | null) || null);
    setSavedEditStyle((clip.edit_style as EditStyle | null) || null);
    setEditHeadlineStyle(DEFAULT_HEADLINE_STYLE);
    setSavedHeadlineStyle(DEFAULT_HEADLINE_STYLE);
  };

  const goToStep = (delta: number) => {
    if (activeIdx < 0 || displayClips.length === 0) return;
    const nextIdx = Math.max(0, Math.min(displayClips.length - 1, activeIdx + delta));
    if (displayClips[nextIdx]) handleSelectClip(displayClips[nextIdx]);
  };

  const goToNextClip = () => {
    if (activeIdx < 0) return;
    const next = displayClips[activeIdx + 1];
    if (next) handleSelectClip(next);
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
        editEditStyle || 'clean',
      );
      setSavedHeadlineStyle(editHeadlineStyle);
      setSavedEditStyle(editEditStyle);
      setRefreshNonce(Date.now());
      feedback.success('Clip re-rendered with your updated headline, framing & finishing edit.');
      if (updated) {
        setEditTitle(updated.title);
        if (updated.description) setEditDescription(updated.description);
        if (updated.tags) setEditTags(updated.tags);
        if (updated.clip_layout) setEditLayout(updated.clip_layout as ClipLayout);
        const updatedEdit = (updated.edit_style as EditStyle | null) || null;
        setEditEditStyle(updatedEdit);
        setSavedEditStyle(updatedEdit);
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
      current.includes(id)
        ? current.filter((selectedId) => selectedId !== id)
        : [...current, id],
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
        feedback.success(
          `${result.deleted_count} clips deleted. ${result.not_found_ids.length} were already unavailable.`,
        );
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
    const pendingCount = selectedClipIds.length;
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
        feedback.info(`Nothing to approve out of ${pendingCount} selected.`);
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
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (rejectOpen || isProcessing || isDeleting) return;
      if (document.querySelector('[data-picker-open="true"]')) return;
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
        if (activeClip) setRejectOpen(true);
      } else if (e.key === 'd' || e.key === 'D') {
        e.preventDefault();
        if (activeClip) window.open(api.clipDownloadUrl(activeClip.id), '_blank', 'noopener');
      } else if (e.key === ' ') {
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
    displayClips,
    activeClip?.id,
    activeIdx,
    rejectOpen,
    isProcessing,
    isDeleting,
    playerActive,
    editTitle,
    editDescription,
    editTags,
  ]);

  const resetView = () => {
    setFilter('all');
    setScoreFilter('all');
    setQuery('');
  };

  return (
    <div className="space-y-4">
      {/* ── Studio header ─────────────────────────────────────── */}
      <header className={`${cardCls} p-4 sm:p-5`}>
        <div className="flex flex-col gap-4">
          <div className="flex items-start gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-tally/25 bg-tally/10 text-tally">
              <Video className="h-5 w-5" />
            </span>
            <div className="min-w-0">
              <h1 className="font-display text-xl font-bold leading-tight tracking-tight text-white sm:text-2xl">
                Review Station
              </h1>
              <p className="mt-1 text-xs leading-relaxed text-dim">
                {counts.pending_review} pending · {displayClips.length} in view · {clips.length} total
              </p>
            </div>
          </div>

          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div
              role="tablist"
              aria-label="Clip status"
              className="no-scrollbar flex items-center gap-1 overflow-x-auto rounded-2xl border border-line bg-ink p-1"
            >
              {FILTERS.map((f) => {
                const meta = f.key === 'all' ? null : STATUS_META[f.key];
                const active = filter === f.key;
                return (
                  <button
                    key={f.key}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setFilter(f.key)}
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-2.5 py-2 text-xs font-semibold transition-colors ${
                      active
                        ? 'border-lineS bg-panel2 text-white shadow-sm'
                        : 'border-transparent text-dim hover:bg-panel2/50 hover:text-white'
                    }`}
                  >
                    {meta && <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />}
                    <span>{f.label}</span>
                    <span
                      className={`text-[10px] font-bold tabular-nums ${active ? 'text-tally' : 'text-faint'}`}
                    >
                      {counts[f.key]}
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="sm:shrink-0">
              <Dropdown<ScoreFilterKey>
                value={scoreFilter}
                options={SCORE_OPTIONS}
                onChange={setScoreFilter}
                ariaLabel="Filter by AI score"
                icon={<Gauge className="h-3.5 w-3.5" />}
                align="right"
                className="w-full sm:w-44"
              />
            </div>
          </div>
        </div>
      </header>

      {isTrial && (
        <div className={`${cardCls} flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between`}>
          <div className="flex items-start gap-2.5">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-tally" />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-white">Free trial clips</p>
              <p className="mt-0.5 text-xs leading-relaxed text-dim">
                You can see clips scored 75 to 87.9 from your streamer. Clips scored 88 and above,
                raw Segments and streamer changes are on paid plans.
                {hiddenTrialClips > 0 && (
                  <>
                    {' '}
                    <span className="font-semibold text-white">
                      {hiddenTrialClips} more clip{hiddenTrialClips === 1 ? '' : 's'} unlock on a paid plan.
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>
          {onOpenBilling && (
            <button
              type="button"
              onClick={onOpenBilling}
              className="shrink-0 self-start rounded-xl border border-line bg-panel2 px-3 py-2 text-[11px] font-bold text-white transition-colors hover:border-lineS sm:self-auto"
            >
              See paid plans
            </button>
          )}
        </div>
      )}

      {/* ── Bulk selection bar ────────────────────────────────── */}
      {selectedClipIds.length > 0 && (
        <div className="animate-fade-up rounded-2xl border border-tally/35 bg-tally/[0.07] p-3 sm:p-4">
          <div className="flex flex-col gap-3 min-[1400px]:flex-row min-[1400px]:items-center min-[1400px]:justify-between">
            <div className="flex items-center gap-3">
              <span className="button-contrast flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-tally text-white">
                <CheckCheck className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-xs font-bold text-white">{selectedClipIds.length} selected</p>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={toggleSelectAll}
                    className="font-semibold text-tally hover:underline"
                  >
                    {allVisibleSelected ? 'Clear visible' : 'Select all visible'}
                  </button>
                  <span className="text-faint">·</span>
                  <button
                    type="button"
                    onClick={() => setSelectedClipIds([])}
                    className="font-semibold text-dim hover:text-white"
                  >
                    Clear selection
                  </button>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {onBulkReRenderClips && (
                <div className="flex items-center gap-1.5 rounded-2xl border border-line bg-panel p-1">
                  <Dropdown<ClipLayout>
                    value={bulkLayout}
                    options={BULK_LAYOUT_OPTIONS}
                    onChange={setBulkLayout}
                    ariaLabel="Bulk layout"
                    className="w-40"
                  />
                  <button
                    type="button"
                    onClick={handleBulkReRender}
                    disabled={isBulkRendering || selectedClipIds.length > 10}
                    className="button-contrast inline-flex items-center gap-1.5 rounded-xl bg-tally px-3 py-2 text-[11px] font-bold text-white transition-colors hover:bg-tally-dim disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${isBulkRendering ? 'animate-spin' : ''}`} />
                    {isBulkRendering ? 'Queueing…' : `Apply ${selectedClipIds.length}/10`}
                  </button>
                </div>
              )}

              <button
                type="button"
                onClick={handleBulkDownload}
                disabled={isDeleting}
                className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel px-3 py-2 text-[11px] font-bold text-white transition-colors hover:border-lineS disabled:opacity-40"
              >
                <Download className="h-3.5 w-3.5" /> ZIP
              </button>

              {onBulkApproveClips && (
                <button
                  type="button"
                  onClick={handleBulkApprove}
                  disabled={isBulkApproving}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-[11px] font-bold text-emerald-300 transition-colors hover:bg-emerald-500/20 disabled:opacity-40"
                >
                  <CheckCheck className="h-3.5 w-3.5" />
                  {isBulkApproving ? 'Approving…' : 'Approve'}
                </button>
              )}

              {isAdmin && (
                <button
                  type="button"
                  onClick={handleDeleteSelected}
                  disabled={isDeleting}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-[11px] font-bold text-rose-300 transition-colors hover:bg-rose-500/20 disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  {isDeleting ? 'Deleting…' : 'Delete'}
                </button>
              )}
            </div>
          </div>

          {selectedClipIds.length > 10 && (
            <p className="mt-2.5 border-t border-tally/15 pt-2.5 text-[11px] font-medium text-amber-300">
              Bulk re-render is limited to 10 clips at a time
              {selectedClipIds.length > MAX_BULK_DOWNLOAD
                ? ` and ZIP downloads to ${MAX_BULK_DOWNLOAD}`
                : ''}
              . Narrow the selection to apply a layout.
            </p>
          )}
        </div>
      )}

      {bulkStatusMsg && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs font-semibold text-emerald-300">
          {bulkStatusMsg}
        </div>
      )}

      {displayClips.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title={
            clips.length === 0
              ? 'No clips yet'
              : query.trim() && filteredClips.length > 0
                ? 'No clips match your search'
                : 'No clips in this view'
          }
          action={
            clips.length > 0 ? (
              query.trim() && filteredClips.length > 0 ? (
                <button
                  type="button"
                  onClick={() => setQuery('')}
                  className="button-contrast inline-flex items-center gap-2 rounded-xl bg-tally px-3.5 py-2 text-xs font-bold text-white transition-colors hover:bg-tally-dim"
                >
                  Clear search
                </button>
              ) : filter !== 'all' || scoreFilter !== 'all' || query.trim() ? (
                <button
                  type="button"
                  onClick={resetView}
                  className="button-contrast inline-flex items-center gap-2 rounded-xl bg-tally px-3.5 py-2 text-xs font-bold text-white transition-colors hover:bg-tally-dim"
                >
                  Show all clips
                </button>
              ) : undefined
            ) : undefined
          }
        >
          {clips.length === 0
            ? 'New highlights land here automatically as streams are processed.'
            : query.trim() && filteredClips.length > 0
              ? `Nothing matches “${query.trim()}”. Try another word or clear the search.`
              : scoreFilter !== 'all'
                ? 'No clips clear the selected score filter. Lower the bar to see more.'
                : filter === 'pending_review'
                  ? 'All caught up. New highlights land here automatically as streams are processed.'
                  : `Nothing in the ${filter.replace('_', ' ')} queue right now.`}
        </EmptyState>
      ) : (
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[236px_minmax(0,1fr)] xl:grid-cols-[256px_minmax(0,1fr)] min-[1400px]:grid-cols-[260px_minmax(0,1fr)_392px]">
          {/* ── Queue rail ─────────────────────────────────────── */}
          <aside
            className={`${cardCls} overflow-hidden lg:sticky lg:top-4 lg:col-start-1 lg:row-start-1 lg:row-span-2 lg:flex lg:max-h-[calc(100vh-2rem)] lg:flex-col min-[1400px]:row-span-1`}
          >
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-3.5 py-3">
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-bold text-white">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAll}
                  className="h-4 w-4 cursor-pointer"
                  style={{ accentColor: 'rgb(var(--c-tally))' }}
                  aria-label="Select all visible clips"
                />
                Queue
                <span className="rounded-full border border-line bg-ink px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-dim">
                  {displayClips.length}
                </span>
              </label>
              <span className="text-[11px] font-semibold tabular-nums text-faint">
                {activeIdx >= 0 ? `${activeIdx + 1} / ${displayClips.length}` : '—'}
              </span>
            </div>

            <div className="shrink-0 border-b border-line px-3 py-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search clips…"
                  aria-label="Search clips"
                  className="w-full rounded-xl border border-line bg-ink py-2 pl-8 pr-8 text-xs text-white placeholder-faint outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent/15"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-0.5 text-faint hover:text-white"
                    aria-label="Clear search"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            <div className="flex gap-2 overflow-x-auto p-3 lg:min-h-0 lg:flex-1 lg:flex-col lg:overflow-x-hidden lg:overflow-y-auto">
              {displayClips.map((clip) => {
                const isActive = activeClip?.id === clip.id;
                const isChecked = selectedClipIds.includes(clip.id);
                const statusInfo = STATUS_META[clip.approval_status as Exclude<FilterKey, 'all'>];
                const clipReady =
                  typeof clip.ready_to_post_score === 'number'
                    ? Math.round(clip.ready_to_post_score)
                    : null;
                const layoutShort =
                  CLIP_LAYOUT_OPTIONS.find((o) => o.value === (clip.clip_layout || 'square'))?.short ||
                  clipLayoutLabel(clip.clip_layout || 'square');
                return (
                  <div
                    key={clip.id}
                    className={`group relative w-[236px] shrink-0 overflow-hidden rounded-2xl border transition-all lg:w-full ${
                      isActive
                        ? 'border-tally/55 bg-tally/[0.07] ring-1 ring-tally/20'
                        : 'border-line/70 bg-panel2/40 hover:border-lineS hover:bg-panel2/70'
                    }`}
                  >
                    {isActive && (
                      <span
                        className="absolute bottom-3 left-0 top-3 w-[3px] rounded-r-full bg-tally"
                        aria-hidden
                      />
                    )}
                    <button
                      type="button"
                      onClick={() => handleSelectClip(clip)}
                      aria-current={isActive ? 'true' : undefined}
                      className="flex w-full items-start gap-2.5 p-2.5 pl-3 pr-9 text-left"
                    >
                      <span className="relative block h-[68px] w-11 shrink-0 overflow-hidden rounded-lg border border-line bg-ink">
                        <img
                          src={api.clipThumbUrl(clip.id, 180, clipMediaVersion(clip))}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                        <span className="media-contrast absolute inset-x-0 bottom-0 bg-black/75 py-0.5 text-center text-[9px] font-bold tabular-nums text-white">
                          {formatDuration(clip.duration_seconds)}
                        </span>
                      </span>
                      <span className="flex min-w-0 flex-1 flex-col gap-1.5 py-0.5">
                        <span className="line-clamp-2 text-xs font-semibold leading-snug text-white">
                          {clip.title}
                        </span>
                        <span className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                          {statusInfo && (
                            <span
                              className="inline-flex items-center gap-1 text-[10px] font-medium text-dim"
                              title={statusInfo.label}
                            >
                              <span className={`h-1.5 w-1.5 rounded-full ${statusInfo.dot}`} />
                              {statusInfo.label}
                            </span>
                          )}
                          {clipReady !== null && (
                            <span
                              className={`rounded-md border px-1.5 py-0.5 text-[9px] font-bold tabular-nums ${readyChipCls(clipReady)}`}
                            >
                              {clipReady} pts
                            </span>
                          )}
                          <span className="truncate text-[10px] text-faint">{layoutShort}</span>
                        </span>
                      </span>
                    </button>
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleClipSelection(clip.id)}
                      className="absolute right-2.5 top-2.5 z-10 h-4 w-4 cursor-pointer"
                      style={{ accentColor: 'rgb(var(--c-tally))' }}
                      aria-label={`Select clip ${clip.id}: ${clip.title}`}
                    />
                  </div>
                );
              })}
            </div>
          </aside>

          {/* ── Preview stage + decisions ──────────────────────── */}
          {activeClip && (
            <section
              className={`${cardCls} overflow-hidden lg:col-start-2 lg:row-start-1 min-[1400px]:sticky min-[1400px]:top-4`}
            >
              <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  <Badge tone={activeStatusMeta.tone} dot={activeStatusMeta.dot}>
                    {activeStatusMeta.label}
                  </Badge>
                  {showDraft && (
                    <span className="rounded-md border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-amber-800">
                      Draft preview
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <span className="text-[11px] font-semibold tabular-nums text-faint">
                    {activeIdx + 1} / {displayClips.length}
                  </span>
                  <button
                    type="button"
                    onClick={() => goToStep(-1)}
                    disabled={activeIdx <= 0}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-ink text-dim transition-colors hover:border-lineS hover:text-white disabled:cursor-not-allowed disabled:opacity-30"
                    aria-label="Previous clip"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => goToStep(1)}
                    disabled={activeIdx >= displayClips.length - 1}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-ink text-dim transition-colors hover:border-lineS hover:text-white disabled:cursor-not-allowed disabled:opacity-30"
                    aria-label="Next clip"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="flex items-center justify-center bg-[#07090f] p-4 sm:p-6">
                <div
                  style={
                    landscapePreview
                      ? undefined
                      : { width: 'min(100%, calc(min(52vh, 420px) * 9 / 16))' }
                  }
                  className={`relative overflow-hidden rounded-2xl border border-white/10 bg-black shadow-2xl ${
                    landscapePreview ? 'aspect-video w-full max-w-[460px]' : 'aspect-[9/16]'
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
                      aria-label={`Play preview of ${activeClip.title}`}
                    >
                      <img
                        src={
                          showDraft
                            ? draftFrameUrl
                            : api.clipThumbUrl(activeClip.id, 600, activePreviewVersion)
                        }
                        alt={activeClip.title}
                        className="h-full w-full object-cover opacity-95 transition-opacity group-hover:opacity-100"
                      />
                      <span className="button-contrast absolute flex h-14 w-14 items-center justify-center rounded-full bg-tally text-white shadow-xl transition-transform group-hover:scale-105">
                        <Play className="ml-0.5 h-6 w-6 fill-current" />
                      </span>
                      <span className="media-contrast absolute bottom-2.5 left-2.5 rounded-lg bg-black/75 px-2 py-1 text-[10px] font-bold tabular-nums text-white">
                        {formatDuration(activeClip.duration_seconds)}
                      </span>
                    </button>
                  ) : (
                    <>
                      {videoLoading && (
                        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-black/60">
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
                        className="h-full w-full bg-black object-contain"
                      />
                    </>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 border-t border-line bg-panel2/40 p-3 sm:grid-cols-4">
                <a
                  href={api.clipDownloadUrl(activeClip.id)}
                  download
                  className="button-contrast inline-flex items-center justify-center gap-1.5 rounded-xl bg-tally px-3 py-2 text-[11px] font-bold text-white transition-colors hover:bg-tally-dim"
                >
                  <Download className="h-3.5 w-3.5" /> Download
                </a>
                <button
                  type="button"
                  onClick={() => copyPostingPrompt(activeClip.id)}
                  title="Copy full word-for-word transcript & Nigerian clipper prompt for ChatGPT/Claude"
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-tally/40 bg-tally/10 px-3 py-2 text-[11px] font-bold text-tally transition-colors hover:bg-tally/15"
                >
                  <FileText className="h-3.5 w-3.5" /> Prompt
                </button>
                <button
                  type="button"
                  onClick={() => copyText('Headline', editTitle || activeClip.title)}
                  title="Copy headline"
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-ink px-3 py-2 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
                >
                  <Type className="h-3.5 w-3.5" /> Headline
                </button>
                <button
                  type="button"
                  onClick={() => copyText('Caption', editDescription || activeClip.description || '')}
                  title="Copy caption"
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-ink px-3 py-2 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
                >
                  <Copy className="h-3.5 w-3.5" /> Caption
                </button>
              </div>

              <div className="border-t border-line p-3 sm:p-4">
                <div className="grid grid-cols-2 gap-2.5">
                  <button
                    type="button"
                    onClick={() => setRejectOpen(true)}
                    disabled={isProcessing}
                    className="inline-flex items-center justify-center gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-3 text-xs font-bold text-rose-300 transition-colors hover:bg-rose-500/20 disabled:opacity-40"
                  >
                    <X className="h-4 w-4" /> Reject
                  </button>
                  <button
                    type="button"
                    onClick={() => handleApprove(true)}
                    disabled={isProcessing}
                    className="button-contrast inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-3 py-3 text-xs font-bold text-white transition-colors hover:bg-emerald-500 disabled:opacity-40"
                  >
                    {isProcessing ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Check className="h-4 w-4" />
                    )}
                    Approve &amp; next
                  </button>
                </div>
                <div className="mt-2.5 hidden items-center justify-center gap-x-3 text-[10px] text-faint sm:flex">
                  <span>
                    <kbd className="font-mono font-semibold text-dim">A</kbd> approve
                  </span>
                  <span>
                    <kbd className="font-mono font-semibold text-dim">R</kbd> reject
                  </span>
                  <span>
                    <kbd className="font-mono font-semibold text-dim">← →</kbd> switch clip
                  </span>
                </div>
              </div>
            </section>
          )}

          {/* ── Inspector ──────────────────────────────────────── */}
          {activeClip && (
            <section
              className={`${cardCls} overflow-hidden lg:col-start-2 lg:row-start-2 min-[1400px]:col-start-3 min-[1400px]:row-start-1 min-[1400px]:sticky min-[1400px]:top-4 min-[1400px]:flex min-[1400px]:max-h-[calc(100vh-2rem)] min-[1400px]:flex-col`}
            >
              <div className="flex shrink-0 items-center border-b border-line bg-panel2/50 p-2.5">
                <div
                  role="tablist"
                  aria-label="Clip editor"
                  className="flex flex-1 items-center gap-1 rounded-2xl border border-line bg-ink p-1"
                >
                  {TABS.map((tab) => {
                    const Icon = tab.icon;
                    const active = inspectorTab === tab.key;
                    const dirty =
                      tab.key === 'copy' ? copyDirty : tab.key === 'style' ? styleDirty : false;
                    return (
                      <button
                        key={tab.key}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => setInspectorTab(tab.key)}
                        className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border px-2.5 py-2 text-[11px] font-bold transition-colors sm:text-xs ${
                          active
                            ? 'border-lineS bg-panel2 text-white shadow-sm'
                            : 'border-transparent text-dim hover:bg-panel2/50 hover:text-white'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        <span className="truncate">{tab.label}</span>
                        {dirty && (
                          <span
                            className="h-1.5 w-1.5 shrink-0 rounded-full bg-tally"
                            aria-label="Unsaved changes"
                          />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div
                ref={inspectorBodyRef}
                className="space-y-5 p-4 sm:p-5 min-[1400px]:min-h-0 min-[1400px]:flex-1 min-[1400px]:overflow-y-auto"
              >
                {inspectorTab === 'copy' && (
                  <>
                    {readyScore !== null && (
                      <ScoreBreakdown clip={activeClip} readyScore={readyScore} />
                    )}

                    {activeClip.context_summary && (
                      <div className="rounded-2xl border border-line bg-panel2/50 p-3.5">
                        <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-faint">
                          Context
                        </p>
                        <p className="mt-1.5 text-xs leading-relaxed text-dim">
                          {activeClip.context_summary}
                        </p>
                      </div>
                    )}

                    <div className="space-y-2">
                      <div className="flex items-baseline justify-between gap-2">
                        <label htmlFor="review-headline" className="text-xs font-semibold text-white">
                          Headline <span className="font-normal text-faint">· burned on video</span>
                        </label>
                        <span className="text-[10px] font-semibold tabular-nums text-faint">
                          {editTitle.length}/220
                        </span>
                      </div>
                      <textarea
                        id="review-headline"
                        rows={3}
                        maxLength={220}
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        placeholder="Write a scroll-stopping headline…"
                        className={`${textareaCls} font-semibold leading-snug`}
                      />

                      {activeClip.headline_options && activeClip.headline_options.length > 0 && (
                        <div className="space-y-2 pt-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[10px] font-bold uppercase tracking-[0.16em] text-faint">
                              Alternative angles
                            </span>
                            <span className="text-[10px] text-faint">Tap to use</span>
                          </div>
                          <div className="space-y-1.5">
                            {activeClip.headline_options.map((opt, idx) => {
                              const chosen = editTitle === opt.text;
                              return (
                                <button
                                  key={`${opt.angle}-${idx}`}
                                  type="button"
                                  onClick={() => setEditTitle(opt.text)}
                                  className={`flex w-full items-start gap-2.5 rounded-xl border px-3 py-2.5 text-left text-[11px] leading-snug transition-colors ${
                                    chosen
                                      ? 'border-tally bg-tally/[0.07] text-white'
                                      : 'border-line bg-ink/60 text-dim hover:border-lineS hover:text-white'
                                  }`}
                                >
                                  <span className="mt-0.5 shrink-0 rounded-md border border-line bg-panel2 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-tally">
                                    {opt.angle}
                                  </span>
                                  <span className="min-w-0 flex-1">{opt.text}</span>
                                  {chosen && (
                                    <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tally" />
                                  )}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="space-y-2">
                      <div className="flex items-baseline justify-between gap-2">
                        <label htmlFor="review-caption" className="text-xs font-semibold text-white">
                          Caption <span className="font-normal text-faint">· post text</span>
                        </label>
                        <span className="text-[10px] tabular-nums text-faint">
                          {editDescription.length}/400
                        </span>
                      </div>
                      <textarea
                        id="review-caption"
                        rows={3}
                        maxLength={400}
                        value={editDescription}
                        onChange={(e) => setEditDescription(e.target.value)}
                        placeholder="A natural caption for TikTok / Reels…"
                        className={textareaCls}
                      />
                    </div>

                    <div className="space-y-2">
                      <label htmlFor="review-tags" className="block text-xs font-semibold text-white">
                        Hashtags <span className="font-normal text-faint">· optional</span>
                      </label>
                      <input
                        id="review-tags"
                        type="text"
                        value={editTags}
                        onChange={(e) => setEditTags(e.target.value)}
                        placeholder="#add #your #tags"
                        className={`${inputCls} font-mono text-xs`}
                      />
                    </div>
                  </>
                )}

                {inspectorTab === 'style' && (
                  <>
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-2 text-xs font-bold text-white">
                          <Palette className="h-3.5 w-3.5 text-tally" /> Headline template
                        </span>
                        <span className="text-[10px] text-faint">Applied on re-render</span>
                      </div>
                      <HeadlineStylePicker
                        value={editHeadlineStyle}
                        onChange={setEditHeadlineStyle}
                      />
                    </div>

                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-2 text-xs font-bold text-white">
                          <SlidersHorizontal className="h-3.5 w-3.5 text-tally" /> Video framing
                        </span>
                        <span className="text-[10px] text-faint">Tap to preview</span>
                      </div>
                      <LayoutPicker
                        clipId={activeClip.id}
                        value={editLayout}
                        committed={committedLayout}
                        version={activeMediaVersion}
                        onChange={setEditLayout}
                      />
                      <div className="rounded-xl border border-line bg-ink/60 px-3 py-2.5 text-[11px] leading-relaxed text-dim">
                        <span className="font-semibold text-white">
                          {selectedLayoutOption?.short}.
                        </span>{' '}
                        {selectedLayoutOption?.desc}
                      </div>
                    </div>

                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-2 text-xs font-bold text-white">
                          <Clapperboard className="h-3.5 w-3.5 text-tally" /> Finishing edits
                        </span>
                        <span className="text-[10px] text-faint">Tap to watch demo</span>
                      </div>
                      <EditTemplatePicker
                        value={editEditStyle}
                        committed={savedEditStyle}
                        onChange={setEditEditStyle}
                      />
                      <div className="rounded-xl border border-line bg-ink/60 px-3 py-2.5 text-[11px] leading-relaxed text-dim">
                        <span className="font-semibold text-white">
                          {editTemplateLabel(editEditStyle)}.
                        </span>{' '}
                        {editEditStyle
                          ? 'Adds movement, light and a sound accent on top of your layout and headline. Tap a card to preview the demo, then apply below.'
                          : 'Clean cut — no extra finishing pass. Pick an edit card to preview its motion and sound.'}
                      </div>
                    </div>
                  </>
                )}

                {inspectorTab === 'details' && (
                  <>
                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 min-[1400px]:grid-cols-2">
                      {[
                        { k: 'Duration', v: formatDuration(activeClip.duration_seconds) },
                        { k: 'Resolution', v: activeClip.resolution || '—' },
                        { k: 'Aspect ratio', v: clipLayoutAspect(committedLayout) },
                        { k: 'File size', v: formatSize(activeClip.file_size_bytes) },
                        { k: 'Layout', v: clipLayoutLabel(committedLayout) },
                        { k: 'Finishing edit', v: editTemplateLabel(activeClip.edit_style) },
                        { k: 'Clip ID', v: `#${activeClip.id}` },
                        { k: 'Added', v: formatDate(activeClip.created_at) },
                      ].map((spec) => (
                        <div
                          key={spec.k}
                          className="rounded-xl border border-line bg-ink/60 p-3"
                        >
                          <span className="block text-[10px] font-bold uppercase tracking-wider text-faint">
                            {spec.k}
                          </span>
                          <span className="mt-1 block truncate text-xs font-bold text-white">
                            {spec.v}
                          </span>
                        </div>
                      ))}
                    </div>

                    {typeof activeClip.score === 'number' && (
                      <div className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-ink/60 px-4 py-3">
                        <div>
                          <p className="text-xs font-semibold text-white">AI virality rating</p>
                          <p className="mt-0.5 text-[10px] text-faint">Original AI score</p>
                        </div>
                        <span
                          className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-bold tabular-nums ${scoreTone(activeClip.score)}`}
                        >
                          {Math.round(activeClip.score)}%
                        </span>
                      </div>
                    )}

                    <div className="rounded-2xl border border-line bg-panel2/50 p-4">
                      <div className="flex items-center gap-2 text-xs font-bold text-white">
                        <Clock className="h-3.5 w-3.5 text-tally" /> Keyboard shortcuts
                      </div>
                      <div className="mt-3 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                        {[
                          { keys: ['A'], label: 'Approve clip' },
                          { keys: ['R'], label: 'Reject clip' },
                          { keys: ['←', '→'], label: 'Switch clip' },
                          { keys: ['D'], label: 'Download' },
                          { keys: ['Space'], label: 'Play / pause' },
                        ].map((row) => (
                          <div
                            key={row.label}
                            className="flex items-center justify-between gap-2 rounded-lg border border-line/60 bg-ink/50 px-2.5 py-1.5"
                          >
                            <span className="text-[11px] text-dim">{row.label}</span>
                            <span className="flex items-center gap-1">
                              {row.keys.map((k) => (
                                <kbd
                                  key={k}
                                  className="rounded-md border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white"
                                >
                                  {k}
                                </kbd>
                              ))}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </>
                )}
              </div>

              {onReRenderClip && (
                <div className="shrink-0 border-t border-line bg-panel2/40 px-4 py-3.5 sm:px-5">
                  <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex items-start gap-2">
                      <span
                        className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                          hasUnsavedVisualChange ? 'bg-tally' : 'bg-faint/50'
                        }`}
                      />
                      <p className="text-[11px] leading-snug text-dim">
                        {hasUnsavedVisualChange
                          ? 'Unsaved visual changes. Re-render to burn them into the clip.'
                          : 'Headline, template, framing, and finishing edit are up to date.'}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleReRender}
                      disabled={isReRendering}
                      className="button-contrast inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-tally px-4 py-2.5 text-xs font-bold text-white transition-colors hover:bg-tally-dim disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${isReRendering ? 'animate-spin' : ''}`} />
                      {isReRendering ? 'Re-rendering…' : 'Apply & re-render'}
                    </button>
                  </div>
                </div>
              )}
            </section>
          )}
        </div>
      )}

      <Modal
        open={rejectOpen && !!activeClip}
        onClose={() => {
          if (!isProcessing) setRejectOpen(false);
        }}
        title="Reject this clip?"
        description={
          activeClip
            ? `“${activeClip.title}” will be marked rejected and skipped.`
            : undefined
        }
        width="max-w-md"
        footer={
          <>
            <button
              type="button"
              onClick={() => setRejectOpen(false)}
              disabled={isProcessing}
              className="inline-flex items-center justify-center rounded-xl border border-line bg-panel px-4 py-2.5 text-xs font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => submitReject(true)}
              disabled={isProcessing}
              className="button-contrast inline-flex items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-xs font-bold text-white transition-colors hover:bg-rose-500 disabled:opacity-50"
            >
              {isProcessing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <X className="h-3.5 w-3.5" />
              )}
              {isProcessing ? 'Rejecting…' : 'Reject & next'}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="space-y-2">
            <p className="text-xs font-semibold text-white">
              Reason <span className="font-normal text-faint">· optional</span>
            </p>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {REJECT_REASONS.map((r) => {
                const selected = rejectReason === r;
                return (
                  <button
                    key={r}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setRejectReason(selected ? '' : r)}
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-left text-xs font-semibold transition-colors ${
                      selected
                        ? 'border-rose-400/60 bg-rose-500/15 text-white'
                        : 'border-line bg-ink text-dim hover:border-lineS hover:text-white'
                    }`}
                  >
                    {r}
                    {selected && <Check className="h-3.5 w-3.5 shrink-0 text-rose-300" />}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="reject-note" className="block text-xs font-semibold text-white">
              Note <span className="font-normal text-faint">· optional</span>
            </label>
            <input
              id="reject-note"
              type="text"
              value={rejectNote}
              onChange={(e) => setRejectNote(e.target.value)}
              placeholder="Anything useful for the team…"
              className={inputCls}
            />
          </div>
        </div>
      </Modal>
    </div>
  );
};

export default ReviewView;
