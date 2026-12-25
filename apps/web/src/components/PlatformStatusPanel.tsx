import React from 'react';
import {
  Activity,
  AlertTriangle,
  Clock,
  Film,
  Loader2,
  Radio,
  Video,
} from 'lucide-react';
import type { PlatformStatus } from '../types';
import { Badge, SectionTitle, cardCls, platformTone } from '../ui';
import { relativeTime } from '../format';

interface PlatformStatusPanelProps {
  status: PlatformStatus;
  title?: string;
  showStreamerList?: boolean;
  showNotice?: boolean;
  isAdmin?: boolean;
  onOpenOperations?: () => void;
}

const issueLabel = (count: number) => (count === 1 ? '1 issue' : `${count} issues`);

export const PlatformStatusPanel: React.FC<PlatformStatusPanelProps> = ({
  status,
  title = 'Platform status',
  showStreamerList = true,
  showNotice = true,
  isAdmin = false,
  onOpenOperations,
}) => {
  const attention = status.status === 'attention' || status.failed_or_stalled > 0;
  const tiles = [
    {
      label: 'Streamers live / offline',
      value: `${status.live_streamers} live`,
      hint: `${status.offline_streamers} offline of ${status.streamers_total} monitored`,
      icon: Radio,
      tone: status.live_streamers > 0 ? 'text-tally' : 'text-faint',
    },
    {
      label: 'Recording in progress',
      value: String(status.recording_streamers),
      hint:
        status.recording_streamers > 0
          ? `${status.recording_streamers === 1 ? 'Stream' : 'Streams'} being captured`
          : 'Nothing recording right now',
      icon: Video,
      tone: status.recording_streamers > 0 ? 'text-ok' : 'text-faint',
    },
    {
      label: 'Segment processing',
      value: String(status.processing_segments),
      hint:
        status.processing_segments > 0
          ? 'Segments waiting on transcript or scoring'
          : 'No segments waiting',
      icon: Loader2,
      tone: status.processing_segments > 0 ? 'text-info' : 'text-faint',
    },
    {
      label: 'Clip ready',
      value: String(status.clips_ready),
      hint:
        status.clips_ready > 0
          ? 'Unexpired clips ready to review'
          : 'No clips waiting right now',
      icon: Film,
      tone: status.clips_ready > 0 ? 'text-tally' : 'text-faint',
    },
    {
      label: 'Failed or stalled',
      value: String(status.failed_or_stalled),
      hint:
        status.failed_or_stalled === 0
          ? 'No failures or stalled captures right now'
          : [
              status.stalled_captures ? `${status.stalled_captures} stalled` : null,
              status.failed_captures ? `${status.failed_captures} failed capture` : null,
              status.failed_transcriptions
                ? `${status.failed_transcriptions} failed transcript`
                : null,
              status.failed_renders ? `${status.failed_renders} failed render` : null,
            ]
              .filter(Boolean)
              .join(' · '),
      icon: AlertTriangle,
      tone: status.failed_or_stalled > 0 ? 'text-warn' : 'text-ok',
    },
  ];

  return (
    <section className="space-y-3">
      <SectionTitle
        right={
          <div className="flex flex-wrap items-center gap-2">
            <Badge
              tone={attention ? 'warn' : 'ok'}
              dot={attention ? 'bg-warn' : 'bg-ok'}
            >
              {attention ? 'Needs attention' : 'Operational'}
            </Badge>
            {isAdmin && onOpenOperations && (
              <button
                type="button"
                onClick={onOpenOperations}
                className="text-xs font-semibold text-dim transition-colors hover:text-white"
              >
                Open operations
              </button>
            )}
          </div>
        }
      >
        <span className="inline-flex items-center gap-2">
          <Activity className="h-3.5 w-3.5 text-tally" />
          {title}
        </span>
      </SectionTitle>

      {showNotice && status.notice?.note && (
        <div className="rounded-2xl border border-amber-500/30 bg-amber-500/[0.07] p-4">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <div className="min-w-0">
              <p className="text-xs font-bold text-amber-300">Status note</p>
              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-dim">
                {status.notice.note}
              </p>
              {status.notice.updated_at && (
                <p className="mt-1.5 text-[10px] text-faint">
                  Updated {relativeTime(status.notice.updated_at)}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {tiles.map((tile) => {
          const Icon = tile.icon;
          return (
            <div key={tile.label} className={`${cardCls} p-4`}>
              <div className="flex items-start justify-between gap-2">
                <span className="text-[11px] font-medium leading-snug text-dim">{tile.label}</span>
                <Icon className={`h-4 w-4 shrink-0 ${tile.tone}`} />
              </div>
              <div className="mt-2 font-display text-xl font-bold leading-none tracking-tight text-white">
                {tile.value}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">{tile.hint}</p>
            </div>
          );
        })}
      </div>

      <div className={`${cardCls} flex flex-wrap items-center justify-between gap-2 px-4 py-3`}>
        <span className="inline-flex items-center gap-2 text-xs text-dim">
          <Clock className="h-3.5 w-3.5 text-tally" />
          Last successful capture:
          <span className="font-semibold text-white">
            {status.last_successful_capture_at
              ? relativeTime(status.last_successful_capture_at)
              : 'None recorded yet'}
          </span>
        </span>
        <span className="text-[10px] text-faint">
          Checked {relativeTime(status.generated_at)}
        </span>
      </div>

      {showStreamerList && status.streamers.length > 0 && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {[...status.streamers]
              .sort((a, b) => {
                const rank = (r: typeof a) =>
                  r.recording ? 0 : r.live_status === 'live' ? 1 : r.stalled ? 2 : 3;
                return rank(a) - rank(b) || b.clips_ready - a.clips_ready;
              })
              .slice(0, 12)
              .map((row) => {
                const issues =
                  row.failed_captures + row.failed_transcriptions + row.failed_renders;
                const pt = platformTone(row.platform);
                const isLive = row.live_status === 'live';
                const cardHighlight = row.recording
                  ? 'border-emerald-500/35 bg-emerald-500/[0.04]'
                  : isLive
                    ? 'border-tally/35 bg-tally/[0.04]'
                    : row.stalled
                      ? 'border-amber-500/35 bg-amber-500/[0.04]'
                      : '';
                return (
                  <div
                    key={row.streamer_id}
                    className={`${cardCls} ${cardHighlight} flex flex-col justify-between gap-3 p-4 transition-colors hover:border-lineS`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-bold text-white leading-tight">
                          {row.display_name}
                        </p>
                        <p className="mt-0.5 text-[11px] font-medium text-faint">{pt.label}</p>
                      </div>
                      <Badge
                        tone={isLive ? 'tally' : 'neutral'}
                        dot={isLive ? 'bg-tally animate-pulse-soft' : 'bg-faint'}
                      >
                        {isLive ? 'Live' : 'Offline'}
                      </Badge>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      {row.recording && <Badge tone="ok">Recording</Badge>}
                      {row.clips_ready > 0 && (
                        <Badge tone="violet">{row.clips_ready} ready</Badge>
                      )}
                      {row.processing_segments > 0 && (
                        <Badge tone="info">{row.processing_segments} processing</Badge>
                      )}
                      {row.stalled ? (
                        <Badge tone="warn">Stalled</Badge>
                      ) : issues > 0 ? (
                        <Badge tone="warn">{issueLabel(issues)}</Badge>
                      ) : null}
                      {!row.recording &&
                        row.clips_ready === 0 &&
                        row.processing_segments === 0 &&
                        !row.stalled &&
                        issues === 0 && (
                          <span className="text-[11px] text-faint">Idle</span>
                        )}
                    </div>

                    <div className="flex items-center justify-between border-t border-line/70 pt-2.5 text-[10px] text-faint">
                      <span className="inline-flex items-center gap-1.5">
                        <Clock className="h-3 w-3" />
                        Last capture
                      </span>
                      <span className="font-semibold text-dim">
                        {row.last_capture_at ? relativeTime(row.last_capture_at) : 'Never'}
                      </span>
                    </div>
                  </div>
                );
              })}
          </div>
          {status.streamers.length > 12 && (
            <p className="text-[11px] text-faint">
              Showing 12 of {status.streamers.length} streamers. Open operations for the full list.
            </p>
          )}
        </div>
      )}
    </section>
  );
};
