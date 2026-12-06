import React from 'react';
import {
  Radio,
  Film,
  CheckCircle,
  HardDrive,
  Zap,
  Play,
  Eye,
  ArrowUpRight,
  LayoutDashboard,
  Activity,
  Gauge,
  Sparkles,
} from 'lucide-react';
import { Streamer, Clip, Candidate, SystemMetrics, CostReport, StorageUsage } from '../types';
import { PageHeader, StatCard, Badge, SectionTitle, cardCls, btnPrimary, btnGhost } from '../ui';
import { scoreTone } from '../score';

interface OverviewViewProps {
  metrics: SystemMetrics | null;
  costReport: CostReport | null;
  storage: StorageUsage | null;
  streamers: Streamer[];
  clips: Clip[];
  candidates: Candidate[];
  onSelectTab: (tab: string) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  metrics,
  costReport,
  storage,
  streamers,
  clips,
  candidates,
  onSelectTab,
}) => {
  const liveStreamers = streamers.filter((s) => s.live_status === 'live');
  const pendingClips = clips.filter((c) => c.approval_status === 'pending_review');
  const publishedClips = clips.filter((c) => c.approval_status === 'approved' || c.approval_status === 'published');

  const scratchUsedGb = storage ? (storage.scratch_used_bytes / 1024 ** 3).toFixed(1) : '0.0';
  const scratchLimitGb = storage ? (storage.scratch_limit_bytes / 1024 ** 3).toFixed(0) : '60';
  const scratchPct = storage && storage.scratch_limit_bytes
    ? Math.min(100, Math.round((storage.scratch_used_bytes / storage.scratch_limit_bytes) * 100))
    : 0;

  return (
    <div className="space-y-7">
      <PageHeader
        icon={LayoutDashboard}
        eyebrow="Command Center"
        title="Overview"
        subtitle="Live capture health, the review queue, and pipeline spend — all in one place."
        actions={
          <>
            <button onClick={() => onSelectTab('streamers')} className={btnGhost}>
              <Radio className="h-3.5 w-3.5" />
              Manage Streamers
            </button>
            <button onClick={() => onSelectTab('review')} className={btnPrimary}>
              <Film className="h-3.5 w-3.5" />
              Open Review Station
            </button>
          </>
        }
      />

      {/* ── Stat row ─────────────────────────────────────────── */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Monitored channels"
          value={streamers.length}
          hint={`${liveStreamers.length} live right now`}
          icon={Radio}
          tone={liveStreamers.length > 0 ? 'tally' : 'neutral'}
          onClick={() => onSelectTab('streamers')}
        />
        <StatCard
          label="Clips in review"
          value={pendingClips.length}
          hint={pendingClips.length > 0 ? 'Waiting on your call' : 'Queue is clear'}
          icon={Film}
          tone={pendingClips.length > 0 ? 'warn' : 'ok'}
          onClick={() => onSelectTab('review')}
        />
        <StatCard
          label="Published clips"
          value={metrics?.total_clips_published ?? publishedClips.length}
          hint="Delivered to social channels"
          icon={CheckCircle}
          tone="info"
          onClick={() => onSelectTab('publishing')}
        />
        <StatCard
          label="Scratch storage"
          value={`${scratchUsedGb} GB`}
          hint={`${scratchPct}% of ${scratchLimitGb} GB · 24h auto-clean`}
          icon={HardDrive}
          tone={scratchPct >= 85 ? 'danger' : scratchPct >= 65 ? 'warn' : 'ok'}
          onClick={() => onSelectTab('storage')}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        {/* ── Left: live + review ─────────────────────────────── */}
        <div className="space-y-6 xl:col-span-2">
          {/* Live monitoring */}
          <section className="space-y-3">
            <SectionTitle
              right={
                <button
                  onClick={() => onSelectTab('streamers')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-dim transition-colors hover:text-white"
                >
                  Manage <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              }
            >
              <span className="inline-flex items-center gap-2">
                {liveStreamers.length > 0 && (
                  <span className="h-1.5 w-1.5 rounded-full bg-tally animate-pulse-soft" />
                )}
                Live monitoring
              </span>
            </SectionTitle>

            {liveStreamers.length === 0 ? (
              <div className={`${cardCls} flex items-center gap-4 p-6`}>
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-ink text-faint">
                  <Radio className="h-5 w-5" />
                </span>
                <div>
                  <h3 className="text-sm font-semibold text-white">No channels live right now</h3>
                  <p className="mt-0.5 text-xs text-dim">
                    Channels are checked automatically. Ingest begins the moment a stream goes live.
                  </p>
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {liveStreamers.map((s) => (
                  <div key={s.id} className={`${cardCls} relative overflow-hidden p-5`}>
                    <span className="absolute right-0 top-0 h-24 w-24 -translate-y-8 translate-x-8 rounded-full bg-tally/15 blur-2xl" />
                    <div className="relative flex items-center justify-between">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-tally/15 text-[11px] font-bold uppercase text-[#FF8A73]">
                          {s.display_name.slice(0, 2)}
                        </span>
                        <span className="truncate font-semibold text-white">{s.display_name}</span>
                      </div>
                      <Badge tone="tally" dot="bg-tally animate-pulse-soft">Live</Badge>
                    </div>
                    <p className="relative mt-3 line-clamp-1 text-xs font-medium text-slate-300">
                      {s.stream_title || 'Untitled stream'}
                    </p>
                    <div className="relative mt-4 flex items-center justify-between border-t border-line pt-3 text-xs">
                      <span className="capitalize text-faint">{s.platform}</span>
                      <span className="inline-flex items-center gap-1.5 font-medium text-slate-200">
                        <Eye className="h-3.5 w-3.5 text-tally" />
                        {s.platform === 'tiktok' && s.viewer_count === 0
                          ? 'Viewers n/a'
                          : `${s.viewer_count.toLocaleString()} watching`}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Review queue */}
          <section className="space-y-3">
            <SectionTitle
              right={
                <button
                  onClick={() => onSelectTab('review')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-dim transition-colors hover:text-white"
                >
                  Open station <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              }
            >
              Latest clips for review
            </SectionTitle>

            {pendingClips.length === 0 ? (
              <div className={`${cardCls} px-6 py-8 text-center text-xs text-dim`}>
                Nothing waiting for review — you are all caught up.
              </div>
            ) : (
              <div className={`${cardCls} divide-y divide-line overflow-hidden`}>
                {pendingClips.slice(0, 4).map((clip) => (
                  <button
                    key={clip.id}
                    onClick={() => onSelectTab('review')}
                    className="flex w-full items-center gap-4 px-4 py-3.5 text-left transition-colors hover:bg-panel2"
                  >
                    <span className="flex h-11 w-8 shrink-0 items-center justify-center rounded-lg bg-ink text-tally">
                      <Play className="h-3.5 w-3.5 fill-current" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-white">{clip.title}</p>
                      <p className="mt-0.5 text-[11px] text-faint">
                        {Math.round(clip.duration_seconds)}s · 9:16 · ready to publish
                      </p>
                    </div>
                    {typeof clip.score === 'number' && (
                      <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-bold tabular-nums ${scoreTone(clip.score)}`}>
                        <Sparkles className="h-3 w-3" />
                        {Math.round(clip.score)}
                      </span>
                    )}
                    <span className="text-xs font-semibold text-dim">Review</span>
                  </button>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* ── Right: radar + cost ─────────────────────────────── */}
        <div className="space-y-6">
          <section className="space-y-3">
            <SectionTitle>
              <span className="inline-flex items-center gap-2">
                <Zap className="h-3.5 w-3.5 text-tally" />
                AI highlight radar
              </span>
            </SectionTitle>

            <div className={`${cardCls} p-4`}>
              {candidates.length === 0 ? (
                <p className="px-2 py-8 text-center text-xs leading-relaxed text-faint">
                  Scored moments appear here in real time as streams are transcribed and evaluated.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {candidates.slice(0, 4).map((cand) => (
                    <div key={cand.id} className="rounded-xl border border-line bg-ink p-3.5">
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-1 text-xs font-semibold text-white">{cand.hook_summary}</span>
                        <span className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${scoreTone(cand.score)}`}>
                          {cand.score.toFixed(0)}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-[11px] italic leading-relaxed text-dim">
                        &ldquo;{cand.evidence_quote}&rdquo;
                      </p>
                      <div className="mt-2 flex items-center gap-3 border-t border-line pt-2 text-[10px] text-faint">
                        <span className="inline-flex items-center gap-1">
                          <Gauge className="h-3 w-3" /> Excite {cand.excitement_score.toFixed(0)}%
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Activity className="h-3 w-3" /> {cand.duration_seconds.toFixed(0)}s
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          {/* Cost */}
          <section className={`${cardCls} p-5 text-xs`}>
            <div className="flex items-center justify-between">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Gauge className="h-4 w-4 text-tally" />
                Cost per clip
              </h4>
              <Badge tone="neutral">Last {costReport?.window_days ?? 30}d</Badge>
            </div>

            <div className="mt-4 flex items-baseline gap-2">
              <span className="font-display text-3xl font-bold tracking-tight text-white">
                {costReport?.cost_per_clip != null ? `$${costReport.cost_per_clip.toFixed(2)}` : '—'}
              </span>
              <span className="text-[11px] text-faint">
                {costReport ? `${costReport.clips_produced} produced` : 'awaiting sample'}
              </span>
            </div>

            <div className="mt-4 space-y-2 border-t border-line pt-3 text-[11px] text-dim">
              {(costReport?.line_items ?? []).map((item) => (
                <div key={item.key} className="flex justify-between gap-3">
                  <span className="truncate" title={item.detail ?? item.label}>{item.label}</span>
                  <span className="shrink-0 font-medium text-slate-200">${item.usd.toFixed(2)}</span>
                </div>
              ))}
              {!costReport && <div className="text-faint">Waiting for the first cost sample…</div>}
            </div>

            {costReport && (
              <div className="mt-3 space-y-2 border-t border-line pt-3 text-[11px]">
                <div className="flex justify-between">
                  <span className="text-dim">Deepgram audio</span>
                  <span className="font-medium text-slate-200">{costReport.usage.deepgram_minutes.toLocaleString()} min</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-dim">Total spend</span>
                  <span className="font-medium text-slate-200">${costReport.total_usd.toFixed(2)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-dim">Projected / month</span>
                  <span className="font-medium text-slate-200">${costReport.projected_monthly_usd.toFixed(2)}</span>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};
