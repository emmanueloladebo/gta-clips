import React, { useEffect, useRef, useState } from 'react';
import {
  Search,
  Play,
  Download,
  Clock,
  CheckSquare,
  Square,
  Layers,
  RefreshCw,
  Scissors,
  Lock,
} from 'lucide-react';
import { api } from '../api';
import { SegmentSearchItem, Streamer } from '../types';
import { useFeedback } from '../feedback';
import { ClipEditorOverlay } from './ClipEditorOverlay';
import {
  Badge,
  PageHeader,
  btnGhost,
  btnPrimary,
  cardCls,
  cardHoverCls,
  inputCls,
  insetCls,
  selectCls,
} from '../ui';

interface SegmentsViewProps {
  streamers: Streamer[];
  onClipCreated?: () => void;
  isTrial?: boolean;
  onOpenBilling?: () => void;
}

function formatBytes(bytes: number): string {
  if (!bytes) return '0 MB';
  const mb = bytes / (1024 * 1024);
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  return `${mb.toFixed(1)} MB`;
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return iso;
  }
}

function formatOffset(sec?: number | null): string {
  if (sec === null || sec === undefined) return '';
  const total = Math.max(0, Math.floor(sec));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export const SegmentsView: React.FC<SegmentsViewProps> = ({
  streamers,
  onClipCreated,
  isTrial = false,
  onOpenBilling,
}) => {
  const feedback = useFeedback();
  const [query, setQuery] = useState('');
  const [streamerId, setStreamerId] = useState<number | undefined>(undefined);
  const [segments, setSegments] = useState<SegmentSearchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSegment, setActiveSegment] = useState<SegmentSearchItem | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [merging, setMerging] = useState(false);
  const [clippingSegment, setClippingSegment] = useState<SegmentSearchItem | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const runSearch = async (qVal = query, sVal = streamerId) => {
    if (isTrial) return;
    setLoading(true);
    setError(null);
    try {
      const rows = await api.searchSegments(qVal, sVal, 50);
      setSegments(rows);
      if (rows.length > 0 && !activeSegment) {
        setActiveSegment(rows[0]);
      }
    } catch (err: any) {
      setError(err?.message || 'Could not load segments');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!isTrial) runSearch('', undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isTrial]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(query, streamerId);
  };

  const handleWatch = (seg: SegmentSearchItem) => {
    setActiveSegment(seg);
    if (window.innerWidth < 1024 && videoRef.current) {
      videoRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  };

  const handleVideoLoadedMetadata = () => {
    if (
      videoRef.current &&
      activeSegment?.match_offset_sec !== null &&
      activeSegment?.match_offset_sec !== undefined
    ) {
      videoRef.current.currentTime = activeSegment.match_offset_sec;
    }
  };

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id)
        ? prev.filter((item) => item !== id)
        : prev.length >= 6
          ? prev
          : [...prev, id],
    );
  };

  const handleDownloadMerged = async () => {
    if (selectedIds.length === 0) return;
    setMerging(true);
    setError(null);
    try {
      await api.downloadMergedSegments(selectedIds);
      feedback.success('Merged MP4 is downloading.');
    } catch (err: any) {
      setError(err?.message || 'Failed to join and download segments');
    } finally {
      setMerging(false);
    }
  };

  if (isTrial) {
    return (
      <div className="space-y-5">
        <PageHeader
          icon={Search}
          eyebrow="Paid plans"
          title="Live Segments"
          subtitle="Search what was said on stream, watch segments, or join back-to-back parts into one MP4."
        />
        <div className={`${cardCls} mx-auto max-w-xl p-6 text-center`}>
          <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl border border-line bg-panel2 text-dim">
            <Lock className="h-5 w-5" />
          </span>
          <h2 className="mt-4 font-display text-lg font-bold text-white">Segments are on paid plans</h2>
          <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-dim">
            The free trial includes clips scored 75 to 87.9 from your one streamer. Upgrade to search
            raw recordings, watch segments, download them, and cut your own clips.
          </p>
          {onOpenBilling && (
            <button type="button" onClick={onOpenBilling} className={`${btnPrimary} mt-5`}>
              See paid plans
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        icon={Search}
        eyebrow="Scratch Disk · Last 24 Hours"
        title="Live Segments"
        subtitle="Search what was said on stream, watch segments, or join back-to-back parts into one MP4."
        actions={
          selectedIds.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="tally">{selectedIds.length} / 6 selected</Badge>
              <button
                type="button"
                onClick={handleDownloadMerged}
                disabled={merging}
                className={btnPrimary}
              >
                <Layers className="h-4 w-4" />
                {merging ? 'Joining MP4...' : 'Join & Download MP4'}
              </button>
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className={btnGhost}
              >
                Clear
              </button>
            </div>
          ) : undefined
        }
      />

      <div className={`${cardCls} p-4`}>
        <form onSubmit={handleSubmit} className="flex flex-col gap-2.5 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search words said on stream (e.g. story time, train, name)..."
              className={`${inputCls} pl-10`}
            />
          </div>
          <select
            value={streamerId ?? ''}
            onChange={(e) => {
              const val = e.target.value ? Number(e.target.value) : undefined;
              setStreamerId(val);
              runSearch(query, val);
            }}
            className={selectCls}
          >
            <option value="">All streamers</option>
            {streamers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.display_name || s.channel_id}
              </option>
            ))}
          </select>
          <button type="submit" disabled={loading} className={btnPrimary}>
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Search
          </button>
        </form>

        {error && (
          <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs font-medium text-rose-300">
            {error}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-7">
          {segments.length === 0 && !loading ? (
            <div className={`${cardCls} p-10 text-center text-sm text-dim`}>
              No matching segments found on scratch disk right now.
            </div>
          ) : (
            segments.map((seg) => {
              const isSelected = selectedIds.includes(seg.id);
              const isActive = activeSegment?.id === seg.id;
              return (
                <div
                  key={seg.id}
                  className={`${cardCls} ${cardHoverCls} p-4 ${
                    isActive ? 'border-accent/60 bg-panel2/60' : ''
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <button
                        type="button"
                        onClick={() => toggleSelect(seg.id)}
                        className="mt-0.5 shrink-0 text-dim transition-colors hover:text-white"
                        title="Select segment to join & download"
                      >
                        {isSelected ? (
                          <CheckSquare className="h-4 w-4 text-tally" />
                        ) : (
                          <Square className="h-4 w-4" />
                        )}
                      </button>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-display text-sm font-bold text-white">
                            {seg.streamer_name}
                          </span>
                          <Badge tone="neutral">Seg #{seg.sequence_num}</Badge>
                          <span className="inline-flex items-center gap-1 text-xs text-dim">
                            <Clock className="h-3.5 w-3.5" />
                            {formatTime(seg.start_time)} · {Math.round(seg.duration_seconds)}s
                          </span>
                          <span className="text-xs text-faint">
                            {formatBytes(seg.disk_bytes)}
                          </span>
                        </div>
                        {seg.snippet ? (
                          <p className="mt-2 text-xs leading-relaxed text-dim">
                            {seg.snippet}
                          </p>
                        ) : (
                          <p className="mt-2 text-xs italic text-faint">
                            No transcript text saved for this segment yet.
                          </p>
                        )}
                        {seg.match_offset_sec !== null && seg.match_offset_sec !== undefined && (
                          <div className="mt-2">
                            <Badge tone="info">Match around {formatOffset(seg.match_offset_sec)}</Badge>
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="flex w-full flex-wrap items-center gap-1.5 sm:w-auto sm:shrink-0">
                      <button
                        type="button"
                        onClick={() => setClippingSegment(seg)}
                        className={`${btnPrimary} flex-1 !px-3 !py-1.5 !text-xs sm:flex-none`}
                        title="Trim and cut a clip from this segment"
                      >
                        <Scissors className="h-3.5 w-3.5" />
                        Clip
                      </button>
                      <button
                        type="button"
                        onClick={() => handleWatch(seg)}
                        className={`${btnGhost} flex-1 !px-3 !py-1.5 !text-xs sm:flex-none`}
                      >
                        <Play className="h-3.5 w-3.5" />
                        Watch
                      </button>
                      <a
                        href={api.segmentDownloadUrl(seg.id)}
                        className={`${btnGhost} !px-2.5 !py-1.5 !text-xs`}
                        title="Download MP4"
                      >
                        <Download className="h-3.5 w-3.5" />
                      </a>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="lg:col-span-5">
          <div className={`${cardCls} sticky top-4 p-4`}>
            {activeSegment ? (
              <div className="space-y-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate font-display text-sm font-bold text-white">
                      {activeSegment.streamer_name} · Seg #{activeSegment.sequence_num}
                    </div>
                    <div className="text-xs text-dim">
                      {formatTime(activeSegment.start_time)} ·{' '}
                      {Math.round(activeSegment.duration_seconds)}s
                    </div>
                  </div>
                  <a
                    href={api.segmentDownloadUrl(activeSegment.id)}
                    className={`${btnGhost} !px-3 !py-1.5 !text-xs`}
                  >
                    <Download className="h-3.5 w-3.5" />
                    MP4
                  </a>
                  <button
                    type="button"
                    onClick={() => setClippingSegment(activeSegment)}
                    className={`${btnPrimary} !px-3 !py-1.5 !text-xs`}
                  >
                    <Scissors className="h-3.5 w-3.5" />
                    Clip this
                  </button>
                </div>

                <video
                  ref={videoRef}
                  key={activeSegment.id}
                  src={api.segmentStreamUrl(activeSegment.id)}
                  controls
                  autoPlay
                  playsInline
                  onLoadedMetadata={handleVideoLoadedMetadata}
                  className="aspect-video w-full rounded-xl border border-line bg-black"
                />

                {activeSegment.transcript_text && (
                  <div className={`${insetCls} max-h-60 overflow-y-auto p-3`}>
                    <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-faint">
                      Full Segment Transcript
                    </div>
                    <p className="whitespace-pre-wrap text-xs leading-relaxed text-dim">
                      {activeSegment.transcript_text}
                    </p>
                  </div>
                )}
              </div>
            ) : (
              <div className="py-16 text-center text-sm text-dim">
                Pick a segment on the left to watch it here.
              </div>
            )}
          </div>
        </div>
      </div>

      {clippingSegment && (
        <ClipEditorOverlay
          segment={clippingSegment}
          defaultLayout={streamers.find((s) => s.id === clippingSegment.streamer_id)?.clip_layout}
          onClose={() => setClippingSegment(null)}
          onCreated={() => onClipCreated?.()}
        />
      )}
    </div>
  );
};
