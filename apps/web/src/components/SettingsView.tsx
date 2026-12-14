import React, { useEffect, useMemo, useState } from 'react';
import { useFeedback } from '../feedback';
import {
  Sliders, Shield, CheckCircle2, Key, Cpu, Zap, Users, UserPlus, Trash2,
  History, Clock, Download, Eye, LogIn, Loader2, BarChart3, MonitorSmartphone,
} from 'lucide-react';
import {
  ActivityEvent, AccessType, DailyAnalyticsResponse, ClipperUsageResponse, HealthStatus,
  AiModelSettings, Streamer, UserProfile,
} from '../types';
import { api } from '../api';
import {
  PageHeader, SectionTitle, Badge, Toggle, Modal, cardCls, insetCls, inputCls,
  selectCls, btnPrimary, btnGhost, iconBtnCls,
} from '../ui';
import { relativeTime, timeLeft, actionLabel } from '../format';

interface SettingsViewProps {
  health: HealthStatus | null;
  aiSettings: AiModelSettings | null;
  streamers?: Streamer[];
  onToggleRouter?: () => Promise<void>;
  onUpdateAiSettings?: (data: Partial<AiModelSettings>) => Promise<void>;
}

/** Badge describing the access terms in one glance. */
const accessBadge = (u: UserProfile) => {
  if (u.access_type === 'trial') {
    if (u.access_expired || (u.access_seconds_remaining ?? 0) <= 0) {
      return { label: 'Trial ended', tone: 'danger' as const };
    }
    return { label: `Trial · ${timeLeft(u.access_seconds_remaining)}`, tone: 'gold' as const };
  }
  return { label: 'Standard', tone: 'neutral' as const };
};

export const SettingsView: React.FC<SettingsViewProps> = ({
  health,
  aiSettings,
  streamers = [],
  onToggleRouter,
  onUpdateAiSettings,
}) => {
  const feedback = useFeedback();
  const [toggling, setToggling] = useState(false);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [newUsername, setNewUsername] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newStreamerIds, setNewStreamerIds] = useState<number[]>([]);
  const [newAccessType, setNewAccessType] = useState<AccessType>('standard');
  const [newTrialHours, setNewTrialHours] = useState(24);
  const [creatingUser, setCreatingUser] = useState(false);
  const [savingUserId, setSavingUserId] = useState<number | null>(null);

  const [activityFor, setActivityFor] = useState<UserProfile | null>(null);
  const [activityEvents, setActivityEvents] = useState<ActivityEvent[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);
  const [analytics, setAnalytics] = useState<DailyAnalyticsResponse | null>(null);
  const [analyticsDays, setAnalyticsDays] = useState<7 | 14 | 30>(14);
  const [analyticsUserId, setAnalyticsUserId] = useState<number | undefined>(undefined);
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [usage, setUsage] = useState<ClipperUsageResponse | null>(null);

  // Two channels can share a display name (a Twitch Larry and a TikTok Larry).
  // Add the platform only where names actually collide, so chips stay short.
  const displayLabel = useMemo(() => {
    const counts: Record<string, number> = {};
    streamers.forEach((s) => {
      counts[s.display_name] = (counts[s.display_name] || 0) + 1;
    });
    return (s: Streamer) =>
      counts[s.display_name] > 1 ? `${s.display_name} (${s.platform})` : s.display_name;
  }, [streamers]);

  const loadUsers = async () => {
    try {
      const list = await api.getUsers();
      setUsers(list);
    } catch {
      // ignore if non-admin
    }
  };

  const loadAnalytics = async (daysVal = analyticsDays, uidVal = analyticsUserId) => {
    setAnalyticsLoading(true);
    try {
      const data = await api.getDailyAnalytics(daysVal, uidVal);
      setAnalytics(data);
    } catch {
      // ignore if non-admin
    } finally {
      setAnalyticsLoading(false);
    }
  };

  const loadUsage = async (days = 30) => {
    try {
      setUsage(await api.getClipperUsage(days));
    } catch {
      // non-admin or transient failure
    }
  };

  useEffect(() => {
    loadUsers();
    loadAnalytics(analyticsDays, analyticsUserId);
    loadUsage(30);
    // Trial countdowns and activity numbers drift, so refresh the panel while it
    // is open. One minute is frequent enough without being noisy.
    const interval = setInterval(() => {
      loadUsers();
      loadAnalytics(analyticsDays, analyticsUserId);
    }, 60_000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const toggleNewStreamer = (id: number) => {
    setNewStreamerIds((prev) =>
      prev.includes(id) ? prev.filter((sid) => sid !== id) : [...prev, id]
    );
  };

  const handleCreateClipper = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUsername.trim() || !newEmail.trim() || newPassword.length < 6) return;
    setCreatingUser(true);
    try {
      await api.createClipperUser({
        username: newUsername.trim(),
        email: newEmail.trim(),
        password: newPassword,
        streamer_ids: newStreamerIds,
        access_type: newAccessType,
        trial_hours: newAccessType === 'trial' ? newTrialHours : undefined,
      });
      setNewUsername('');
      setNewEmail('');
      setNewPassword('');
      setNewStreamerIds([]);
      setNewAccessType('standard');
      setNewTrialHours(24);
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to create clipper account');
    } finally {
      setCreatingUser(false);
    }
  };

  const handleToggleUserStreamer = async (u: UserProfile, streamerId: number) => {
    const nextIds = u.streamer_ids.includes(streamerId)
      ? u.streamer_ids.filter((id) => id !== streamerId)
      : [...u.streamer_ids, streamerId];
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { streamer_ids: nextIds });
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to update access');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleToggleUserActive = async (u: UserProfile) => {
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { is_active: !u.is_active });
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to update user');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleDeleteUser = async (u: UserProfile) => {
    const ok = await feedback.confirm({
      title: `Remove ${u.username}?`,
      message: 'Their account and streamer access are deleted. Downloaded clips stay with whoever saved them.',
      confirmLabel: 'Remove',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteClipperUser(u.id);
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to delete user');
    }
  };

  const handleExtendTrial = async (u: UserProfile, hours: number) => {
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { access_type: 'trial', trial_hours: hours });
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to extend trial');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleConvertToStandard = async (u: UserProfile) => {
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { access_type: 'standard' });
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to convert to standard');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleResetPassword = async (u: UserProfile) => {
    const next = window.prompt(`New password for "${u.username}" (min 6 characters):`);
    if (next === null) return;
    if (next.length < 6) {
      feedback.info('Password must be at least 6 characters.');
      return;
    }
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { password: next });
      feedback.success(`Password updated for ${u.username}.`);
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to reset password');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleResetDevices = async (u: UserProfile) => {
    const ok = await feedback.confirm({
      title: `Sign out all devices for ${u.username}?`,
      message: 'They will need to sign in again, and both device slots become free.',
      confirmLabel: 'Sign out all',
      danger: true,
    });
    if (!ok) return;
    setSavingUserId(u.id);
    try {
      const result = await api.resetUserDevices(u.id);
      feedback.success(
        result.revoked > 0
          ? `Signed out ${result.revoked} device${result.revoked === 1 ? '' : 's'} for ${u.username}.`
          : `${u.username} had no active devices.`
      );
      await loadUsers();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to reset devices');
    } finally {
      setSavingUserId(null);
    }
  };

  const openActivity = async (u: UserProfile) => {
    setActivityFor(u);
    setActivityEvents([]);
    setActivityLoading(true);
    try {
      const events = await api.getUserActivity(u.id, 50);
      setActivityEvents(events);
    } catch (err: any) {
      feedback.error(err.message || 'Failed to load activity');
    } finally {
      setActivityLoading(false);
    }
  };

  const handleToggle = async () => {
    if (!onToggleRouter) return;
    setToggling(true);
    try {
      await onToggleRouter();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to toggle AI model');
    } finally {
      setToggling(false);
    }
  };

  const isRouterActive = aiSettings ? aiSettings.router_enabled : true;
  const isGroqActive = aiSettings?.groq_enabled ?? true;
  const isOpenRouterActive = aiSettings?.openrouter_enabled ?? true;
  const primaryProvider = aiSettings?.primary_provider ?? '9router';
  const [openrouterModelDraft, setOpenrouterModelDraft] = useState(
    aiSettings?.openrouter_model_id || 'nvidia/nemotron-3-ultra-550b-a55b:free',
  );
  const [savingOrModel, setSavingOrModel] = useState(false);

  const handleUpdateAi = async (patch: Partial<AiModelSettings>) => {
    if (!onUpdateAiSettings) return;
    setToggling(true);
    try {
      await onUpdateAiSettings(patch);
    } catch (err: any) {
      feedback.error(err.message || 'Failed to update AI settings');
    } finally {
      setToggling(false);
    }
  };

  const handleSaveOpenRouterModel = async () => {
    if (!onUpdateAiSettings || !openrouterModelDraft.trim()) return;
    setSavingOrModel(true);
    try {
      await onUpdateAiSettings({ openrouter_model_id: openrouterModelDraft.trim() });
    } catch (err: any) {
      feedback.error(err.message || 'Failed to save OpenRouter model');
    } finally {
      setSavingOrModel(false);
    }
  };

  const providers = [
    {
      name: '9router Gateway',
      description: `Primary AI model for picking viral clips (${aiSettings?.router_model_id || 'openai/gpt-6-luna'})`,
      status: isRouterActive ? 'Active' : 'Turned Off (Saving Credits)',
      isActive: isRouterActive,
      envVar: 'ROUTER_API_KEY & ROUTER_BASE_URL',
    },
    {
      name: 'Groq Cloud Engine',
      description: 'High-speed model (openai/gpt-oss-120b) used as backup and primary when 9router is off',
      status: isGroqActive ? 'Active' : 'Turned Off',
      isActive: isGroqActive,
      envVar: 'GROQ_API_KEY',
    },
    {
      name: 'OpenRouter Free Engine',
      description: `Free model runner (${aiSettings?.openrouter_model_id || 'nvidia/nemotron-3-ultra-550b-a55b:free'})`,
      status: !aiSettings?.openrouter_available
        ? 'Missing OPENROUTER_API_KEY'
        : isOpenRouterActive
        ? 'Active'
        : 'Turned Off',
      isActive: Boolean(aiSettings?.openrouter_available) && isOpenRouterActive,
      envVar: 'OPENROUTER_API_KEY',
    },
    {
      name: 'Deepgram Audio',
      description: 'Listens to stream speech and creates accurate timestamps',
      status: 'Active (Nova-3 model)',
      isActive: true,
      envVar: 'DEEPGRAM_API_KEY',
    },
    {
      name: 'Cloudflare R2 Storage',
      description: 'Stores final vertical MP4 clips and thumbnails',
      status: 'Active (10 GB budget)',
      isActive: true,
      envVar: 'R2_ACCESS_KEY_ID & R2_SECRET_ACCESS_KEY',
    },
    {
      name: 'Zernio Publishing',
      description: 'Posts clips directly to TikTok and YouTube Shorts',
      status: 'Connected',
      isActive: true,
      envVar: 'ZERNIO_API_KEY',
    },
  ];

  return (
    <div className="space-y-7">
      <PageHeader
        icon={Sliders}
        eyebrow="Configuration"
        title="System Settings & AI Controls"
        subtitle="Control which AI model finds highlights, turn 9router on or off to save credits, and check provider health."
      />

      {/* ── AI Engine & Credit Control ───────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Cpu className="h-3.5 w-3.5 text-tally" />
            AI Highlight Engine Control
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-5 p-6`}>
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="max-w-xl text-xs leading-relaxed text-dim">
              Choose your primary AI engine and toggle any provider on or off. If the primary engine hits a limit, the worker automatically falls back to the next enabled engine.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-dim">Primary:</span>
              {(['9router', 'groq', 'openrouter'] as const).map((prov) => (
                <button
                  key={prov}
                  type="button"
                  disabled={toggling}
                  onClick={() => handleUpdateAi({ primary_provider: prov })}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                    primaryProvider === prov
                      ? 'border-tally bg-tally/15 text-tally'
                      : 'border-line bg-ink text-dim hover:text-white'
                  }`}
                >
                  {prov === '9router' ? '9router' : prov === 'groq' ? 'Groq' : 'OpenRouter'}
                </button>
              ))}
            </div>
          </div>

          {/* 3-Engine Status Comparison Cards */}
          <div className="grid grid-cols-1 gap-4 pt-1 md:grid-cols-3">
            {/* 9router Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">9router Gateway</div>
                  <span className="mt-1 inline-block rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.router_model_id || 'openai/gpt-6-luna'}
                  </span>
                </div>
                <Toggle
                  checked={isRouterActive}
                  onChange={() => handleToggle()}
                  disabled={toggling}
                  label="Toggle 9router"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Finds viral clips, drama, and funny moments using GPT-6 Luna. Turn this off anytime to save credits.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === '9router' ? 'Primary engine' : 'Fallback'}</span>
                <span className={isRouterActive ? 'font-semibold text-emerald-400' : 'text-faint'}>
                  {isRouterActive ? 'Enabled' : 'Paused'}
                </span>
              </div>
            </div>

            {/* Groq Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isGroqActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">Groq GPT-OSS</div>
                  <span className="mt-1 inline-block rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.groq_model_id || 'openai/gpt-oss-120b'}
                  </span>
                </div>
                <Toggle
                  checked={isGroqActive}
                  onChange={() => handleUpdateAi({ groq_enabled: !isGroqActive })}
                  disabled={toggling}
                  label="Toggle Groq"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Fast Groq cloud scoring. Automatically steps in when 9router is paused or unavailable.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === 'groq' ? 'Primary engine' : 'Fallback'}</span>
                <span className={isGroqActive ? 'font-semibold text-emerald-400' : 'text-faint'}>
                  {isGroqActive ? 'Enabled' : 'Paused'}
                </span>
              </div>
            </div>

            {/* OpenRouter Free Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isOpenRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">OpenRouter (Free)</div>
                  <span className="mt-1 inline-block truncate rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.openrouter_model_id || 'nvidia/nemotron-3-ultra-550b-a55b:free'}
                  </span>
                </div>
                <Toggle
                  checked={isOpenRouterActive}
                  onChange={() => handleUpdateAi({ openrouter_enabled: !isOpenRouterActive })}
                  disabled={toggling}
                  label="Toggle OpenRouter"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Uses free OpenRouter models (Nemotron 3 Ultra 550B or Nano Omni 30B) with zero per-token cost.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { label: 'Nemotron 3 Ultra 550B', id: 'nvidia/nemotron-3-ultra-550b-a55b:free' },
                  { label: 'Nemotron 3 Nano Omni 30B', id: 'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free' },
                ].map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      setOpenrouterModelDraft(preset.id);
                      handleUpdateAi({ openrouter_model_id: preset.id });
                    }}
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-medium transition-colors ${
                      (aiSettings?.openrouter_model_id || openrouterModelDraft) === preset.id
                        ? 'border-tally bg-tally/15 text-tally'
                        : 'border-line bg-panel text-dim hover:text-white'
                    }`}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  value={openrouterModelDraft}
                  onChange={(e) => setOpenrouterModelDraft(e.target.value)}
                  placeholder="nvidia/nemotron-3-ultra-550b-a55b:free"
                  className="min-w-0 flex-1 rounded-lg border border-line bg-panel px-2.5 py-1 font-mono text-[11px] text-white focus:border-accent focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleSaveOpenRouterModel}
                  disabled={savingOrModel}
                  className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-white hover:border-lineS disabled:opacity-50"
                >
                  {savingOrModel ? '...' : 'Save'}
                </button>
              </div>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === 'openrouter' ? 'Primary engine' : 'Fallback'}</span>
                <span className={aiSettings?.openrouter_available ? 'font-semibold text-emerald-400' : 'text-amber-400'}>
                  {aiSettings?.openrouter_available
                    ? isOpenRouterActive
                      ? 'Key ready'
                      : 'Paused'
                    : 'Add OPENROUTER_API_KEY'}
                </span>
              </div>
            </div>
          </div>

          {/* Helpful Explanation Note */}
          <div className="flex items-start gap-3 rounded-xl border border-line bg-ink p-3.5 text-xs">
            <Zap className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <p className="leading-relaxed text-dim">
              <strong className="text-white">Smart Failover: </strong>
              If your primary engine hits a rate limit (429) or runs out of credits, the worker automatically tries the next enabled engine (OpenRouter, Groq, or 9router) without throwing away your recorded segments.
            </p>
          </div>
        </div>
      </section>

      {/* ── Connected services ───────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Key className="h-3.5 w-3.5 text-tally" />
            Connected Services & API Status
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-4 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            All cloud connections and services powering the background pipeline.
          </p>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {providers.map((p, idx) => (
              <div key={idx} className="space-y-1 rounded-xl border border-line bg-ink p-3.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-white">{p.name}</span>
                  <Badge tone={p.isActive ? 'ok' : 'warn'}>{p.status}</Badge>
                </div>
                <p className="text-[11px] text-dim">{p.description}</p>
                <p className="pt-1 font-mono text-[10px] text-faint">Env: {p.envVar}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Rules & Content Safety ───────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Shield className="h-3.5 w-3.5 text-emerald-400" />
            Rules & Content Safety
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-4 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            Protections built into the system to keep clips clean and costs controlled.
          </p>

          <div className="space-y-3 text-xs text-dim">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <div>
                <span className="font-bold text-white">Review Before Posting: </span>
                Clips must be approved by you in the dashboard before posting. Auto-posting is turned off by default.
              </div>
            </div>

            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <div>
                <span className="font-bold text-white">Streamer Permission Check: </span>
                Clips cannot be approved or published unless the streamer is marked as Granted in the dashboard.
              </div>
            </div>

            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <div>
                <span className="font-bold text-white">12-Hour Scratch Cleanup: </span>
                Raw footage and audio are cleared from the scratch disk after 12 hours. Finished clips and their cloud copies stay for 24 hours.
              </div>
            </div>

            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <div>
                <span className="font-bold text-white">Runs 100% in the Cloud: </span>
                All recording, transcribing, AI scoring, video editing, and social posting run in Docker containers on the cloud server. Your computer never has to do the heavy lifting.
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Daily Clipper Analytics ──────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <BarChart3 className="h-3.5 w-3.5 text-tally" />
            Daily Clipper Analytics
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-5 p-6`}>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs leading-relaxed text-dim">
              Track daily clip downloads, views, and visits per day or per clipper instead of only all-time totals.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={analyticsUserId ?? ''}
                onChange={(e) => {
                  const uid = e.target.value ? Number(e.target.value) : undefined;
                  setAnalyticsUserId(uid);
                  loadAnalytics(analyticsDays, uid);
                }}
                className={`${selectCls} !py-1.5 !text-xs`}
              >
                <option value="">All accounts</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.username}{u.is_admin ? ' (Admin)' : ''}
                  </option>
                ))}
              </select>
              {([7, 14, 30] as const).map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => {
                    setAnalyticsDays(d);
                    loadAnalytics(d, analyticsUserId);
                  }}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                    analyticsDays === d
                      ? 'border-tally bg-tally/15 text-tally'
                      : 'border-line bg-ink text-dim hover:text-white'
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>
          </div>

          {analytics ? (
            <>
              {/* Summary KPIs */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Today Downloads</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">
                    {analytics.summary.today_downloaded}
                  </div>
                  <div className="mt-0.5 text-[11px] text-dim">
                    Yesterday: {analytics.summary.yesterday_downloaded}
                  </div>
                </div>
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Today Views</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">
                    {analytics.summary.today_viewed}
                  </div>
                  <div className="mt-0.5 text-[11px] text-dim">
                    Yesterday: {analytics.summary.yesterday_viewed}
                  </div>
                </div>
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Active Today</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">
                    {analytics.summary.today_active_clippers}
                  </div>
                  <div className="mt-0.5 text-[11px] text-dim">
                    of {analytics.summary.total_clippers} clippers
                  </div>
                </div>
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">{analytics.days}d Total</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">
                    {analytics.summary.period_downloaded}
                  </div>
                  <div className="mt-0.5 text-[11px] text-dim">
                    {analytics.summary.period_viewed} views
                  </div>
                </div>
              </div>

              {/* Day-by-day visual chart */}
              {(() => {
                const maxVal = Math.max(
                  1,
                  ...analytics.daily.map((d) => Math.max(d.clips_downloaded, d.clips_viewed)),
                );
                return (
                  <div className={`${insetCls} space-y-3 p-4`}>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-semibold text-white">Day-by-Day Activity</span>
                      <div className="flex items-center gap-4 text-[11px] text-dim">
                        <span className="inline-flex items-center gap-1.5">
                          <span className="h-2 w-2 rounded-sm bg-tally" /> Downloads
                        </span>
                        <span className="inline-flex items-center gap-1.5">
                          <span className="h-2 w-2 rounded-sm bg-sky-400" /> Views
                        </span>
                        {analyticsLoading && <Loader2 className="h-3.5 w-3.5 animate-spin text-dim" />}
                      </div>
                    </div>
                    <div className="flex h-36 items-end gap-1.5 overflow-x-auto pb-1">
                      {analytics.daily.map((d) => {
                        const dlPct = Math.round((d.clips_downloaded / maxVal) * 100);
                        const vwPct = Math.round((d.clips_viewed / maxVal) * 100);
                        const label = d.date.slice(5);
                        return (
                          <div
                            key={d.date}
                            title={`${d.date}: ${d.clips_downloaded} downloads, ${d.clips_viewed} views, ${d.active_clippers} active`}
                            className="flex min-w-[26px] flex-1 flex-col items-center gap-1"
                          >
                            <div className="flex h-24 w-full items-end justify-center gap-0.5">
                              <div
                                style={{ height: `${Math.max(d.clips_downloaded > 0 ? 6 : 2, dlPct)}%` }}
                                className={`w-2.5 rounded-t ${d.clips_downloaded > 0 ? 'bg-tally' : 'bg-line'}`}
                              />
                              <div
                                style={{ height: `${Math.max(d.clips_viewed > 0 ? 6 : 2, vwPct)}%` }}
                                className={`w-2.5 rounded-t ${d.clips_viewed > 0 ? 'bg-sky-400' : 'bg-line'}`}
                              />
                            </div>
                            <span className="font-mono text-[9px] text-faint">{label}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}

              {/* Per-clipper daily breakdown table */}
              {analytics.clippers.length > 0 && (
                <div className="overflow-x-auto rounded-xl border border-line">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-line bg-ink text-[11px] uppercase tracking-wide text-faint">
                      <tr>
                        <th className="px-3.5 py-2.5">Account</th>
                        <th className="px-3.5 py-2.5">Today (DL / View)</th>
                        <th className="px-3.5 py-2.5">Yesterday (DL / View)</th>
                        <th className="px-3.5 py-2.5">{analytics.days}d Total</th>
                        <th className="px-3.5 py-2.5">Last Visit</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {analytics.clippers.map((c) => (
                        <tr
                          key={c.user_id}
                          onClick={() => {
                            const nextId = analyticsUserId === c.user_id ? undefined : c.user_id;
                            setAnalyticsUserId(nextId);
                            loadAnalytics(analyticsDays, nextId);
                          }}
                          className={`cursor-pointer transition-colors hover:bg-panel2/60 ${
                            analyticsUserId === c.user_id ? 'bg-tally/10' : ''
                          }`}
                        >
                          <td className="px-3.5 py-2.5 font-semibold text-white">
                            {c.username}{' '}
                            {c.is_admin && <Badge tone="neutral">Admin</Badge>}
                          </td>
                          <td className="px-3.5 py-2.5 font-mono text-white">
                            {c.today_downloaded} <span className="text-faint">/</span> {c.today_viewed}
                          </td>
                          <td className="px-3.5 py-2.5 font-mono text-dim">
                            {c.yesterday_downloaded} <span className="text-faint">/</span> {c.yesterday_viewed}
                          </td>
                          <td className="px-3.5 py-2.5 font-mono text-dim">
                            {c.period_downloaded} DL · {c.period_viewed} views · {c.period_visits} visits
                          </td>
                          <td className="px-3.5 py-2.5 text-dim">
                            {c.last_seen_at ? relativeTime(c.last_seen_at) : 'Never'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <div className="flex items-center gap-2 py-6 text-xs text-dim">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading daily analytics...
            </div>
          )}
        </div>
      </section>

      {/* ── Value by clipper ─────────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Users className="h-3.5 w-3.5 text-tally" />
            Clipper value (last {usage?.window_days ?? 30} days)
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-4 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            Who is actually using the platform: downloads, views, approvals and active days per
            account. This is the view to price seats and spot heavy users from.
          </p>

          <div className="flex items-center justify-end gap-2">
            {([7, 30, 90] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => loadUsage(d)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                  (usage?.window_days ?? 30) === d
                    ? 'border-tally bg-tally/15 text-tally'
                    : 'border-line bg-ink text-dim hover:text-white'
                }`}
              >
                {d}d
              </button>
            ))}
          </div>

          {usage ? (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Downloads</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">{usage.total_clips_downloaded}</div>
                </div>
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Active clippers</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">{usage.active_clippers}</div>
                </div>
                <div className={`${insetCls} p-3.5`}>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Accounts</div>
                  <div className="mt-1 font-display text-2xl font-bold text-white">{usage.rows.length}</div>
                </div>
              </div>

              <div className="space-y-2 sm:hidden">
                {usage.rows.map((row) => (
                  <div key={row.user_id} className={`${insetCls} space-y-2 p-3`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-semibold text-white">
                        {row.username}
                        {row.is_admin && <span className="ml-1.5 text-[10px] text-tally">admin</span>}
                      </span>
                      <span className="shrink-0 text-[10px] text-faint">
                        {row.last_seen_at ? new Date(row.last_seen_at).toLocaleDateString() : '—'}
                      </span>
                    </div>
                    <div className="grid grid-cols-4 gap-1.5 text-center">
                      {([
                        ['Downloads', row.clips_downloaded],
                        ['Views', row.clips_viewed],
                        ['Approved', row.clips_approved],
                        ['Active days', row.active_days],
                      ] as [string, number][]).map(([label, value]) => (
                        <div key={label}>
                          <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                          <div className="text-sm font-bold tabular-nums text-white">{value}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>

              <div className="hidden overflow-x-auto sm:block">
                <table className="w-full min-w-[560px] text-left text-xs">
                  <thead className="text-[10px] uppercase tracking-wide text-faint">
                    <tr className="border-b border-line">
                      <th className="py-2 pr-3">Clipper</th>
                      <th className="py-2 pr-3 text-right">Downloads</th>
                      <th className="py-2 pr-3 text-right">Views</th>
                      <th className="py-2 pr-3 text-right">Approved</th>
                      <th className="py-2 pr-3 text-right">Active days</th>
                      <th className="py-2 text-right">Last seen</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usage.rows.map((row) => (
                      <tr key={row.user_id} className="border-b border-line/60 last:border-0">
                        <td className="py-2 pr-3">
                          <span className="font-semibold text-white">{row.username}</span>
                          {row.is_admin && <span className="ml-1.5 text-[10px] text-tally">admin</span>}
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums text-slate-200">{row.clips_downloaded}</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-dim">{row.clips_viewed}</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-dim">{row.clips_approved}</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-dim">{row.active_days}</td>
                        <td className="py-2 text-right text-[11px] text-faint">
                          {row.last_seen_at ? new Date(row.last_seen_at).toLocaleDateString() : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <div className="flex items-center gap-2 py-6 text-xs text-dim">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading clipper usage...
            </div>
          )}
        </div>
      </section>

      {/* ── Team & Clipper Access ────────────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Users className="h-3.5 w-3.5 text-tally" />
            Team & Clipper Access
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-5 p-6`}>
          <p className="text-xs leading-relaxed text-dim">
            Create login accounts for other clippers, choose which streamers they can see, and set
            how long their access lasts. Activity is recorded automatically — last visit, clips
            downloaded, and each action.
          </p>

          <form onSubmit={handleCreateClipper} className={`${insetCls} space-y-4 p-4`}>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <input
                type="text"
                required
                minLength={3}
                value={newUsername}
                onChange={(e) => setNewUsername(e.target.value)}
                placeholder="Clipper username (e.g. john)"
                className={inputCls}
              />
              <input
                type="email"
                required
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="Email (e.g. john@example.com)"
                className={inputCls}
              />
              <input
                type="password"
                required
                minLength={6}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Password (min 6 chars)"
                className={inputCls}
              />
            </div>

            <div className="space-y-2">
              <p className="text-[11px] font-bold uppercase tracking-wider text-faint">
                Access type
              </p>
              <div className="flex flex-wrap items-center gap-2">
                {(['standard', 'trial'] as AccessType[]).map((type) => (
                  <button
                    key={type}
                    type="button"
                    onClick={() => setNewAccessType(type)}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
                      newAccessType === type
                        ? 'border-tally bg-tally/20 text-white'
                        : 'border-line bg-panel2 text-dim hover:text-white'
                    }`}
                  >
                    {type === 'standard' ? 'Standard (no expiry)' : 'Trial (auto-expires)'}
                  </button>
                ))}
                {newAccessType === 'trial' && (
                  <select
                    value={newTrialHours}
                    onChange={(e) => setNewTrialHours(Number(e.target.value))}
                    className={selectCls}
                    aria-label="Trial length"
                  >
                    <option value={24}>24 hours</option>
                    <option value={72}>72 hours</option>
                    <option value={168}>7 days</option>
                    <option value={336}>14 days</option>
                  </select>
                )}
              </div>
              {newAccessType === 'trial' && (
                <p className="text-[11px] leading-relaxed text-faint">
                  The account stops working when the window ends. Their data is kept, so you can
                  convert them to standard in one click if they pay.
                </p>
              )}
            </div>

            <div className="space-y-2">
              <p className="text-[11px] font-bold uppercase tracking-wider text-faint">
                Allow access to these streamers:
              </p>
              <div className="flex flex-wrap gap-2">
                {streamers.map((s) => {
                  const checked = newStreamerIds.includes(s.id);
                  return (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => toggleNewStreamer(s.id)}
                      className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
                        checked
                          ? 'border-tally bg-tally/20 text-white'
                          : 'border-line bg-panel2 text-dim hover:text-white'
                      }`}
                    >
                      {s.display_name} ({s.platform})
                    </button>
                  );
                })}
              </div>
            </div>

            <button
              type="submit"
              disabled={creatingUser}
              className={btnPrimary}
            >
              <UserPlus className="h-4 w-4" />
              {creatingUser ? 'Creating...' : 'Create Clipper Account'}
            </button>
          </form>

          <div className="space-y-3">
            {users.filter((u) => !u.is_admin).length === 0 ? (
              <p className="text-xs text-faint">No clipper accounts added yet.</p>
            ) : (
              users
                .filter((u) => !u.is_admin)
                .map((u) => {
                  const badge = accessBadge(u);
                  const t = u.access_type || 'standard';
                  const busy = savingUserId === u.id;
                  return (
                    <div key={u.id} className={`${insetCls} overflow-hidden`}>
                      <div className="flex flex-col gap-4 p-4">
                        {/* Identity + status */}
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-sm font-semibold text-white">{u.username}</span>
                              <Badge tone={badge.tone}>{badge.label}</Badge>
                              {u.is_active ? (
                                <Badge tone="ok">Active</Badge>
                              ) : (
                                <Badge tone="danger">Paused</Badge>
                              )}
                            </div>
                            <p className="mt-0.5 truncate text-xs text-dim">{u.email}</p>
                          </div>

                          <button
                            type="button"
                            onClick={() => openActivity(u)}
                            className={btnGhost}
                          >
                            <History className="h-3.5 w-3.5" />
                            Activity
                          </button>
                        </div>

                        {/* What they have actually done */}
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                          <div className="rounded-lg border border-line bg-panel2 px-3 py-2">
                            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                              <LogIn className="h-3 w-3" /> Last visit
                            </div>
                            <div className="mt-0.5 text-xs font-semibold text-white">
                              {relativeTime(u.last_seen_at ?? u.last_login_at)}
                            </div>
                          </div>
                          <div className="rounded-lg border border-line bg-panel2 px-3 py-2">
                            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                              <Download className="h-3 w-3" /> Downloads
                            </div>
                            <div className="mt-0.5 text-xs font-semibold text-white">
                              {u.clips_downloaded ?? 0}
                            </div>
                          </div>
                          <div className="rounded-lg border border-line bg-panel2 px-3 py-2">
                            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                              <Eye className="h-3 w-3" /> Clips viewed
                            </div>
                            <div className="mt-0.5 text-xs font-semibold text-white">
                              {u.clips_viewed ?? 0}
                            </div>
                          </div>
                          <div className="rounded-lg border border-line bg-panel2 px-3 py-2">
                            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                              <Clock className="h-3 w-3" /> Added
                            </div>
                            <div className="mt-0.5 text-xs font-semibold text-white">
                              {relativeTime(u.created_at)}
                            </div>
                          </div>
                          <div className="rounded-lg border border-line bg-panel2 px-3 py-2">
                            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                              <MonitorSmartphone className="h-3 w-3" /> Devices
                            </div>
                            <div className="mt-0.5 text-xs font-semibold text-white">
                              {u.active_devices ?? 0} / 2
                            </div>
                          </div>
                        </div>

                        {/* Assigned streamers */}
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="mr-1 text-[11px] text-faint">Assigned streamers:</span>
                          {streamers.map((s) => {
                            const hasAccess = u.streamer_ids.includes(s.id);
                            return (
                              <button
                                key={s.id}
                                type="button"
                                disabled={busy}
                                onClick={() => handleToggleUserStreamer(u, s.id)}
                                className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors disabled:opacity-40 ${
                                  hasAccess
                                    ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                                    : 'border-line bg-panel2 text-faint hover:text-dim'
                                }`}
                              >
                                {hasAccess ? '✓ ' : '+ '}
                                {displayLabel(s)}
                              </button>
                            );
                          })}
                        </div>

                        {/* Access + account actions */}
                        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
                          {t === 'trial' ? (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleExtendTrial(u, 24)}
                                className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                              >
                                Extend 24h
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleExtendTrial(u, 168)}
                                className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                              >
                                Extend 7 days
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleConvertToStandard(u)}
                                className="inline-flex items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-300 transition-colors hover:bg-emerald-500/20 disabled:opacity-40"
                              >
                                Convert to standard
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleExtendTrial(u, 24)}
                              className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                            >
                              Start 24h trial
                            </button>
                          )}

                          <span className="flex-1" />

                          {(u.active_devices ?? 0) > 0 && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleResetDevices(u)}
                              className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                            >
                              <MonitorSmartphone className="mr-1 h-3 w-3" />
                              Reset devices
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleResetPassword(u)}
                            className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                          >
                            <Key className="mr-1 h-3 w-3" />
                            Reset password
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleToggleUserActive(u)}
                            className="inline-flex items-center justify-center rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] font-semibold text-dim transition-colors hover:border-lineS hover:text-white disabled:opacity-40"
                          >
                            {u.is_active ? 'Pause' : 'Activate'}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteUser(u)}
                            className="inline-flex items-center justify-center rounded-lg border border-rose-500/25 bg-rose-500/10 p-1.5 text-rose-300 transition-colors hover:bg-rose-500/20"
                            title="Remove clipper"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })
            )}
          </div>
        </div>
      </section>

      {/* ── Activity drawer ──────────────────────────────────── */}
      <Modal
        open={!!activityFor}
        onClose={() => setActivityFor(null)}
        title={activityFor ? `${activityFor.username} · activity` : 'Activity'}
        description="The last 50 recorded actions, newest first."
        width="max-w-2xl"
      >
        {activityLoading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-dim">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading activity…
          </div>
        ) : activityEvents.length === 0 ? (
          <p className="py-8 text-center text-xs text-faint">
            Nothing recorded yet. Logins and clip downloads will appear here.
          </p>
        ) : (
          <ol className="space-y-2">
            {activityEvents.map((ev) => (
              <li
                key={ev.id}
                className="flex items-start justify-between gap-4 rounded-xl border border-line bg-ink px-3 py-2.5"
              >
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-white">{actionLabel(ev.action)}</p>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-faint">
                    {ev.target_type ? `${ev.target_type} #${ev.target_id}` : ev.action}
                    {ev.ip_address ? ` · ${ev.ip_address}` : ''}
                  </p>
                </div>
                <span className="shrink-0 text-[11px] text-dim" title={new Date(ev.created_at).toLocaleString()}>
                  {relativeTime(ev.created_at)}
                </span>
              </li>
            ))}
          </ol>
        )}
      </Modal>
    </div>
  );
};
