import React, { useEffect, useMemo, useState } from 'react';
import {
  FolderOpen,
  Download,
  Play,
  ArrowLeft,
  Search,
  Clock,
  Film,
  ChevronRight,
  Flame,
  Trash2,
  Copy,
  FileText,
  Type,
  X,
  Maximize2,
} from 'lucide-react';
import { Clip, Streamer, clipLayoutLabel, clipLayoutAspect } from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import {
  scoreTone,
  ScoreFilterKey,
  SCORE_FILTERS,
  matchesScoreFilter,
  PostingScoreFilterKey,
  POSTING_SCORE_FILTERS,
  matchesPostingScoreFilter,
} from '../score';
import { PageHeader, Badge, inputCls, selectCls, cardCls, platformTone } from '../ui';
import type { Tone } from '../ui';

interface CollectionsViewProps {
  streamers: Streamer[];
  clips: Clip[];
  onOpenInReview: (clipId: number) => void;
  onDeleteClips: (ids: number[]) => Promise<{ deleted_count: number; deleted_ids: number[]; not_found_ids: number[] }>;
  isAdmin?: boolean;
  isTrial?: boolean;
  hiddenTrialClips?: number;
  onOpenBilling?: () => void;
}

const STATUS_TONE: Record<string, Tone> = {
  pending_review: 'warn',
  approved: 'ok',
  published: 'info',
  rejected: 'danger',
};

export const CollectionsView: React.FC<CollectionsViewProps> = ({
  streamers,
  clips,
  onOpenInReview,
  onDeleteClips,
  isAdmin = false,
  isTrial = false,
  hiddenTrialClips = 0,
  onOpenBilling,
}) => {
  const feedback = useFeedback();
  const [selectedStreamerId, setSelectedStreamerId] = useState<number | null>(
    streamers.length === 1 ? streamers[0].id : null
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [scoreFilter, setScoreFilter] = useState<ScoreFilterKey>('all');
  const [postingScoreFilter, setPostingScoreFilter] = useState<PostingScoreFilterKey>('all');
  const [sortBy, setSortBy] = useState<'newest' | 'score' | 'posting'>('newest');
  const [playingClipId, setPlayingClipId] = useState<number | null>(null);
  const [previewClip, setPreviewClip] = useState<Clip | null>(null);
  const [selectedClipIds, setSelectedClipIds] = useState<number[]>([]);
  const [isDeleting, setIsDeleting] = useState(false);

  // Keep the selection honest when clips are deleted (or expire) elsewhere.
  useEffect(() => {
    const existing = new Set(clips.map((c) => c.id));
    setSelectedClipIds((current) => {
      const next = current.filter((id) => existing.has(id));
      return next.length === current.length ? current : next;
    });
  }, [clips]);

  const collections = useMemo(() => {
    const map = new Map<number, { streamer: Streamer | null; clips: Clip[] }>();
    for (const s of streamers) {
      map.set(s.id, { streamer: s, clips: [] });
    }
    for (const clip of clips) {
      const entry = map.get(clip.streamer_id);
      if (entry) {
        entry.clips.push(clip);
      } else {
        map.set(clip.streamer_id, { streamer: null, clips: [clip] });
      }
    }
    return Array.from(map.entries())
      .map(([streamerId, { streamer, clips: sClips }]) => {
        const sorted = [...sClips].sort((a, b) => b.id - a.id);
        const scored = sorted.filter((c) => typeof c.score === 'number');
        const avgScore = scored.length
          ? Math.round(scored.reduce((sum, c) => sum + (c.score || 0), 0) / scored.length)
          : null;
        return {
          streamerId,
          displayName: streamer?.display_name || `Streamer #${streamerId}`,
          channelId: streamer?.channel_id || '',
          platform: streamer?.platform || 'tiktok',
          liveStatus: streamer?.live_status || 'offline',
          clips: sorted,
          avgScore,
          pendingCount: sorted.filter((c) => c.approval_status === 'pending_review').length,
          approvedCount: sorted.filter((c) => c.approval_status === 'approved' || c.approval_status === 'published').length,
          latestClip: sorted[0] || null,
        };
      })
      .sort((a, b) => b.clips.length - a.clips.length);
  }, [streamers, clips]);

  const activeCollection = useMemo(
    () => collections.find((c) => c.streamerId === selectedStreamerId) || null,
    [collections, selectedStreamerId]
  );

  const filteredCollections = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return collections;
    return collections.filter(
      (c) =>
        c.displayName.toLowerCase().includes(q) ||
        c.channelId.toLowerCase().includes(q)
    );
  }, [collections, searchQuery]);

  const filteredClips = useMemo(() => {
    if (!activeCollection) return [];
    const q = searchQuery.trim().toLowerCase();
    const list = activeCollection.clips.filter((c) => {
      if (statusFilter !== 'all' && c.approval_status !== statusFilter) return false;
      if (!matchesScoreFilter(c.score, scoreFilter)) return false;
      if (!matchesPostingScoreFilter(c.ready_to_post_score, postingScoreFilter)) return false;
      if (
        q &&
        !(c.title || '').toLowerCase().includes(q) &&
        !(c.context_summary || '').toLowerCase().includes(q) &&
        !(c.description || '').toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
    if (sortBy === 'score') {
      return [...list].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
    }
    if (sortBy === 'posting') {
      return [...list].sort((a, b) => (b.ready_to_post_score ?? 0) - (a.ready_to_post_score ?? 0));
    }
    return list;
  }, [activeCollection, searchQuery, statusFilter, scoreFilter, postingScoreFilter, sortBy]);

  const visibleClipIds = useMemo(() => filteredClips.map((clip) => clip.id), [filteredClips]);
  const allVisibleSelected =
    visibleClipIds.length > 0 && visibleClipIds.every((id) => selectedClipIds.includes(id));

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

  /** Copy one clip's publishing text; the fallback covers non-secure origins. */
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

  const trialBanner = isTrial ? (
    <div className={`${cardCls} flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between`}>
      <p className="text-xs leading-relaxed text-dim">
        <span className="font-semibold text-white">Free trial collections.</span> You can see clips
        scored 75 to 87.9 from your streamer. Clips scored 88 and above and raw Segments are on paid
        plans.
        {hiddenTrialClips > 0 && (
          <>
            {' '}
            <span className="font-semibold text-white">
              {hiddenTrialClips} more clip{hiddenTrialClips === 1 ? '' : 's'} unlock on a paid plan.
            </span>
          </>
        )}
      </p>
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
  ) : null;

  if (activeCollection) {
    return (
      <div className="space-y-6">
        <PageHeader
          icon={FolderOpen}
          eyebrow="Collection"
          accent="cyan"
          title={activeCollection.displayName}
          subtitle={`${activeCollection.clips.length} total clip${activeCollection.clips.length === 1 ? '' : 's'} in this collection`}
          leading={
            collections.length > 1 ? (
              <button
                type="button"
                onClick={() => {
                  setSelectedStreamerId(null);
                  setPlayingClipId(null);
                  setSelectedClipIds([]);
                  setSearchQuery('');
                  setStatusFilter('all');
                  setScoreFilter('all');
                  setPostingScoreFilter('all');
                  setSortBy('newest');
                }}
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-line bg-panel2 text-dim transition-colors hover:text-white"
                title="Back to all streamers"
              >
                <ArrowLeft className="h-4 w-4" />
              </button>
            ) : undefined
          }
          actions={
            <>
              <Badge tone={platformTone(activeCollection.platform).tone}>
                {platformTone(activeCollection.platform).label}
              </Badge>
              <div className="relative w-full sm:w-auto">
                <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search clip headlines…"
                  className={`${inputCls} w-full pl-8 sm:w-52`}
                />
              </div>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className={selectCls}
              >
                <option value="all">All ({activeCollection.clips.length})</option>
                <option value="pending_review">Pending ({activeCollection.pendingCount})</option>
                <option value="approved">Approved</option>
                <option value="published">Published</option>
                <option value="rejected">Rejected</option>
              </select>
              <select
                value={scoreFilter}
                onChange={(e) => setScoreFilter(e.target.value as ScoreFilterKey)}
                className={selectCls}
                title="Filter by AI virality score"
              >
                {SCORE_FILTERS.map((s) => (
                  <option key={s.key} value={s.key}>{s.label}</option>
                ))}
              </select>
              <select
                value={postingScoreFilter}
                onChange={(e) => setPostingScoreFilter(e.target.value as PostingScoreFilterKey)}
                className={selectCls}
                title="Filter by Ready to Post score"
              >
                {POSTING_SCORE_FILTERS.map((s) => (
                  <option key={s.key} value={s.key}>{s.label}</option>
                ))}
              </select>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as 'newest' | 'score' | 'posting')}
                className={selectCls}
                title="Sort clips"
              >
                <option value="newest">Newest first</option>
                <option value="score">Highest AI score</option>
                <option value="posting">Highest posting score</option>
              </select>
            </>
          }
        />

        {trialBanner}

        {isAdmin && (
          <div className={`${cardCls} flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-4 py-3`}>
            <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
              <input
                type="checkbox"
                checked={allVisibleSelected}
                onChange={toggleSelectAll}
                disabled={isDeleting || filteredClips.length === 0}
                className="h-3.5 w-3.5 cursor-pointer accent-tally"
                aria-label="Select all clips in this collection"
              />
              {selectedClipIds.length > 0
                ? `${selectedClipIds.length} selected`
                : `Select all (${filteredClips.length})`}
            </label>
            <button
              type="button"
              onClick={handleDeleteSelected}
              disabled={isDeleting || selectedClipIds.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg border border-danger/30 bg-danger/10 px-3 py-1.5 text-[11px] font-bold text-danger transition-colors hover:bg-danger/20 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {isDeleting ? 'Deleting…' : `Delete${selectedClipIds.length > 0 ? ` (${selectedClipIds.length})` : ''}`}
            </button>
          </div>
        )}

        {filteredClips.length === 0 ? (
          <div className={`${cardCls} flex flex-col items-center justify-center gap-3 px-6 py-16 text-center text-sm text-dim`}>
            <p>
              {activeCollection.clips.length === 0
                ? `No clips in ${activeCollection.displayName}'s collection right now.`
                : `No clips match your filter for ${activeCollection.displayName}.`}
            </p>
            {activeCollection.clips.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setStatusFilter('all');
                  setScoreFilter('all');
                  setPostingScoreFilter('all');
                  setSortBy('newest');
                }}
                className="rounded-xl border border-line bg-panel2 px-4 py-2 text-xs font-bold text-white transition-colors hover:border-tally/50 hover:text-tally"
              >
                Reset filters
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
            {filteredClips.map((clip) => {
              const isPlaying = playingClipId === clip.id;
              const isSelected = selectedClipIds.includes(clip.id);
              return (
                <div key={clip.id} className={`${cardCls} flex flex-col justify-between overflow-hidden transition-colors hover:border-lineS ${isSelected ? 'ring-1 ring-tally/60' : ''}`}>
                  <div className={`media-contrast relative ${clipLayoutAspect(clip.clip_layout) === '16:9' ? 'aspect-video' : 'aspect-[9/16]'} max-h-[360px] w-full overflow-hidden bg-black`}>
                    {isPlaying ? (
                      <video
                        src={api.clipPreviewUrl(clip.id, clip.file_size_bytes)}
                        poster={api.clipThumbUrl(clip.id, 540, clip.file_size_bytes)}
                        controls
                        autoPlay
                        playsInline
                        className="h-full w-full bg-black object-contain"
                      />
                    ) : (
                      <>
                        <img
                          src={api.clipThumbUrl(clip.id, 400, clip.file_size_bytes)}
                          alt={clip.title}
                          loading="lazy"
                          decoding="async"
                          className="h-full w-full object-cover"
                        />
                        <button
                          type="button"
                          onClick={() => { setPlayingClipId(clip.id); api.markClipViewed(clip.id); }}
                          className="group absolute inset-0 flex items-center justify-center bg-black/30 transition-colors hover:bg-black/45"
                        >
                          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-white/90 text-black shadow-xl transition-transform group-hover:scale-105">
                            <Play className="ml-0.5 h-5 w-5 fill-current" />
                          </span>
                        </button>
                      </>
                    )}
                    <div className="absolute left-2.5 top-2.5 flex items-center gap-2">
                      {isAdmin && (
                        <label className="flex h-5 w-5 cursor-pointer items-center justify-center rounded-md bg-black/70 ring-1 ring-white/20">
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleClipSelection(clip.id)}
                            className="h-3.5 w-3.5 cursor-pointer accent-tally"
                            aria-label={`Select ${clip.title}`}
                          />
                        </label>
                      )}
                      <Badge tone={STATUS_TONE[clip.approval_status] || 'warn'}>
                        {clip.approval_status.replace('_', ' ')}
                      </Badge>
                    </div>
                    {typeof clip.score === 'number' && (
                      <div
                        className={`absolute right-2.5 top-2.5 inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold tabular-nums ${scoreTone(clip.score)}`}
                        title={`AI virality score ${Math.round(clip.score)}/100`}
                      >
                        <Flame className="h-3 w-3" />
                        {Math.round(clip.score)}
                      </div>
                    )}
                    <button
                      type="button"
                      onClick={() => { setPreviewClip(clip); api.markClipViewed(clip.id); }}
                      title="Quick preview popup"
                      className="absolute bottom-2.5 left-2.5 inline-flex items-center gap-1 rounded-md bg-black/75 px-2 py-0.5 text-[10px] font-semibold text-white transition-colors hover:bg-black/95"
                    >
                      <Maximize2 className="h-3 w-3" />
                      Preview
                    </button>
                    <div className="absolute bottom-2.5 right-2.5 flex items-center gap-1 rounded-md bg-black/75 px-2 py-0.5 text-[10px] font-bold text-white">
                      <Clock className="h-3 w-3" />
                      {Math.round(clip.duration_seconds)}s
                    </div>
                  </div>

                  <div className="flex flex-1 flex-col justify-between gap-2.5 p-3.5">
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2 text-[11px] text-faint">
                        <span className="truncate font-semibold text-tally">{activeCollection.displayName}</span>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {typeof clip.ready_to_post_score === 'number' && (
                            <span
                              className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300 tabular-nums"
                              title="Ready-to-Post score"
                            >
                              Post {Math.round(clip.ready_to_post_score)}
                            </span>
                          )}
                          <span className="rounded-md border border-line bg-panel2 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                            {clipLayoutLabel(clip.clip_layout)}
                          </span>
                        </div>
                      </div>
                      <h3 className="line-clamp-2 text-[13px] font-semibold leading-snug text-white" title={clip.title}>
                        {clip.title}
                      </h3>
                      {clip.context_summary && (
                        <p className="line-clamp-2 text-[11px] leading-relaxed text-slate-300/85" title={clip.context_summary}>
                          {clip.context_summary}
                        </p>
                      )}
                      <p className="text-[10px] text-faint">{new Date(clip.created_at).toLocaleString()}</p>
                    </div>

                    <div className="flex flex-col gap-2 border-t border-line pt-2.5">
                      <div className="flex items-center gap-1.5">
                        <a
                          href={api.clipDownloadUrl(clip.id)}
                          download
                          className="button-contrast inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-tally px-3 py-2 text-xs font-bold transition-colors hover:bg-tally-dim"
                        >
                          <Download className="h-3.5 w-3.5" />
                          Download
                        </a>
                        <button
                          type="button"
                          onClick={() => onOpenInReview(clip.id)}
                          className="inline-flex items-center justify-center gap-1 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
                        >
                          Review
                        </button>
                      </div>
                      <div className="grid grid-cols-3 gap-1.5">
                        <button
                          type="button"
                          onClick={() => copyText('Headline', clip.title)}
                          title="Copy headline"
                          className="inline-flex items-center justify-center gap-1 rounded-lg border border-line bg-panel2 px-2 py-1.5 text-[11px] font-medium text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
                        >
                          <Type className="h-3 w-3" />
                          <span>Headline</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => copyPostingPrompt(clip.id)}
                          title="Copy AI posting prompt & transcript (paste into ChatGPT or Claude)"
                          className="inline-flex items-center justify-center gap-1 rounded-lg border border-line bg-panel2 px-2 py-1.5 text-[11px] font-medium text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
                        >
                          <FileText className="h-3 w-3" />
                          <span>Prompt</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => copyText('Caption', [clip.description, clip.tags].filter(Boolean).join('\n\n'))}
                          title="Copy caption and hashtags"
                          className="inline-flex items-center justify-center gap-1 rounded-lg border border-line bg-panel2 px-2 py-1.5 text-[11px] font-medium text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
                        >
                          <Copy className="h-3 w-3" />
                          <span>Caption</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        icon={FolderOpen}
        eyebrow="Collections"
        accent="cyan"
        title="Clips by Streamer"
        subtitle="Open any streamer to browse, preview and download every clip made from their streams."
        actions={
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Find a streamer…"
              className={`${inputCls} w-56 pl-8`}
            />
          </div>
        }
      />

      {trialBanner}

      {filteredCollections.length === 0 ? (
        <div className={`${cardCls} px-6 py-16 text-center text-sm text-dim`}>
          No streamer collections found yet.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
          {filteredCollections.map((col) => (
            <button
              key={col.streamerId}
              type="button"
              onClick={() => {
                setSelectedStreamerId(col.streamerId);
                setSelectedClipIds([]);
                setSearchQuery('');
                setStatusFilter('all');
                setScoreFilter('all');
              }}
              className={`${cardCls} group space-y-4 p-4 text-left transition-colors hover:border-tally/50`}
            >
              <div className="flex items-center justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-tally/10 text-base font-bold text-tally">
                    {col.displayName.slice(0, 2).toUpperCase()}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-semibold text-white">{col.displayName}</span>
                      <Badge tone={platformTone(col.platform).tone}>
                        {platformTone(col.platform).label}
                      </Badge>
                      {col.avgScore !== null && (
                        <span
                          className={`inline-flex items-center gap-0.5 rounded-full border px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${scoreTone(col.avgScore)}`}
                          title="Average clip score"
                        >
                          <Flame className="h-2.5 w-2.5" />
                          {col.avgScore}
                        </span>
                      )}
                    </div>
                    <p className="truncate text-xs text-faint">@{col.channelId || 'channel'}</p>
                  </div>
                </div>
                <ChevronRight className="h-4 w-4 shrink-0 text-faint transition-colors group-hover:text-tally" />
              </div>

              {col.latestClip ? (
                <div className="media-contrast relative h-40 w-full overflow-hidden rounded-xl border border-line bg-black">
                  <img
                    src={api.clipThumbUrl(col.latestClip.id, 480, col.latestClip.file_size_bytes)}
                    alt={col.latestClip.title}
                    loading="lazy"
                    decoding="async"
                    className="h-full w-full object-cover opacity-85 transition-opacity group-hover:opacity-100"
                  />
                  <div className="absolute inset-x-0 bottom-0 bg-black/80 p-2.5">
                    <p className="line-clamp-2 text-[11px] font-semibold text-white">{col.latestClip.title}</p>
                  </div>
                </div>
              ) : (
                <div className="flex h-40 w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-line bg-ink text-xs text-faint">
                  <Film className="h-5 w-5" />
                  <span>No clips rendered yet</span>
                </div>
              )}

              <div className="flex items-center justify-between pt-1 text-xs">
                <span className="font-bold text-white">
                  {col.clips.length} clip{col.clips.length === 1 ? '' : 's'}
                </span>
                <div className="flex items-center gap-3 text-[11px]">
                  {col.pendingCount > 0 && (
                    <span className="font-semibold text-amber-300">{col.pendingCount} pending</span>
                  )}
                  {col.approvedCount > 0 && (
                    <span className="font-semibold text-emerald-400">{col.approvedCount} ready</span>
                  )}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}

      {previewClip && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
          onClick={() => setPreviewClip(null)}
        >
          <div
            className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
              <div className="min-w-0">
                <p className="truncate text-sm font-bold text-white">{previewClip.title}</p>
                <div className="mt-0.5 flex items-center gap-2 text-[11px] text-faint">
                  <span>{Math.round(previewClip.duration_seconds)}s</span>
                  <span>•</span>
                  <span>{clipLayoutLabel(previewClip.clip_layout)}</span>
                  {typeof previewClip.score === 'number' && (
                    <>
                      <span>•</span>
                      <span className="text-slate-300">Score {Math.round(previewClip.score)}</span>
                    </>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPreviewClip(null)}
                className="rounded-lg border border-line bg-panel2 p-1.5 text-slate-300 transition-colors hover:text-white"
                aria-label="Close preview"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto bg-black">
              <video
                src={api.clipPreviewUrl(previewClip.id, previewClip.file_size_bytes)}
                poster={api.clipThumbUrl(previewClip.id, 720, previewClip.file_size_bytes)}
                controls
                autoPlay
                playsInline
                className="max-h-[58vh] w-full bg-black object-contain"
              />
            </div>
            {previewClip.context_summary && (
              <div className="border-t border-line bg-panel2/50 px-4 py-2.5 text-xs leading-relaxed text-slate-300">
                {previewClip.context_summary}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
              <a
                href={api.clipDownloadUrl(previewClip.id)}
                download
                className="button-contrast inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-tally px-4 py-2 text-xs font-bold transition-colors hover:bg-tally-dim sm:flex-none"
              >
                <Download className="h-3.5 w-3.5" />
                Download
              </a>
              <button
                type="button"
                onClick={() => copyText('Headline', previewClip.title)}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
              >
                <Type className="h-3.5 w-3.5" />
                Headline
              </button>
              <button
                type="button"
                onClick={() => copyPostingPrompt(previewClip.id)}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
              >
                <FileText className="h-3.5 w-3.5" />
                Prompt
              </button>
              <button
                type="button"
                onClick={() => {
                  const id = previewClip.id;
                  setPreviewClip(null);
                  onOpenInReview(id);
                }}
                className="ml-auto inline-flex items-center justify-center gap-1 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-slate-300 transition-colors hover:border-tally/50 hover:text-white"
              >
                Open Review
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
