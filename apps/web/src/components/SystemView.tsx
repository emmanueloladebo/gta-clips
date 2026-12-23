import React from 'react';
import {
  Activity, Key, Shield, CheckCircle2, Loader2, Database, HardDrive, Cpu, Clock,
} from 'lucide-react';
import { AiModelSettings, HealthStatus } from '../types';
import { PageHeader, SectionTitle, Badge, cardCls, btnGhost } from '../ui';

/* ─────────────────────────────────────────────────────────────
   System health.

   Split out of Settings: what is running, whether it is healthy, and which
   safety rules are in force. Read-only by design — anything you can change
   lives in Settings, so this page is safe to glance at.
   ───────────────────────────────────────────────────────────── */

interface SystemViewProps {
  health: HealthStatus | null;
  aiSettings: AiModelSettings | null;
  onRefresh?: () => void;
}

export const SystemView: React.FC<SystemViewProps> = ({ health, aiSettings, onRefresh }) => {
  const providers = [
    {
      name: '9router Gateway',
      description: `Primary AI model (${aiSettings?.router_model_id || 'openai/gpt-6-luna'})`,
      ready: Boolean(aiSettings?.router_available),
      envVar: 'ROUTER_API_KEY',
    },
    {
      name: 'Groq Cloud',
      description: `Fast fallback scorer (${aiSettings?.groq_model_id || 'openai/gpt-oss-120b'})`,
      ready: Boolean(aiSettings?.groq_available),
      envVar: 'GROQ_API_KEY',
    },
    {
      name: 'FastRouter',
      description: `Fast paid fallback (${aiSettings?.fastrouter_model_id || 'deepseek/deepseek-v4.1-flash-1214'})`,
      ready: Boolean(aiSettings?.fastrouter_available),
      envVar: 'FASTROUTER_API_KEY',
    },
    {
      name: 'OpenRouter',
      description: `Free model runner (${aiSettings?.openrouter_model_id || '—'})`,
      ready: Boolean(aiSettings?.openrouter_available),
      envVar: 'OPENROUTER_API_KEY',
    },
    {
      name: 'Deepgram Audio',
      description: 'Speech transcription with word timestamps',
      ready: true,
      envVar: 'DEEPGRAM_API_KEY',
    },
    {
      name: 'Cloudflare R2',
      description: 'Clip and thumbnail storage',
      ready: Boolean(health?.storage_r2_healthy),
      envVar: 'R2_ACCESS_KEY_ID',
    },
    {
      name: 'Bachs Payments',
      description: 'Naira checkout and payment webhooks',
      ready: true,
      envVar: 'BACHS_API_KEY',
    },
  ];

  const checks = [
    { label: 'Database', ok: Boolean(health?.database_connected), icon: Database },
    { label: 'R2 storage', ok: Boolean(health?.storage_r2_healthy), icon: HardDrive },
    { label: 'Scratch disk', ok: Boolean(health?.scratch_disk_healthy), icon: HardDrive },
    { label: 'Workers', ok: (health?.workers_active ?? 0) > 0, icon: Cpu },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Activity}
        eyebrow="Admin · System"
        title="System health"
        subtitle="What is running, what is connected, and which protections are in force."
        actions={
          onRefresh ? (
            <button type="button" onClick={onRefresh} className={btnGhost}>
              <Loader2 className="h-3.5 w-3.5" /> Refresh
            </button>
          ) : undefined
        }
      />

      {!health ? (
        <div className="flex items-center gap-2 py-10 text-xs text-dim">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading health…
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {checks.map((check) => {
              const Icon = check.icon;
              return (
                <div key={check.label} className={`${cardCls} p-4`}>
                  <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-faint">
                    <Icon className="h-3 w-3" /> {check.label}
                  </div>
                  <div className={`mt-1 text-sm font-bold ${check.ok ? 'text-emerald-400' : 'text-rose-400'}`}>
                    {check.ok ? 'Healthy' : 'Needs attention'}
                  </div>
                </div>
              );
            })}
          </div>

          <div className={`${cardCls} flex flex-wrap items-center justify-between gap-3 p-4`}>
            <div className="flex items-center gap-2">
              <Badge tone={health.status === 'healthy' ? 'ok' : 'warn'}>{health.status}</Badge>
              <span className="text-[11px] text-dim">Environment: {health.environment}</span>
              <span className="text-[11px] text-dim">· Workers active: {health.workers_active}</span>
            </div>
            <Badge tone={health.auto_post_enabled ? 'warn' : 'ok'}>
              Auto-post {health.auto_post_enabled ? 'ON' : 'OFF'}
            </Badge>
          </div>

          {health.blockers.length > 0 && (
            <div className={`${cardCls} border-amber-500/30 bg-amber-500/[0.06] p-4`}>
              <p className="text-xs font-bold text-amber-300">Blockers</p>
              <ul className="mt-1 space-y-0.5 text-[11px] leading-relaxed text-dim">
                {health.blockers.map((b) => <li key={b}>• {b}</li>)}
              </ul>
            </div>
          )}
        </>
      )}

      <SectionTitle>
        <span className="inline-flex items-center gap-2">
          <Key className="h-3.5 w-3.5 text-tally" /> Connected services
        </span>
      </SectionTitle>
      <div className={`${cardCls} p-5`}>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {providers.map((p) => (
            <div key={p.name} className="rounded-xl border border-line bg-ink p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-white">{p.name}</span>
                <Badge tone={p.ready ? 'ok' : 'warn'}>{p.ready ? 'Ready' : 'Missing key'}</Badge>
              </div>
              <p className="mt-1 text-[11px] text-dim">{p.description}</p>
              <p className="mt-1 font-mono text-[10px] text-faint">Env: {p.envVar}</p>
            </div>
          ))}
        </div>
      </div>

      <SectionTitle>
        <span className="inline-flex items-center gap-2">
          <Shield className="h-3.5 w-3.5 text-emerald-400" /> Rules in force
        </span>
      </SectionTitle>
      <div className={`${cardCls} space-y-3 p-5 text-xs text-dim`}>
        {[
          ['Review before posting', 'Clips must be approved in the dashboard before publishing. Auto-post is off.'],
          ['Creator permission check', 'A clip cannot be approved unless the streamer is marked Granted.'],
          ['24-hour raw cleanup', 'Raw footage clears from scratch after 24 hours; finished clips stay 24 hours.'],
          ['Prepaid billing', 'No automatic charges. Access ends when the paid period ends, with an email reminder first.'],
          ['Runs in the cloud', 'Capture, scoring, editing and storage all run on the server.'],
        ].map(([title, body]) => (
          <div key={title} className="flex items-start gap-2.5">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            <div>
              <span className="font-bold text-white">{title}: </span>
              {body}
            </div>
          </div>
        ))}
      </div>

      <p className="flex items-center gap-1.5 pb-4 text-[11px] text-faint">
        <Clock className="h-3 w-3" /> Health refreshes with the dashboard every 10 seconds.
      </p>
    </div>
  );
};
