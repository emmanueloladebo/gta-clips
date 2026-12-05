import React, { useMemo, useState } from 'react';
import {
  FolderOpen,
  Download,
  Play,
  ArrowLeft,
  Search,
  Clock,
  Film,
  ExternalLink,
  CheckCircle2,
  ChevronRight,
  Sparkles,
} from 'lucide-react';
import { Clip, Streamer, clipLayoutLabel } from '../types';
import { api } from '../api';
import { scoreTone, ScoreFilterKey, SCORE_FILTERS, matchesScoreFilter } from '../score';

interface CollectionsViewProps {
  streamers: Streamer[];
  clips: Clip[];
  onOpenInReview: (clipId: number) => void;
}

const STATUS_BADGE: Record<string, string> = {
  pending_review: 'bg-amber-500/10 text-amber-300 border-amber-500/30',
  approved: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30',
  published: 'bg-sky-500/10 text-sky-300 border-sky-500/30',
  rejected: 'bg-rose-500/10 text-rose-300 border-rose-500/30',
};

export const CollectionsView: React.FC<CollectionsViewProps> = ({
  streamers,
  clips,
  onOpenInReview,
}) => {
  const [selectedStreamerId, setSelectedStreamerId] = useState<number | null>(
    streamers.length === 1 ? streamers[0].id : null
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [scoreFilter, setScoreFilter] = useState<ScoreFilterKey>('all');
  const [playingClipId, setPlayingClipId] = useState<number | null>(null);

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
    return activeCollection.clips.filter((c) => {
      if (statusFilter !== 'all' && c.approval_status !== statusFilter) return false;
      if (!matchesScoreFilter(c.score, scoreFilter)) return false;
      if (q && !(c.title || '').toLowerCase().includes(q) && !(c.description || '').toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [activeCollection, searchQuery, statusFilter, scoreFilter]);

  if (activeCollection) {
    return (
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            {collections.length > 1 && (
              <button
                type="button"
                onClick={() => {
                  setSelectedStreamerId(null);
                  setPlayingClipId(null);
                  setSearchQuery('');
                  setStatusFilter('all');
                  setScoreFilter('all');
                }}
                className="p-2 rounded-xl bg-vice-card border border-vice-border text-slate-300 hover:text-white hover:border-slate-600 transition-colors"
                title="Back to all streamers"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
            )}
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-xl font-black text-white">{activeCollection.displayName}</h1>
                <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-vice-cyan/10 text-vice-cyan border border-vice-cyan/30">
                  {activeCollection.platform}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                {activeCollection.clips.length} total clip{activeCollection.clips.length === 1 ? '' : 's'} in this collection
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search clip headlines..."
                className="pl-8 pr-3 py-2 rounded-xl bg-vice-card border border-vice-border text-xs text-white placeholder-slate-500 focus:outline-none focus:border-vice-pink"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-2 rounded-xl bg-vice-card border border-vice-border text-xs text-slate-200 focus:outline-none focus:border-vice-pink"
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
              className="px-3 py-2 rounded-xl bg-vice-card border border-vice-border text-xs text-slate-200 focus:outline-none focus:border-vice-pink"
              title="Filter by AI virality score"
            >
              {SCORE_FILTERS.map((s) => (
                <option key={s.key} value={s.key}>{s.label}</option>
              ))}
            </select>
            <span className="text-[11px] font-semibold text-slate-400 tabular-nums">
              {filteredClips.length} shown
            </span>
          </div>
        </div>

        {/* Clips Grid */}
        {filteredClips.length === 0 ? (
          <div className="p-12 rounded-2xl bg-vice-card border border-vice-border text-center text-slate-400 text-sm">
            No clips match your filter for {activeCollection.displayName}.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
            {filteredClips.map((clip) => {
              const isPlaying = playingClipId === clip.id;
              return (
                <div
                  key={clip.id}
                  className="rounded-2xl bg-vice-card border border-vice-border overflow-hidden flex flex-col justify-between hover:border-slate-700 transition-all"
                >
                  {/* Video / Thumbnail */}
                  <div className="relative aspect-[9/16] max-h-[380px] w-full bg-black overflow-hidden">
                    {isPlaying ? (
                      <video
                        src={`/api/clips/${clip.id}/stream`}
                        poster={`/api/clips/${clip.id}/thumbnail`}
                        controls
                        autoPlay
                        playsInline
                        className="w-full h-full object-contain bg-black"
                      />
                    ) : (
                      <>
                        <img
                          src={`/api/clips/${clip.id}/thumbnail`}
                          alt={clip.title}
                          loading="lazy"
                          className="w-full h-full object-cover"
                        />
                        <button
                          type="button"
                          onClick={() => setPlayingClipId(clip.id)}
                          className="absolute inset-0 bg-black/30 hover:bg-black/45 flex items-center justify-center transition-colors group"
                        >
                          <div className="w-12 h-12 rounded-full bg-white/90 group-hover:scale-105 flex items-center justify-center text-black shadow-xl transition-transform">
                            <Play className="w-5 h-5 fill-current ml-0.5" />
                          </div>
                        </button>
                      </>
                    )}
                    <div className="absolute top-2.5 left-2.5 flex items-center gap-1.5">
                      <span
                        className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border backdrop-blur-md ${
                          STATUS_BADGE[clip.approval_status] || STATUS_BADGE.pending_review
                        }`}
                      >
                        {clip.approval_status.replace('_', ' ')}
                      </span>
                    </div>
                    {typeof clip.score === 'number' && (
                      <div
                        className={`absolute top-2.5 right-2.5 inline-flex items-center gap-1 text-[10px] font-black tabular-nums px-2 py-0.5 rounded-full border backdrop-blur-md ${scoreTone(clip.score)}`}
                        title={`AI virality score ${Math.round(clip.score)}/100`}
                      >
                        <Sparkles className="w-3 h-3" />
                        {Math.round(clip.score)}
                      </div>
                    )}
                    <div className="absolute bottom-2.5 right-2.5 px-2 py-0.5 rounded-md bg-black/75 text-[10px] font-bold text-white flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      {Math.round(clip.duration_seconds)}s
                    </div>
                  </div>

                  {/* Info + Actions */}
                  <div className="p-4 space-y-3 flex-1 flex flex-col justify-between">
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-[11px] text-slate-400">
                        <span className="font-semibold text-vice-cyan">{activeCollection.displayName}</span>
                        <span>{clipLayoutLabel(clip.clip_layout)}</span>
                      </div>
                      <h3 className="text-xs font-bold text-white leading-snug line-clamp-3" title={clip.title}>
                        {clip.title}
                      </h3>
                      <p className="text-[11px] text-slate-500">
                        {new Date(clip.created_at).toLocaleString()}
                      </p>
                    </div>

                    <div className="flex items-center gap-2 pt-2 border-t border-vice-border">
                      <a
                        href={api.clipDownloadUrl(clip.id)}
                        download
                        className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-gradient-to-r from-vice-pink to-vice-orange text-white text-xs font-bold hover:opacity-95 transition-opacity"
                      >
                        <Download className="w-3.5 h-3.5" />
                        Download
                      </a>
                      <button
                        type="button"
                        onClick={() => onOpenInReview(clip.id)}
                        className="inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-xs font-semibold text-slate-300 hover:text-white hover:border-slate-600 transition-colors"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        Review
                      </button>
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
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-vice-cyan">
            <FolderOpen className="w-3.5 h-3.5" />
            Collections
          </div>
          <h1 className="text-xl font-black text-white mt-0.5">Clips by Streamer</h1>
          <p className="text-xs text-slate-400">
            Click any streamer to view and download all clips made from their streams.
          </p>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Find a streamer..."
            className="pl-8 pr-3 py-2 rounded-xl bg-vice-card border border-vice-border text-xs text-white placeholder-slate-500 focus:outline-none focus:border-vice-pink"
          />
        </div>
      </div>

      {filteredCollections.length === 0 ? (
        <div className="p-12 rounded-2xl bg-vice-card border border-vice-border text-center text-slate-400 text-sm">
          No streamer collections found yet.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {filteredCollections.map((col) => (
            <button
              key={col.streamerId}
              type="button"
              onClick={() => {
                setSelectedStreamerId(col.streamerId);
                setSearchQuery('');
                setStatusFilter('all');
                setScoreFilter('all');
              }}
              className="text-left rounded-2xl bg-vice-card border border-vice-border hover:border-vice-pink/50 p-4 space-y-4 transition-all group"
            >
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-11 h-11 rounded-xl bg-gradient-to-tr from-vice-pink/30 to-vice-cyan/30 border border-vice-border flex items-center justify-center font-black text-white text-base shrink-0">
                    {col.displayName.slice(0, 2).toUpperCase()}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-white text-sm truncate">{col.displayName}</span>
                      <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-vice-dark text-slate-300 border border-vice-border">
                        {col.platform}
                      </span>
                      {col.avgScore !== null && (
                        <span
                          className={`inline-flex items-center gap-0.5 text-[10px] font-black tabular-nums px-1.5 py-0.5 rounded-full border ${scoreTone(col.avgScore)}`}
                          title="Average clip score"
                        >
                          <Sparkles className="w-2.5 h-2.5" />
                          {col.avgScore}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-400 truncate">@{col.channelId || 'channel'}</p>
                  </div>
                </div>
                <ChevronRight className="w-4 h-4 text-slate-500 group-hover:text-vice-pink transition-colors shrink-0" />
              </div>

              {col.latestClip ? (
                <div className="relative h-40 w-full rounded-xl overflow-hidden bg-black border border-vice-border">
                  <img
                    src={`/api/clips/${col.latestClip.id}/thumbnail`}
                    alt={col.latestClip.title}
                    loading="lazy"
                    className="w-full h-full object-cover opacity-85 group-hover:opacity-100 transition-opacity"
                  />
                  <div className="absolute inset-x-0 bottom-0 p-2.5 bg-gradient-to-t from-black/90 via-black/60 to-transparent">
                    <p className="text-[11px] font-semibold text-white line-clamp-2">
                      {col.latestClip.title}
                    </p>
                  </div>
                </div>
              ) : (
                <div className="h-40 w-full rounded-xl bg-vice-dark border border-vice-border flex flex-col items-center justify-center text-slate-500 text-xs gap-1.5">
                  <Film className="w-5 h-5" />
                  <span>No clips rendered yet</span>
                </div>
              )}

              <div className="flex items-center justify-between text-xs pt-1">
                <span className="font-bold text-white">
                  {col.clips.length} clip{col.clips.length === 1 ? '' : 's'}
                </span>
                <div className="flex items-center gap-3 text-[11px]">
                  {col.pendingCount > 0 && (
                    <span className="text-amber-300 font-semibold">{col.pendingCount} pending</span>
                  )}
                  {col.approvedCount > 0 && (
                    <span className="text-emerald-400 font-semibold inline-flex items-center gap-1">
                      <CheckCircle2 className="w-3 h-3" /> {col.approvedCount} ready
                    </span>
                  )}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
