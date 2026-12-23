import React, { useState } from 'react';
import { useFeedback } from '../feedback';
import { HardDrive, Trash2, Clock, AlertTriangle } from 'lucide-react';
import { StorageUsage } from '../types';
import { PageHeader, SectionTitle, StatCard, cardCls, btnGhost } from '../ui';

interface StorageViewProps {
  storage: StorageUsage | null;
  onTriggerCleanup: () => Promise<any>;
}

export const StorageView: React.FC<StorageViewProps> = ({ storage, onTriggerCleanup }) => {
  const feedback = useFeedback();
  const [cleaning, setCleaning] = useState(false);
  const [cleanupResult, setCleanupResult] = useState<string | null>(null);

  const mediaTtlHours = storage?.media_ttl_hours ?? 24;
  const rawTtlHours = storage?.raw_ttl_hours ?? 24;

  const r2UsedGb = storage ? (storage.r2_used_bytes / (1024 ** 3)).toFixed(2) : '0.00';
  const r2SoftGb = storage ? (storage.r2_soft_limit_bytes / (1024 ** 3)).toFixed(1) : '8.0';
  const r2HardGb = storage ? (storage.r2_hard_limit_bytes / (1024 ** 3)).toFixed(1) : '10.0';
  const r2Percent = storage
    ? Math.min(100, Math.round((storage.r2_used_bytes / storage.r2_hard_limit_bytes) * 100))
    : 0;

  const scratchUsedGb = storage ? (storage.scratch_used_bytes / (1024 ** 3)).toFixed(2) : '0.00';
  const scratchLimitGb = storage ? (storage.scratch_limit_bytes / (1024 ** 3)).toFixed(0) : '—';
  const scratchDiskTotalGb = storage ? (storage.scratch_disk_total_bytes / (1024 ** 3)).toFixed(1) : '—';
  const scratchDiskFreeGb = storage ? (storage.scratch_disk_free_bytes / (1024 ** 3)).toFixed(1) : '—';
  const scratchPercent = storage
    ? Math.min(100, Math.round((storage.scratch_used_bytes / storage.scratch_limit_bytes) * 100))
    : 0;

  const handleCleanup = async () => {
    setCleaning(true);
    try {
      const res = await onTriggerCleanup();
      setCleanupResult(res.message || `${mediaTtlHours}h cleanup completed.`);
    } catch (err: any) {
      feedback.error(err.message || 'Cleanup failed');
    } finally {
      setCleaning(false);
    }
  };

  return (
    <div className="space-y-7">
      <PageHeader
        icon={HardDrive}
        eyebrow="Retention"
        title="Storage & Retention Limits"
        subtitle={`Monitors Cloudflare R2, the scratch data disk, and the ${mediaTtlHours}-hour media retention rule.`}
        actions={
          <button onClick={handleCleanup} disabled={cleaning} className={btnGhost}>
            <Trash2 className={`h-4 w-4 text-rose-400 ${cleaning ? 'animate-spin' : ''}`} />
            Run {mediaTtlHours}h Purge Now
          </button>
        }
      />

      {cleanupResult && (
        <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/10 p-3.5 text-xs font-semibold text-emerald-300">
          {cleanupResult}
        </div>
      )}

      {/* ── Top-level metrics ────────────────────────────────── */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <StatCard
          label="Cloudflare R2 archive"
          value={`${r2UsedGb} GiB`}
          hint={`${r2Percent}% of ${r2HardGb} GiB included tier · overage billed by Cloudflare`}
          icon={HardDrive}
          tone={
            storage?.r2_hard_limit_exceeded
              ? 'danger'
              : storage?.r2_soft_limit_exceeded
              ? 'warn'
              : 'ok'
          }
        />
        <StatCard
          label="Scratch data disk"
          value={`${scratchUsedGb} GiB`}
          hint={`${scratchPercent}% of ${scratchLimitGb} GiB workspace · ${scratchDiskFreeGb} GiB free`}
          icon={HardDrive}
          tone={storage?.scratch_limit_exceeded ? 'danger' : 'ok'}
        />
      </div>

      {/* ── R2 cloud budget ──────────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle
          right={
            <span className="font-mono text-sm font-bold text-white">
              {r2UsedGb} / {r2HardGb} GiB included
            </span>
          }
        >
          <span className="inline-flex items-center gap-2">
            <HardDrive className="h-3.5 w-3.5 text-tally" />
            Cloudflare R2 Storage Budget
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-4 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            Cloudflare R2 includes 10 GiB per month. Uploads are never blocked — usage above 10 GiB
            continues and is billed by Cloudflare. 8 GiB is the warning threshold.
          </p>

          {/* Multi-tier progress bar */}
          <div className="space-y-1">
            <div className="relative h-3 w-full overflow-hidden rounded-full border border-line bg-ink p-0.5">
              {/* Soft limit marker line at 80% */}
              <div
                className="absolute bottom-0 top-0 z-10 w-0.5 bg-amber-400/80"
                style={{ left: '80%' }}
                title="8 GiB Soft Limit"
              />
              <div
                className={`h-full rounded-full transition-all ${
                  storage?.r2_hard_limit_exceeded
                    ? 'bg-rose-500'
                    : storage?.r2_soft_limit_exceeded
                    ? 'bg-amber-400'
                    : 'bg-tally'
                }`}
                style={{ width: `${r2Percent}%` }}
              />
            </div>
            <div className="flex justify-between pt-1 text-[11px] text-faint">
              <span>0 GiB</span>
              <span className="font-semibold text-amber-400">8 GiB Warning</span>
              <span className="font-semibold text-rose-400">10 GiB Included Tier</span>
            </div>
          </div>

          {storage?.r2_hard_limit_exceeded ? (
            <div className="flex items-center gap-2 rounded-xl border border-rose-500/25 bg-rose-500/10 p-3 text-xs font-medium text-rose-300">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>
                Above the 10 GiB included tier. Uploads continue normally; Cloudflare bills the extra
                storage. Older clips are still purged after {mediaTtlHours} hours.
              </span>
            </div>
          ) : storage?.r2_soft_limit_exceeded ? (
            <div className="flex items-center gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-xs font-medium text-amber-300">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>Storage is above the 8 GiB warning threshold. Uploads continue normally.</span>
            </div>
          ) : null}
        </div>
      </section>

      {/* ── VPS scratch storage ──────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle
          right={
            <span className="font-mono text-sm font-bold text-white">
              {scratchUsedGb} / {scratchLimitGb} GiB
            </span>
          }
        >
          <span className="inline-flex items-center gap-2">
            <HardDrive className="h-3.5 w-3.5 text-tally" />
            Scratch Data Disk (Captures & Temp Files)
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-4 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            Temporary workspace for stream segments, FFmpeg renders and audio files. The data disk holds{' '}
            {scratchDiskTotalGb} GiB, with {scratchDiskFreeGb} GiB free right now.
          </p>
          <div className="h-3 w-full overflow-hidden rounded-full border border-line bg-ink p-0.5">
            <div
              className="h-full rounded-full bg-tally transition-all"
              style={{ width: `${scratchPercent}%` }}
            />
          </div>
        </div>
      </section>

      {/* ── Retention policy ─────────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Clock className="h-3.5 w-3.5 text-emerald-400" />
            Retention Windows
          </span>
        </SectionTitle>

        <div className={`${cardCls} p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            {rawTtlHours === mediaTtlHours
              ? `Raw capture segments, finished clips, their cloud copies, and temporary audio all follow a ${mediaTtlHours}-hour window.`
              : `Raw capture segments stay on the scratch disk for ${rawTtlHours} hours, which leaves you room to re-render from the source. Finished clips, their cloud copies, and temporary audio follow a ${mediaTtlHours}-hour clock.`}{' '}
            The background cleanup worker runs an hourly sweep and permanently deletes whatever has passed its window.
          </p>
        </div>
      </section>
    </div>
  );
};
