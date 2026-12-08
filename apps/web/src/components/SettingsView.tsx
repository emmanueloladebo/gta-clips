import React, { useEffect, useMemo, useState } from 'react';
import {
  Sliders, Shield, CheckCircle2, Key, Cpu, Zap, Users, UserPlus, Trash2,
  History, Clock, Download, Eye, LogIn, Loader2,
} from 'lucide-react';
import { ActivityEvent, AccessType, HealthStatus, AiModelSettings, Streamer, UserProfile } from '../types';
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

  const loadUsers = async () => {    try {
      const list = await api.getUsers();
      setUsers(list);
    } catch {
      // ignore if non-admin
    }
  };

  useEffect(() => {
    loadUsers();
    // Trial countdowns and activity numbers drift, so refresh the panel while it
    // is open. One minute is frequent enough without being noisy.
    const interval = setInterval(loadUsers, 60_000);
    return () => clearInterval(interval);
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
      alert(err.message || 'Failed to create clipper account');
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
      alert(err.message || 'Failed to update access');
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
      alert(err.message || 'Failed to update user');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleDeleteUser = async (u: UserProfile) => {
    if (!window.confirm(`Remove clipper account "${u.username}"?`)) return;
    try {
      await api.deleteClipperUser(u.id);
      await loadUsers();
    } catch (err: any) {
      alert(err.message || 'Failed to delete user');
    }
  };

  const handleExtendTrial = async (u: UserProfile, hours: number) => {
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { access_type: 'trial', trial_hours: hours });
      await loadUsers();
    } catch (err: any) {
      alert(err.message || 'Failed to extend trial');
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
      alert(err.message || 'Failed to convert to standard');
    } finally {
      setSavingUserId(null);
    }
  };

  const handleResetPassword = async (u: UserProfile) => {
    const next = window.prompt(`New password for "${u.username}" (min 6 characters):`);
    if (next === null) return;
    if (next.length < 6) {
      alert('Password must be at least 6 characters.');
      return;
    }
    setSavingUserId(u.id);
    try {
      await api.updateClipperUser(u.id, { password: next });
      alert(`Password updated for ${u.username}.`);
      await loadUsers();
    } catch (err: any) {
      alert(err.message || 'Failed to reset password');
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
      alert(err.message || 'Failed to load activity');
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
      alert(err.message || 'Failed to toggle AI model');
    } finally {
      setToggling(false);
    }
  };

  const isRouterActive = aiSettings ? aiSettings.router_enabled : true;

  const providers = [
    {
      name: '9router Gateway',
      description: 'Primary AI model for picking viral clips (openai/gpt-6-luna)',
      status: isRouterActive ? 'Active' : 'Turned Off (Saving Credits)',
      isActive: isRouterActive,
      envVar: 'ROUTER_API_KEY & ROUTER_BASE_URL',
    },
    {
      name: 'Groq Cloud Engine',
      description: 'High-speed model (openai/gpt-oss-120b) used as backup and primary when 9router is off',
      status: 'Active (Always Ready)',
      isActive: true,
      envVar: 'GROQ_API_KEY',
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
              Switch or pause models whenever you want to cut down on API usage and save credits.
            </p>
            <div className="flex items-center gap-3">
              <span className={`text-xs font-semibold ${isRouterActive ? 'text-emerald-400' : 'text-amber-400'}`}>
                {toggling
                  ? 'Switching...'
                  : isRouterActive
                  ? '9router is ON (Click to turn off)'
                  : '9router is OFF (Click to turn on)'}
              </span>
              <Toggle
                checked={isRouterActive}
                onChange={() => handleToggle()}
                disabled={toggling}
                label="9router AI engine"
              />
            </div>
          </div>

          {/* Status Comparison Cards */}
          <div className="grid grid-cols-1 gap-4 pt-1 md:grid-cols-2">
            {/* 9router Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-white">9router Gateway</span>
                  <span className="rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    openai/gpt-6-luna
                  </span>
                </div>
                {isRouterActive ? <Badge tone="ok">In use</Badge> : <Badge tone="neutral">Paused</Badge>}
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Finds viral clips, relationship drama, and funny moments using GPT-6 Luna. Turn this off when you want to avoid high credit charges.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-1 text-[11px] text-dim">
                <span>Cost tier: Higher</span>
                <span className={isRouterActive ? 'font-semibold text-emerald-400' : 'text-faint'}>
                  {isRouterActive ? 'Active in clip detection' : '0 credits being used'}
                </span>
              </div>
            </div>

            {/* Groq Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                !isRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-white">Groq GPT-OSS</span>
                  <span className="rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    openai/gpt-oss-120b
                  </span>
                </div>
                {!isRouterActive ? (
                  <Badge tone="tally" dot="bg-tally animate-pulse-soft">Active primary</Badge>
                ) : (
                  <Badge tone="neutral">Fallback ready</Badge>
                )}
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Ultra-fast model with strict highlight extraction. When 9router is paused, Groq immediately handles 100% of highlight detection.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-1 text-[11px] text-dim">
                <span>Cost tier: Low cost</span>
                <span className="font-semibold text-emerald-400">Always available</span>
              </div>
            </div>
          </div>

          {/* Helpful Explanation Note */}
          <div className="flex items-start gap-3 rounded-xl border border-line bg-ink p-3.5 text-xs">
            <Zap className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <p className="leading-relaxed text-dim">
              <strong className="text-white">Credit-Saving Mode: </strong>
              Whenever you turn off 9router, the worker completely stops calling 9router. No extra setup is needed — Groq takes over right away to score transcripts and generate clips without spending your 9router balance.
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
                <span className="font-bold text-white">24-Hour Storage Cleanup: </span>
                Raw footage, audio, and old media files are cleared after 24 hours to keep disk usage low and avoid extra fees.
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
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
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
