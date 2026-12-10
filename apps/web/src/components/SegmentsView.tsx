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
} from 'lucide-react';
import { api } from '../api';
import { SegmentSearchItem, Streamer } from '../types';

interface SegmentsViewProps {
  streamers: Streamer[];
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

export const SegmentsView: React.FC<SegmentsViewProps> = ({ streamers }) => {
  const [query, setQuery] = useState('');
  const [streamerId, setStreamerId] = useState<number | undefined>(undefined);
  const [segments, setSegments] = useState<SegmentSearchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSegment, setActiveSegment] = useState<SegmentSearchItem | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [merging, setMerging] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const runSearch = async (qVal = query, sVal = streamerId) => {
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
    runSearch('', undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(query, streamerId);
  };

  const handleWatch = (seg: SegmentSearchItem) => {
    setActiveSegment(seg);
    // Scroll video into view on mobile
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
    } catch (err: any) {
      setError(err?.message || 'Failed to join and download segments');
    } finally {
      setMerging(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 rounded-xl border border-hairline bg-surface p-4">
        <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-semibold text-ink">Live Scratch Segments</h2>
            <p className="text-xs text-dim">
              Search what was said in the last 4 hours, watch segments, or join up to 6 segments into one MP4.
            </p>
          </div>
          {selectedIds.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-dim">{selectedIds.length} selected (max 6)</span>
              <button
                type="button"
                onClick={handleDownloadMerged}
                disabled={merging}
                className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-50"
              >
                <Layers className="h-3.5 w-3.5" />
                {merging ? 'Joining MP4...' : 'Join & Download MP4'}
              </button>
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="rounded-lg border border-hairline px-2.5 py-1.5 text-xs text-dim hover:text-ink"
              >
                Clear
              </button>
            </div>
          )}
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search words said on stream (e.g. story time, train, name)..."
              className="w-full rounded-lg border border-hairline bg-canvas py-2 pl-9 pr-3 text-sm text-ink placeholder:text-faint focus:outline-none focus:ring-1 focus:ring-ink/30"
            />
          </div>
          <select
            value={streamerId ?? ''}
            onChange={(e) => {
              const val = e.target.value ? Number(e.target.value) : undefined;
              setStreamerId(val);
              runSearch(query, val);
            }}
            className="rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink focus:outline-none"
          >
            <option value="">All streamers</option>
            {streamers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.display_name || s.channel_id}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Search
          </button>
        </form>

        {error && (
          <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-400">
            {error}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="space-y-2.5 lg:col-span-7">
          {segments.length === 0 && !loading ? (
            <div className="rounded-xl border border-hairline bg-surface p-8 text-center text-sm text-dim">
              No matching segments found on scratch disk right now.
            </div>
          ) : (
            segments.map((seg) => {
              const isSelected = selectedIds.includes(seg.id);
              const isActive = activeSegment?.id === seg.id;
              return (
                <div
                  key={seg.id}
                  className={`rounded-xl border p-3.5 transition-colors ${
                    isActive
                      ? 'border-ink/40 bg-surface'
                      : 'border-hairline bg-surface/70 hover:border-ink/20'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2.5">
                      <button
                        type="button"
                        onClick={() => toggleSelect(seg.id)}
                        className="mt-0.5 text-dim hover:text-ink"
                        title="Select segment to join & download"
                      >
                        {isSelected ? (
                          <CheckSquare className="h-4 w-4 text-ink" />
                        ) : (
                          <Square className="h-4 w-4" />
                        )}
                      </button>
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-ink">
                            {seg.streamer_name}
                          </span>
                          <span className="rounded bg-canvas px-1.5 py-0.5 text-[11px] font-mono text-dim">
                            Seg #{seg.sequence_num}
                          </span>
                          <span className="inline-flex items-center gap-1 text-xs text-dim">
                            <Clock className="h-3 w-3" />
                            {formatTime(seg.start_time)} · {Math.round(seg.duration_seconds)}s
                          </span>
                          <span className="text-xs text-faint">
                            {formatBytes(seg.disk_bytes)}
                          </span>
                        </div>
                        {seg.snippet ? (
                          <p className="mt-1.5 text-xs leading-relaxed text-dim">
                            {seg.snippet}
                          </p>
                        ) : (
                          <p className="mt-1.5 text-xs italic text-faint">
                            No transcript text saved for this segment yet.
                          </p>
                        )}
                        {seg.match_offset_sec !== null && seg.match_offset_sec !== undefined && (
                          <span className="mt-1.5 inline-block rounded bg-canvas px-2 py-0.5 text-[11px] text-ink">
                            Match around {formatOffset(seg.match_offset_sec)}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleWatch(seg)}
                        className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:border-ink/40"
                      >
                        <Play className="h-3 w-3" />
                        Watch
                      </button>
                      <a
                        href={api.segmentDownloadUrl(seg.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-dim hover:text-ink"
                        title="Download MP4"
                      >
                        <Download className="h-3 w-3" />
                      </a>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="lg:col-span-5">
          <div className="sticky top-4 rounded-xl border border-hairline bg-surface p-4">
            {activeSegment ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-ink">
                      {activeSegment.streamer_name} · Seg #{activeSegment.sequence_num}
                    </div>
                    <div className="text-xs text-dim">
                      {formatTime(activeSegment.start_time)} ·{' '}
                      {Math.round(activeSegment.duration_seconds)}s
                    </div>
                  </div>
                  <a
                    href={api.segmentDownloadUrl(activeSegment.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download MP4
                  </a>
                </div>

                <video
                  ref={videoRef}
                  key={activeSegment.id}
                  src={api.segmentStreamUrl(activeSegment.id)}
                  controls
                  autoPlay
                  playsInline
                  onLoadedMetadata={handleVideoLoadedMetadata}
                  className="aspect-video w-full rounded-lg bg-black"
                />

                {activeSegment.transcript_text && (
                  <div className="max-h-60 overflow-y-auto rounded-lg border border-hairline bg-canvas p-3">
                    <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-faint">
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
    </div>
  );
};
