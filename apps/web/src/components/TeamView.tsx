import React, { useEffect, useMemo, useState } from 'react';
import {
  Users, UserPlus, Trash2, History, Clock, Download, Eye, LogIn,
  Loader2, MonitorSmartphone, Key, BarChart3, Mail, Send,
} from 'lucide-react';
import {
  ActivityEvent, AccessType, Clip, ClipperUsageResponse, Streamer, StreamerRequest, UserProfile,
} from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import {
  PageHeader, SectionTitle, Badge, Modal, cardCls, insetCls, inputCls,
  selectCls, btnPrimary, btnGhost,
} from '../ui';
import { relativeTime, timeLeft, actionLabel } from '../format';

/* ─────────────────────────────────────────────────────────────
   Team & access.

   Moved out of the old Settings page unchanged, so every action that existed
   there still works: create, assign streamers, trial/extend/convert, reset
   devices, reset password, pause, delete and activity history.
   ───────────────────────────────────────────────────────────── */

interface TeamViewProps {
  streamers: Streamer[];
  clips?: Clip[];
  onOpenInReview?: (clipId: number) => void;
}

const accessBadge = (u: UserProfile) => {
  if (u.access_type === 'trial') {
    if (u.access_expired || (u.access_seconds_remaining ?? 0) <= 0) {
      return { label: 'Trial ended', tone: 'danger' as const };
    }
    return { label: `Trial · ${timeLeft(u.access_seconds_remaining)}`, tone: 'gold' as const };
  }
  return { label: 'Standard', tone: 'neutral' as const };
};

export const TeamView: React.FC<TeamViewProps> = ({ streamers, clips = [], onOpenInReview }) => {
  const feedback = useFeedback();
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [loading, setLoading] = useState(true);

  const [newUsername, setNewUsername] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newStreamerIds, setNewStreamerIds] = useState<number[]>([]);
  const [newAccessType, setNewAccessType] = useState<AccessType>('standard');
  const [newTrialHours, setNewTrialHours] = useState(24);
  const [creatingUser, setCreatingUser] = useState(false);
  const [savingUserId, setSavingUserId] = useState<number | null>(null);
  const [passwordFor, setPasswordFor] = useState<UserProfile | null>(null);
  const [passwordDraft, setPasswordDraft] = useState('');

  const [activityFor, setActivityFor] = useState<UserProfile | null>(null);
  const [activityEvents, setActivityEvents] = useState<ActivityEvent[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);
  const [activityFilter, setActivityFilter] = useState<'all' | 'download' | 'view' | 'review' | 'login'>('all');

  const clipsById = useMemo(() => {
    const map = new Map<number, Clip>();
    for (const c of clips) map.set(c.id, c);
    return map;
  }, [clips]);

  const [usage, setUsage] = useState<ClipperUsageResponse | null>(null);

  const [streamerRequests, setStreamerRequests] = useState<StreamerRequest[]>([]);
  const [requestNotes, setRequestNotes] = useState<Record<number, string>>({});
  const [resolvingRequest, setResolvingRequest] = useState<number | null>(null);

  const [emailModalOpen, setEmailModalOpen] = useState(false);
  const [emailTarget, setEmailTarget] = useState<'all' | 'single'>('all');
  const [emailUserId, setEmailUserId] = useState<string>('');
  const [emailSubject, setEmailSubject] = useState('');
  const [emailMessage, setEmailMessage] = useState('');
  const [emailBadge, setEmailBadge] = useState('UPDATE');
  const [emailCtaLabel, setEmailCtaLabel] = useState('Open Klypa');
  const [emailCtaUrl, setEmailCtaUrl] = useState('');
  const [sendingEmail, setSendingEmail] = useState(false);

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
      setUsers(await api.getUsers());
    } catch {
      /* non-admin or transient */
    } finally {
      setLoading(false);
    }
  };

  const loadUsage = async (days = 30) => {
    try {
      setUsage(await api.getClipperUsage(days));
    } catch {
      /* ignore */
    }
  };

  const loadRequests = async () => {
    try {
      setStreamerRequests(await api.adminGetStreamerRequests());
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    loadUsers();
    loadUsage(30);
    loadRequests();
    const interval = setInterval(() => {
      loadUsers();
      loadRequests();
    }, 60_000);
    return () => clearInterval(interval);
  }, []);

  const updateRequest = async (req: StreamerRequest, status: 'resolved' | 'rejected') => {
    setResolvingRequest(req.id);
    try {
      const note = requestNotes[req.id];
      const updated = await api.adminUpdateStreamerRequest(req.id, {
        status,
        ...(note !== undefined ? { admin_note: note } : {}),
      });
      setStreamerRequests((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setRequestNotes((prev) => {
        const next = { ...prev };
        delete next[req.id];
        return next;
      });
      feedback.success(
        status === 'resolved'
          ? `Marked ${req.streamer_name} as resolved.`
          : `Rejected the request for ${req.streamer_name}.`
      );
    } catch (err: any) {
      feedback.error(err?.message || 'Could not update the streamer request');
    } finally {
      setResolvingRequest(null);
    }
  };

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
      feedback.success('Clipper account created.');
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

  const submitPassword = async () => {
    if (!passwordFor) return;
    if (passwordDraft.length < 6) {
      feedback.info('Password must be at least 6 characters.');
      return;
    }
    setSavingUserId(passwordFor.id);
    try {
      await api.updateClipperUser(passwordFor.id, { password: passwordDraft });
      feedback.success(`Password updated for ${passwordFor.username}.`);
      setPasswordFor(null);
      setPasswordDraft('');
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
    setActivityFilter('all');
    setActivityLoading(true);
    try {
      setActivityEvents(await api.getUserActivity(u.id, 100));
    } catch (err: any) {
      feedback.error(err.message || 'Failed to load activity');
    } finally {
      setActivityLoading(false);
    }
  };

  const applyEmailPreset = (preset: 'clips' | 'trial' | 'update') => {
    const baseUrl = typeof window !== 'undefined' ? window.location.origin : '';
    if (preset === 'clips') {
      setEmailBadge('NEW CLIPS');
      setEmailSubject('Clips are active — grab your fresh moments');
      setEmailMessage(
        'Fresh clips are live in your dashboard and ready to download and post. Open your collection to check the newest moments before they expire.'
      );
      setEmailCtaLabel('Get your clips');
      setEmailCtaUrl(baseUrl);
    } else if (preset === 'trial') {
      setEmailBadge('TRIAL');
      setEmailSubject('Quick check-in on your Klypa trial');
      setEmailMessage(
        'Hope you are finding good clips! Let us know if you need any help or want to keep your access going before your trial ends.'
      );
      setEmailCtaLabel('Open dashboard');
      setEmailCtaUrl(baseUrl);
    } else {
      setEmailBadge('UPDATE');
      setEmailSubject('');
      setEmailMessage('');
      setEmailCtaLabel('Open Klypa');
      setEmailCtaUrl(baseUrl);
    }
  };

  const handleSendEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!emailSubject.trim() || !emailMessage.trim()) return;
    if (emailTarget === 'single' && !emailUserId) {
      feedback.error('Pick a clipper to email.');
      return;
    }
    setSendingEmail(true);
    try {
      const res = await api.sendCustomEmail({
        subject: emailSubject.trim(),
        message: emailMessage.trim(),
        target: emailTarget,
        user_id: emailTarget === 'single' ? Number(emailUserId) : undefined,
        badge: emailBadge.trim() || 'UPDATE',
        cta_label: emailCtaLabel.trim() || undefined,
        cta_url: emailCtaUrl.trim() || undefined,
      });
      feedback.success(
        `Sent to ${res.sent_count} clipper${res.sent_count === 1 ? '' : 's'}` +
          (res.skipped_count ? ` (${res.skipped_count} skipped)` : '') +
          (res.failed_count ? ` (${res.failed_count} failed)` : '') +
          '.'
      );
      setEmailModalOpen(false);
    } catch (err: any) {
      feedback.error(err?.message || 'Failed to send email.');
    } finally {
      setSendingEmail(false);
    }
  };

  const clippers = users.filter((u) => !u.is_admin);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <PageHeader
          icon={Users}
          eyebrow="Admin · Team"
          title="Team & access"
          subtitle="Create clipper accounts, choose what they can see, and set how long access lasts."
        />
        <button
          type="button"
          onClick={() => {
            if (!emailCtaUrl && typeof window !== 'undefined') setEmailCtaUrl(window.location.origin);
            setEmailModalOpen(true);
          }}
          className={`${btnGhost} shrink-0 self-start sm:self-auto`}
        >
          <Mail className="h-3.5 w-3.5 text-tally" />
          Send Email
        </button>
      </div>

      {/* Create */}
      <div className={`${cardCls} space-y-4 p-5`}>
        <SectionTitle>New clipper account</SectionTitle>
        <form onSubmit={handleCreateClipper} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <input
              type="text" required minLength={3} value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="Username (e.g. john)" className={inputCls}
            />
            <input
              type="email" required value={newEmail}
              onChange={(e) => setNewEmail(e.target.value)}
              placeholder="Email" className={inputCls}
            />
            <input
              type="password" required minLength={6} value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Password (min 6 chars)" className={inputCls}
            />
          </div>

          <div className="space-y-2">
            <p className="text-[11px] font-bold uppercase tracking-wider text-faint">Access type</p>
            <div className="flex flex-wrap items-center gap-2">
              {(['standard', 'trial'] as AccessType[]).map((type) => (
                <button
                  key={type} type="button" onClick={() => setNewAccessType(type)}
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
                  value={newTrialHours} onChange={(e) => setNewTrialHours(Number(e.target.value))}
                  className={selectCls} aria-label="Trial length"
                >
                  <option value={24}>24 hours</option>
                  <option value={72}>72 hours</option>
                  <option value={168}>7 days</option>
                  <option value={336}>14 days</option>
                </select>
              )}
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-[11px] font-bold uppercase tracking-wider text-faint">Streamers</p>
            <div className="flex flex-wrap gap-2">
              {streamers.map((s) => {
                const checked = newStreamerIds.includes(s.id);
                return (
                  <button
                    key={s.id} type="button" onClick={() => toggleNewStreamer(s.id)}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
                      checked
                        ? 'border-tally bg-tally/20 text-white'
                        : 'border-line bg-panel2 text-dim hover:text-white'
                    }`}
                  >
                    {displayLabel(s)}
                  </button>
                );
              })}
            </div>
          </div>

          <button type="submit" disabled={creatingUser} className={btnPrimary}>
            <UserPlus className="h-4 w-4" />
            {creatingUser ? 'Creating…' : 'Create account'}
          </button>
        </form>
      </div>

      {/* Clipper value */}
      {usage && (
        <div className={`${cardCls} p-5`}>
          <SectionTitle
            right={
              <div className="flex items-center gap-1.5">
                {([7, 30, 90] as const).map((d) => (
                  <button
                    key={d} type="button" onClick={() => loadUsage(d)}
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-semibold ${
                      (usage.window_days ?? 30) === d
                        ? 'border-tally bg-tally/15 text-tally'
                        : 'border-line bg-ink text-dim'
                    }`}
                  >
                    {d}d
                  </button>
                ))}
              </div>
            }
          >
            <span className="inline-flex items-center gap-2">
              <BarChart3 className="h-3.5 w-3.5 text-tally" />
              Usage
            </span>
          </SectionTitle>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {[
              ['Downloads', usage.total_clips_downloaded],
              ['Active clippers', usage.active_clippers],
              ['Accounts', usage.rows.length],
            ].map(([label, value]) => (
              <div key={String(label)} className={`${insetCls} px-3 py-2`}>
                <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                <div className="text-base font-bold text-white">{value}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Streamer requests from clippers */}
      <SectionTitle
        right={
          <span className="text-[11px] text-faint">
            {streamerRequests.filter((r) => r.status === 'pending').length} pending
          </span>
        }
      >
        Streamer requests
      </SectionTitle>
      <div className={`${cardCls} space-y-3 p-5`}>
        <p className="text-xs leading-relaxed text-dim">
          Clippers can ask for a streamer that isn’t in the catalogue. Add the streamer under
          Streamers first, then mark the request resolved so the clipper can select them.
        </p>
        {streamerRequests.length === 0 ? (
          <p className="py-4 text-center text-xs text-faint">No streamer requests yet.</p>
        ) : (
          <div className="space-y-2">
            {streamerRequests.map((req) => (
              <div key={req.id} className={`${insetCls} space-y-2 p-3`}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-white">
                      {req.streamer_name}
                      {req.platform ? ` · ${req.platform}` : ''}
                    </p>
                    <p className="mt-0.5 text-[11px] text-faint">
                      Requested by {req.username || `user #${req.user_id}`} ·{' '}
                      {relativeTime(req.created_at)}
                    </p>
                    {req.channel_hint && (
                      <p className="mt-0.5 break-all text-[11px] text-dim">{req.channel_hint}</p>
                    )}
                    {req.note && <p className="mt-0.5 text-[11px] text-dim">{req.note}</p>}
                  </div>
                  <Badge
                    tone={
                      req.status === 'resolved'
                        ? 'ok'
                        : req.status === 'rejected'
                          ? 'danger'
                          : 'warn'
                    }
                  >
                    {req.status}
                  </Badge>
                </div>
                {req.admin_note && (
                  <p className="text-[11px] text-dim">Admin note: {req.admin_note}</p>
                )}
                {req.status === 'pending' && (
                  <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
                    <input
                      type="text"
                      value={requestNotes[req.id] ?? ''}
                      onChange={(e) =>
                        setRequestNotes((prev) => ({ ...prev, [req.id]: e.target.value }))
                      }
                      placeholder="Admin note (optional)"
                      className={`${inputCls} min-w-0 flex-1 !py-1.5 !text-xs`}
                    />
                    <button
                      type="button"
                      onClick={() => updateRequest(req, 'resolved')}
                      disabled={resolvingRequest === req.id}
                      className={`${btnGhost} !py-1.5 !text-xs`}
                    >
                      {resolvingRequest === req.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : null}
                      Mark resolved
                    </button>
                    <button
                      type="button"
                      onClick={() => updateRequest(req, 'rejected')}
                      disabled={resolvingRequest === req.id}
                      className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-40"
                    >
                      Reject
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* List */}
      <SectionTitle right={<span className="text-[11px] text-faint">{clippers.length} account(s)</span>}>
        Clipper accounts
      </SectionTitle>

      {loading ? (
        <div className="flex items-center gap-2 py-10 text-xs text-dim">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading…
        </div>
      ) : clippers.length === 0 ? (
        <div className={`${cardCls} px-5 py-10 text-center text-xs text-dim`}>
          No clipper accounts yet.
        </div>
      ) : (
        <div className="space-y-3">
          {clippers.map((u) => {
            const badge = accessBadge(u);
            const t = u.access_type || 'standard';
            const busy = savingUserId === u.id;
            return (
              <div key={u.id} className={`${cardCls} p-4`}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-white">{u.username}</span>
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                      {u.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="danger">Paused</Badge>}
                    </div>
                    <p className="mt-0.5 truncate text-xs text-dim">{u.email}</p>
                  </div>
                  <button type="button" onClick={() => openActivity(u)} className={btnGhost}>
                    <History className="h-3.5 w-3.5" /> Activity
                  </button>
                </div>

                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {[
                    [<LogIn key="i" className="h-3 w-3" />, 'Last visit', relativeTime(u.last_seen_at ?? u.last_login_at)],
                    [<Download key="d" className="h-3 w-3" />, 'Downloads', String(u.clips_downloaded ?? 0)],
                    [<Eye key="e" className="h-3 w-3" />, 'Viewed', String(u.clips_viewed ?? 0)],
                    [<Clock key="c" className="h-3 w-3" />, 'Added', relativeTime(u.created_at)],
                    [<MonitorSmartphone key="m" className="h-3 w-3" />, 'Devices', `${u.active_devices ?? 0} / 2`],
                  ].map(([icon, label, value], i) => (
                    <div key={i} className={`${insetCls} px-3 py-2`}>
                      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">
                        {icon} {label}
                      </div>
                      <div className="mt-0.5 truncate text-xs font-semibold text-white">{value}</div>
                    </div>
                  ))}
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <span className="mr-1 text-[11px] text-faint">Streamers:</span>
                  {streamers.map((s) => {
                    const hasAccess = u.streamer_ids.includes(s.id);
                    return (
                      <button
                        key={s.id} type="button" disabled={busy}
                        onClick={() => handleToggleUserStreamer(u, s.id)}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors disabled:opacity-40 ${
                          hasAccess
                            ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                            : 'border-line bg-panel2 text-faint hover:text-dim'
                        }`}
                      >
                        {hasAccess ? '✓ ' : '+ '}{displayLabel(s)}
                      </button>
                    );
                  })}
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
                  {t === 'trial' ? (
                    <>
                      <button type="button" disabled={busy} onClick={() => handleExtendTrial(u, 24)} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                        Extend 24h
                      </button>
                      <button type="button" disabled={busy} onClick={() => handleExtendTrial(u, 168)} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                        Extend 7 days
                      </button>
                      <button
                        type="button" disabled={busy} onClick={() => handleConvertToStandard(u)}
                        className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-40"
                      >
                        Convert to standard
                      </button>
                    </>
                  ) : (
                    <button type="button" disabled={busy} onClick={() => handleExtendTrial(u, 24)} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                      Start 24h trial
                    </button>
                  )}

                  <span className="flex-1" />

                  {(u.active_devices ?? 0) > 0 && (
                    <button type="button" disabled={busy} onClick={() => handleResetDevices(u)} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                      <MonitorSmartphone className="mr-1 h-3 w-3" /> Reset devices
                    </button>
                  )}
                  <button type="button" disabled={busy} onClick={() => { setPasswordFor(u); setPasswordDraft(''); }} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                    <Key className="mr-1 h-3 w-3" /> Password
                  </button>
                  <button type="button" disabled={busy} onClick={() => handleToggleUserActive(u)} className={`${btnGhost} !px-2.5 !py-1.5 !text-[11px]`}>
                    {u.is_active ? 'Pause' : 'Activate'}
                  </button>
                  <button
                    type="button" onClick={() => handleDeleteUser(u)}
                    className="rounded-lg border border-rose-500/25 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                    title="Remove clipper"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Password modal — replaces the browser prompt so it works on mobile */}
      <Modal
        open={!!passwordFor}
        onClose={() => setPasswordFor(null)}
        title={passwordFor ? `Reset password for ${passwordFor.username}` : 'Reset password'}
        description="At least 6 characters. They will sign in with this immediately."
      >
        <div className="space-y-3">
          <input
            type="password"
            value={passwordDraft}
            onChange={(e) => setPasswordDraft(e.target.value)}
            placeholder="New password"
            className={inputCls}
            autoFocus
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setPasswordFor(null)} className={btnGhost}>Cancel</button>
            <button type="button" onClick={submitPassword} disabled={savingUserId !== null} className={btnPrimary}>
              {savingUserId !== null ? <Loader2 className="h-4 w-4 animate-spin" /> : <Key className="h-4 w-4" />}
              Save password
            </button>
          </div>
        </div>
      </Modal>

      {/* Activity drawer */}
      <Modal
        open={!!activityFor}
        onClose={() => setActivityFor(null)}
        title={activityFor ? `${activityFor.username} · activity` : 'Activity'}
        description="The last 100 recorded actions. Click any clip event to open it in Review Station."
        width="max-w-3xl"
      >
        {activityLoading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-dim">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading activity…
          </div>
        ) : activityEvents.length === 0 ? (
          <p className="py-8 text-center text-xs text-faint">
            Nothing recorded yet. Logins and clip downloads will appear here.
          </p>
        ) : (() => {
          const isDownload = (a: string) => a.includes('download');
          const isView = (a: string) => a.includes('view');
          const isReview = (a: string) => a.includes('approve') || a.includes('reject');
          const isLogin = (a: string) => a.includes('login') || a.includes('logout');

          const counts = {
            all: activityEvents.length,
            download: activityEvents.filter((e) => isDownload(e.action)).length,
            view: activityEvents.filter((e) => isView(e.action)).length,
            review: activityEvents.filter((e) => isReview(e.action)).length,
            login: activityEvents.filter((e) => isLogin(e.action)).length,
          };

          const filtered = activityEvents.filter((e) => {
            if (activityFilter === 'download') return isDownload(e.action);
            if (activityFilter === 'view') return isView(e.action);
            if (activityFilter === 'review') return isReview(e.action);
            if (activityFilter === 'login') return isLogin(e.action);
            return true;
          });

          const tabs: { key: typeof activityFilter; label: string }[] = [
            { key: 'all', label: 'All' },
            { key: 'download', label: 'Downloads' },
            { key: 'view', label: 'Views' },
            { key: 'review', label: 'Reviews' },
            { key: 'login', label: 'Logins' },
          ];

          return (
            <div className="space-y-4">
              {/* Quick summary metrics */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {[
                  { label: 'Downloads', val: counts.download, icon: Download, tone: 'text-tally' },
                  { label: 'Views', val: counts.view, icon: Eye, tone: 'text-sky-400' },
                  { label: 'Reviews', val: counts.review, icon: BarChart3, tone: 'text-emerald-400' },
                  { label: 'Logins', val: counts.login, icon: LogIn, tone: 'text-amber-400' },
                ].map((m) => {
                  const Icon = m.icon;
                  return (
                    <div key={m.label} className="rounded-xl border border-line bg-ink px-3 py-2.5">
                      <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-faint">
                        <span>{m.label}</span>
                        <Icon className={`h-3.5 w-3.5 ${m.tone}`} />
                      </div>
                      <p className="mt-1 font-display text-lg font-bold text-white tabular-nums">{m.val}</p>
                    </div>
                  );
                })}
              </div>

              {/* Filter chips */}
              <div className="flex flex-wrap items-center gap-1.5">
                {tabs.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => setActivityFilter(t.key)}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold transition-colors ${
                      activityFilter === t.key
                        ? 'border-tally/50 bg-tally/15 text-white'
                        : 'border-line bg-panel2 text-dim hover:text-white'
                    }`}
                  >
                    {t.label} <span className="ml-1 text-[10px] tabular-nums text-faint">{counts[t.key]}</span>
                  </button>
                ))}
              </div>

              {filtered.length === 0 ? (
                <p className="py-6 text-center text-xs text-faint">No matching events in this filter.</p>
              ) : (
                <ol className="max-h-[55vh] space-y-2 overflow-y-auto pr-1">
                  {filtered.map((ev) => {
                    const clipIdNum =
                      ev.target_type === 'clip' && ev.target_id ? Number(ev.target_id) : null;
                    const clip = clipIdNum && Number.isFinite(clipIdNum) ? clipsById.get(clipIdNum) : undefined;
                    const canOpen = !!(clipIdNum && onOpenInReview);

                    const body = (
                      <div className="flex w-full items-center justify-between gap-3">
                        <div className="flex min-w-0 items-center gap-3">
                          {clip ? (
                            <div className="h-14 w-9 shrink-0 overflow-hidden rounded-lg border border-line bg-panel2">
                              <img
                                src={api.clipThumbnailUrl(clip.id, 120)}
                                alt=""
                                loading="lazy"
                                className="h-full w-full object-cover"
                              />
                            </div>
                          ) : null}
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <p className="text-xs font-bold text-white">{actionLabel(ev.action)}</p>
                              {clipIdNum && (
                                <span className="rounded bg-panel2 px-1.5 py-0.5 font-mono text-[9px] text-tally border border-line">
                                  Clip #{clipIdNum}
                                </span>
                              )}
                            </div>
                            {clip?.title && (
                              <p className="mt-0.5 line-clamp-1 text-[11px] text-slate-300" title={clip.title}>
                                {clip.title}
                              </p>
                            )}
                            <p className="mt-0.5 truncate font-mono text-[10px] text-faint">
                              {ev.target_type ? `${ev.target_type} #${ev.target_id}` : ev.action}
                              {ev.ip_address ? ` · ${ev.ip_address}` : ''}
                            </p>
                          </div>
                        </div>
                        <div className="shrink-0 text-right">
                          <span className="block text-[11px] text-dim" title={new Date(ev.created_at).toLocaleString()}>
                            {relativeTime(ev.created_at)}
                          </span>
                          {canOpen && (
                            <span className="mt-1 inline-block text-[10px] font-bold text-tally">
                              Open in Review →
                            </span>
                          )}
                        </div>
                      </div>
                    );

                    return (
                      <li key={ev.id}>
                        {canOpen ? (
                          <button
                            type="button"
                            onClick={() => {
                              setActivityFor(null);
                              onOpenInReview!(clipIdNum!);
                            }}
                            className="w-full rounded-xl border border-line bg-ink px-3 py-2.5 text-left transition-colors hover:border-tally/50 hover:bg-panel2/80"
                          >
                            {body}
                          </button>
                        ) : (
                          <div className="rounded-xl border border-line bg-ink px-3 py-2.5">
                            {body}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          );
        })()}
      </Modal>

      {/* Send custom email modal */}
      <Modal
        open={emailModalOpen}
        onClose={() => setEmailModalOpen(false)}
        title="Send email to clippers"
        description="Send a clean branded email to one clipper or all active clippers."
        width="max-w-xl"
      >
        <form onSubmit={handleSendEmail} className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-faint">Presets:</span>
            <button type="button" onClick={() => applyEmailPreset('clips')} className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-dim hover:text-white">
              Clips are active
            </button>
            <button type="button" onClick={() => applyEmailPreset('trial')} className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-dim hover:text-white">
              Trial check-in
            </button>
            <button type="button" onClick={() => applyEmailPreset('update')} className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-dim hover:text-white">
              Blank update
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <select
              value={emailTarget}
              onChange={(e) => setEmailTarget(e.target.value as 'all' | 'single')}
              className={selectCls}
            >
              <option value="all">All active clippers ({clippers.filter((c) => c.is_active).length})</option>
              <option value="single">One specific clipper</option>
            </select>
            {emailTarget === 'single' ? (
              <select
                value={emailUserId}
                onChange={(e) => setEmailUserId(e.target.value)}
                required
                className={selectCls}
              >
                <option value="">Choose clipper…</option>
                {clippers.map((c) => (
                  <option key={c.id} value={String(c.id)}>
                    {c.username} ({c.email})
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={emailBadge}
                onChange={(e) => setEmailBadge(e.target.value)}
                placeholder="Badge (e.g. NEW CLIPS)"
                maxLength={24}
                className={inputCls}
              />
            )}
          </div>

          <input
            type="text"
            required
            value={emailSubject}
            onChange={(e) => setEmailSubject(e.target.value)}
            placeholder="Subject line"
            maxLength={160}
            className={inputCls}
          />

          <textarea
            required
            rows={5}
            value={emailMessage}
            onChange={(e) => setEmailMessage(e.target.value)}
            placeholder="Write your message here…"
            maxLength={4000}
            className={`${inputCls} resize-y`}
          />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              type="text"
              value={emailCtaLabel}
              onChange={(e) => setEmailCtaLabel(e.target.value)}
              placeholder="Button text (optional)"
              maxLength={48}
              className={inputCls}
            />
            <input
              type="url"
              value={emailCtaUrl}
              onChange={(e) => setEmailCtaUrl(e.target.value)}
              placeholder="Button link (https://…)"
              maxLength={512}
              className={inputCls}
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button type="button" onClick={() => setEmailModalOpen(false)} className={btnGhost}>
              Cancel
            </button>
            <button type="submit" disabled={sendingEmail} className={btnPrimary}>
              {sendingEmail ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              {sendingEmail ? 'Sending…' : 'Send email'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
