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
  Download,
  LogIn,
  Users,
} from 'lucide-react';
import { Streamer, Clip, Candidate, SystemMetrics, CostReport, StorageUsage, UserProfile, PlatformStatus } from '../types';
import { PageHeader, StatCard, Badge, SectionTitle, cardCls, btnPrimary, btnGhost, platformTone } from '../ui';
import { scoreTone } from '../score';
import { relativeTime, timeLeft } from '../format';
import { PlatformStatusPanel } from './PlatformStatusPanel';

interface OverviewViewProps {
  metrics: SystemMetrics | null;
  costReport: CostReport | null;
  storage: StorageUsage | null;
  streamers: Streamer[];
  clips: Clip[];
  candidates: Candidate[];
  platformStatus?: PlatformStatus | null;
  onSelectTab: (tab: string) => void;
  isAdmin?: boolean;
  currentUser?: UserProfile | null;
  trialHiddenClips?: number;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  metrics,
  costReport,
  storage,
  streamers,
  clips,
  candidates,
  platformStatus = null,
  onSelectTab,
  isAdmin = true,
  currentUser = null,
  trialHiddenClips = 0,
}) => {
  const isTrial = Boolean(!isAdmin && currentUser?.access_type === 'trial');
  const liveStreamers = streamers.filter((s) => s.live_status === 'live');
  const pendingClips = clips.filter((c) => c.approval_status === 'pending_review');
  const publishedClips = clips.filter((c) => c.approval_status === 'approved' || c.approval_status === 'published');

  const scratchUsedGb = storage ? (storage.scratch_used_bytes / 1024 ** 3).toFixed(1) : '0.0';
  const scratchLimitGb = storage ? (storage.scratch_limit_bytes / 1024 ** 3).toFixed(0) : '—';
  const scratchPct = storage && storage.scratch_limit_bytes
    ? Math.min(100, Math.round((storage.scratch_used_bytes / storage.scratch_limit_bytes) * 100))
    : 0;
  const rawTtlHours = storage?.raw_ttl_hours ?? 24;

  return (
    <div className="space-y-7">
      <PageHeader
        icon={LayoutDashboard}
        eyebrow={isAdmin ? 'Command Center' : 'Your Workspace'}
        accent="violet"
        title="Overview"
        subtitle={
          isAdmin
            ? 'Live capture health, the review queue, and pipeline spend — all in one place.'
            : 'The streamers you have access to, fresh clips, and what you have taken so far.'
        }
        actions={
          isAdmin ? (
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
          ) : (
            <button onClick={() => onSelectTab('review')} className={btnPrimary}>
              <Film className="h-3.5 w-3.5" />
              Browse clips
            </button>
          )
        }
      />

      {isTrial && (
        <div className={`${cardCls} flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between`}>
          <p className="text-xs leading-relaxed text-dim">
            <span className="font-semibold text-white">Free trial:</span> clips scored 75 to 87.9
            from your streamer are available. Clips scored 88 and above, raw Segments and streamer
            changes are on paid plans.
            {trialHiddenClips > 0 && (
              <>
                {' '}
                <span className="font-semibold text-white">
                  {trialHiddenClips} more clip{trialHiddenClips === 1 ? '' : 's'} unlock on a paid plan.
                </span>
              </>
            )}
          </p>
          <button
            type="button"
            onClick={() => onSelectTab('billing')}
            className="shrink-0 self-start rounded-xl border border-line bg-panel2 px-3 py-2 text-[11px] font-bold text-white transition-colors hover:border-lineS sm:self-auto"
          >
            See paid plans
          </button>
        </div>
      )}

      {/* ── Stat row ─────────────────────────────────────────── */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {isAdmin ? (
          <>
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
              hint={`${scratchPct}% of ${scratchLimitGb} GB · ${rawTtlHours}h auto-clean`}
              icon={HardDrive}
              tone={scratchPct >= 85 ? 'danger' : scratchPct >= 65 ? 'warn' : 'ok'}
              onClick={() => onSelectTab('storage')}
            />
          </>
        ) : (
          <>
            <StatCard
              label="Your streamers"
              value={streamers.length}
              hint={liveStreamers.length > 0 ? `${liveStreamers.length} live right now` : 'None live right now'}
              icon={Users}
              tone="violet"
              onClick={() => onSelectTab('streamers')}
            />
            <StatCard
              label="Clips available"
              value={clips.length}
              hint={isTrial ? 'Trial clips scored 75–87.9' : 'From the streamers you can access'}
              icon={Film}
              tone="info"
              onClick={() => onSelectTab('review')}
            />
            <StatCard
              label="Clips downloaded"
              value={currentUser?.clips_downloaded ?? 0}
              hint={currentUser?.clips_viewed ? `${currentUser.clips_viewed} opened` : 'Your total so far'}
              icon={Download}
              tone="ok"
            />
            <StatCard
              label="Last visit"
              value={relativeTime(currentUser?.last_seen_at ?? currentUser?.last_login_at)}
              hint={
                currentUser?.access_type === 'trial'
                  ? `Trial · ${timeLeft(currentUser.access_seconds_remaining)}`
                  : 'Full access'
              }
              icon={LogIn}
              tone={currentUser?.access_type === 'trial' ? 'gold' : 'neutral'}
            />
          </>
        )}
      </div>

      {platformStatus && (
        <PlatformStatusPanel
          status={platformStatus}
          isAdmin={isAdmin}
          onOpenOperations={isAdmin ? () => onSelectTab('operations') : undefined}
        />
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        {/* ── Left: live + review ─────────────────────────────── */}
        <div className="space-y-6 xl:col-span-2">
          {/* Live monitoring */}
          <section className="space-y-3">
            <SectionTitle
              right={
                isAdmin ? (
                  <button
                    onClick={() => onSelectTab('streamers')}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-dim transition-colors hover:text-white"
                  >
                    Manage <ArrowUpRight className="h-3.5 w-3.5" />
                  </button>
                ) : undefined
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
                    <div className="relative flex items-center justify-between">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-tally/15 text-[11px] font-bold uppercase text-tally">
                          {s.display_name.slice(0, 2)}
                        </span>
                        <span className="truncate font-semibold text-white">{s.display_name}</span>
                      </div>
                      <Badge tone="tally" dot="bg-tally animate-pulse-soft">Live</Badge>
                    </div>
                    <p className="relative mt-3 line-clamp-1 text-xs font-medium text-slate-300">
                      {s.stream_title || 'Untitled stream'}
                    </p>
                    <p className="relative mt-1.5 text-[11px] text-dim">
                      {(() => {
                        const liveMs = s.active_session_started_at
                          ? Date.now() - new Date(s.active_session_started_at).getTime()
                          : null;
                        const liveMin = liveMs !== null && liveMs >= 0 ? Math.floor(liveMs / 60000) : null;
                        const liveLabel =
                          liveMin === null
                            ? null
                            : liveMin < 60
                              ? `Live for ${liveMin}m`
                              : `Live for ${Math.floor(liveMin / 60)}h ${liveMin % 60}m`;
                        const count = s.session_clips_count ?? 0;
                        const clipLabel = `${count} ${count === 1 ? 'clip' : 'clips'} made`;
                        const lastMs = s.last_clip_at
                          ? Date.now() - new Date(s.last_clip_at).getTime()
                          : null;
                        const lastMin = lastMs !== null && lastMs >= 0 ? Math.floor(lastMs / 60000) : null;
                        const lastLabel =
                          lastMin === null
                            ? 'Waiting for first clip'
                            : lastMin < 60
                              ? `Last clip ${lastMin}m ago`
                              : `Last clip ${Math.floor(lastMin / 60)}h ${lastMin % 60}m ago`;
                        return [liveLabel, clipLabel, lastLabel].filter(Boolean).join(' · ');
                      })()}
                    </p>
                    <div className="relative mt-4 flex items-center justify-between border-t border-line pt-3 text-xs">
                      <span className="text-faint">{platformTone(s.platform).label}</span>
                      <span className="inline-flex items-center gap-1.5 font-medium text-slate-200">
                        <Eye className="h-3.5 w-3.5 text-tally" />
                        {s.viewer_count === 0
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
              {isAdmin ? 'Latest clips for review' : 'Latest clips'}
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
                        {Math.round(clip.duration_seconds)}s · {clip.aspect_ratio || '9:16'} · ready to publish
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

          {/* Cost (admin) or own-usage summary (clipper) */}
          {isAdmin ? (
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
          ) : (
            <section className={`${cardCls} p-5 text-xs`}>
              <div className="flex items-center justify-between">
                <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                  <Activity className="h-4 w-4 text-tally" />
                  Your access
                </h4>
                {currentUser?.access_type === 'trial' ? (
                  <Badge tone={currentUser.access_expired ? 'danger' : 'gold'}>
                    {currentUser.access_expired ? 'Trial ended' : `Trial · ${timeLeft(currentUser.access_seconds_remaining)}`}
                  </Badge>
                ) : (
                  <Badge tone="ok">Full access</Badge>
                )}
              </div>

              <div className="mt-4 space-y-2.5 border-t border-line pt-3">
                <div className="flex items-center justify-between">
                  <span className="text-dim">Streamers</span>
                  <span className="font-display text-lg font-bold tabular-nums text-white">{streamers.length}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-dim">Clips available</span>
                  <span className="font-display text-lg font-bold tabular-nums text-white">{clips.length}</span>
                </div>
                {isTrial && trialHiddenClips > 0 && (
                  <div className="flex items-center justify-between">
                    <span className="text-dim">Locked trial clips</span>
                    <span className="font-display text-lg font-bold tabular-nums text-white">
                      {trialHiddenClips}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between">
                  <span className="text-dim">Clips downloaded</span>
                  <span className="font-display text-lg font-bold tabular-nums text-white">
                    {currentUser?.clips_downloaded ?? 0}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-dim">Last visit</span>
                  <span className="font-medium text-slate-200">{relativeTime(currentUser?.last_seen_at ?? currentUser?.last_login_at)}</span>
                </div>
              </div>

              <button
                onClick={() => onSelectTab('review')}
                className="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-line bg-panel2 px-3 py-2 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
              >
                Go to clips <ArrowUpRight className="h-3 w-3" />
              </button>
            </section>
          )}
        </div>
      </div>
    </div>
  );
};
