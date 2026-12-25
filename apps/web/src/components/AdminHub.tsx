import React, { useEffect, useState } from 'react';
import { ShieldCheck, Users, Wallet, Sliders, ChevronRight, Activity, ClipboardList, type LucideIcon } from 'lucide-react';
import { PageHeader, cardCls, Badge } from '../ui';
import { api } from '../api';
import type { UserProfile, HealthStatus, OperationsScorecard } from '../types';

/* ─────────────────────────────────────────────────────────────
   Admin home.

   The admin side was one long Settings scroll. This is the landing page for a
   proper admin area: each section is its own page, and this page summarises the
   state of each one so you know where to look without opening all of them.
   ───────────────────────────────────────────────────────────── */

interface AdminHubProps {
  user?: UserProfile | null;
  health: HealthStatus | null;
  streamerCount: number;
  onOpen: (tab: string) => void;
}

interface SectionCard {
  tab: string;
  title: string;
  icon: LucideIcon;
  description: string;
  stats: { label: string; value: string }[];
  tone: 'tally' | 'violet' | 'cyan' | 'gold';
}

export const AdminHub: React.FC<AdminHubProps> = ({ user, health, streamerCount, onOpen }) => {
  const [clipperCount, setClipperCount] = useState(0);
  const [trialCount, setTrialCount] = useState(0);
  const [scorecard, setScorecard] = useState<OperationsScorecard | null>(null);

  useEffect(() => {
    api
      .getUsers()
      .then((rows) => {
        const clippers = rows.filter((u) => !u.is_admin);
        setClipperCount(clippers.length);
        setTrialCount(clippers.filter((u) => u.access_type === 'trial' && !u.access_expired).length);
      })
      .catch(() => {
        /* non-admin or transient */
      });
    api
      .adminScorecard()
      .then(setScorecard)
      .catch(() => {
        /* transient */
      });
  }, []);

  const failures7d = scorecard
    ? scorecard.failures.failed_captures_7d +
      scorecard.failures.failed_transcriptions_7d +
      scorecard.failures.failed_renders_7d
    : null;

  const sections: SectionCard[] = [
    {
      tab: 'operations',
      title: 'Operations',
      icon: ClipboardList,
      description: 'Scorecard, failure queue, support issue log and the public status note.',
      stats: [
        {
          label: 'Failures 7d',
          value: failures7d === null ? '—' : String(failures7d),
        },
        {
          label: 'First clip',
          value: scorecard
            ? `${scorecard.signups.reached_first_clip}/${scorecard.signups.total}`
            : '—',
        },
        {
          label: 'Open issues',
          value: scorecard ? String(scorecard.support_issues.open) : '—',
        },
      ],
      tone: 'tally',
    },
    {
      tab: 'team',
      title: 'Team & access',
      icon: Users,
      description: 'Clipper accounts, streamer assignments, trials and device limits.',
      stats: [
        { label: 'Clippers', value: String(clipperCount) },
        { label: 'On trial', value: String(trialCount) },
        { label: 'Streamers', value: String(streamerCount) },
      ],
      tone: 'tally',
    },
    {
      tab: 'revenue',
      title: 'Revenue & billing',
      icon: Wallet,
      description: 'Plans, payments, customer entitlements and prices.',
      stats: [
        {
          label: 'Active plans',
          value: scorecard ? String(scorecard.billing.active_subscriptions) : '—',
        },
        {
          label: 'Collected (month)',
          value: scorecard
            ? `₦${Number(scorecard.billing.collected_this_month_ngn || 0).toLocaleString('en-NG')}`
            : '—',
        },
        { label: 'Currency', value: scorecard?.billing.currency || 'NGN' },
      ],
      tone: 'gold',
    },
    {
      tab: 'system',
      title: 'System health',
      icon: Activity,
      description: 'AI engines, connected services and the safety rules in force.',
      stats: [
        { label: 'Status', value: health?.status ?? '—' },
        { label: 'Workers', value: String(health?.workers_active ?? 0) },
        { label: 'Auto-post', value: health?.auto_post_enabled ? 'On' : 'Off' },
      ],
      tone: 'cyan',
    },
    {
      tab: 'settings',
      title: 'Settings',
      icon: Sliders,
      description: 'AI model controls and provider configuration.',
      stats: [
        { label: 'Database', value: health?.database_connected ? 'OK' : 'Down' },
        { label: 'Storage', value: health?.storage_r2_healthy ? 'OK' : 'Issue' },
        { label: 'Disk', value: health?.scratch_disk_healthy ? 'OK' : 'Low' },
      ],
      tone: 'violet',
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={ShieldCheck}
        eyebrow="Admin"
        title={`Welcome back${user?.username ? `, ${user.username}` : ''}`}
        subtitle="Manage the platform in focused pages instead of one long settings screen."
      />

      {health?.blockers && health.blockers.length > 0 && (
        <div className={`${cardCls} border-amber-500/30 bg-amber-500/[0.06] p-4`}>
          <div className="flex items-start gap-2.5">
            <Activity className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <div className="min-w-0">
              <p className="text-xs font-bold text-amber-300">Attention needed</p>
              <ul className="mt-1 space-y-0.5 text-[11px] leading-relaxed text-dim">
                {health.blockers.map((b) => (
                  <li key={b}>• {b}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {sections.map((section) => {
          const Icon = section.icon;
          return (
            <button
              key={section.tab}
              type="button"
              onClick={() => onOpen(section.tab)}
              className={`${cardCls} group flex flex-col gap-4 p-5 text-left transition-colors hover:border-tally/50`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-start gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-line bg-ink text-tally">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <h2 className="font-display text-sm font-bold text-white">{section.title}</h2>
                    <p className="mt-0.5 text-xs leading-relaxed text-dim">{section.description}</p>
                  </div>
                </div>
                <ChevronRight className="mt-1 h-4 w-4 shrink-0 text-faint transition-colors group-hover:text-tally" />
              </div>

              <div className="grid grid-cols-3 gap-2">
                {section.stats.map((stat) => (
                  <div key={stat.label} className="rounded-lg border border-line bg-ink px-2.5 py-2">
                    <div className="text-[9px] uppercase tracking-wide text-faint">{stat.label}</div>
                    <div className="truncate text-sm font-bold text-white">{stat.value}</div>
                  </div>
                ))}
              </div>
            </button>
          );
        })}
      </div>

      <div className={`${cardCls} flex flex-wrap items-center justify-between gap-3 p-4`}>
        <div className="min-w-0">
          <p className="text-xs font-semibold text-white">Looking for clips?</p>
          <p className="text-[11px] text-dim">Review, collections and segments live in the workspace.</p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={health?.status === 'healthy' ? 'ok' : 'warn'}>
            {health?.status ?? 'unknown'}
          </Badge>
          <button
            type="button"
            onClick={() => onOpen('review')}
            className="inline-flex items-center gap-1 rounded-lg border border-line bg-panel2 px-3 py-1.5 text-[11px] font-semibold text-dim hover:text-white"
          >
            Open Review Station
            <ChevronRight className="h-3 w-3" />
          </button>
        </div>
      </div>
    </div>
  );
};
