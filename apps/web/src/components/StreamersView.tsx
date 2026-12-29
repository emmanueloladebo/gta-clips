import React, { useEffect, useMemo, useState } from 'react';
import { useFeedback } from '../feedback';
import {
  Plus, Radio, Users, RefreshCw, Trash2, CheckCircle2, AlertCircle, Shield, ExternalLink,
  Flame, Edit3, Search, Repeat, Send, Loader2, UserPlus,
} from 'lucide-react';
import { api } from '../api';
import {
  Streamer, ClipLayout, CLIP_LAYOUT_OPTIONS, clipLayoutAspect, clipLayoutLabel,
  StreamerCatalogResponse, StreamerRequest, CatalogCreator,
} from '../types';
import {
  PageHeader,
  btnPrimary,
  btnGhost,
  btnQuiet,
  iconBtnCls,
  cardCls,
  cardHoverCls,
  insetCls,
  Badge,
  Toggle,
  Modal,
  inputCls,
  selectCls,
  labelCls,
  platformTone,
} from '../ui';

type StreamerPlatform = 'twitch' | 'tiktok' | 'youtube';

const defaultLayoutFor = (platform: StreamerPlatform): ClipLayout =>
  platform === 'twitch' || platform === 'youtube' ? 'switch_default' : 'square';

const CONTENT_FOCUS_PRESETS = [
  { label: 'Relationships & Dating', value: 'love, relationships and dating advice' },
  { label: 'Comedy & Cruise', value: 'comedy, cruise, banter and funny reactions' },
  { label: 'Gist & Drama', value: 'gist, drama, hot takes and arguments' },
  { label: 'Battles & Co-Host', value: 'battles, co-host banter, trash talk and wild reactions' },
  { label: 'Lifestyle & IRL', value: 'lifestyle, IRL hangouts, everyday stories and vlogs' },
  { label: 'Gaming & RP', value: 'gaming, GTA RP, funny moments and hype reactions' },
  { label: 'News & Debates', value: 'news, pop culture, politics and heated debates' },
  { label: 'Music & Vibes', value: 'music, freestyles, studio sessions and vibes' },
];

const channelInputLabel = (platform: StreamerPlatform): string =>
  platform === 'tiktok'
    ? 'TikTok Username or Link'
    : platform === 'youtube'
      ? 'YouTube Handle, Channel ID, or Link'
      : 'Twitch Username';

const channelInputPlaceholder = (platform: StreamerPlatform): string =>
  platform === 'tiktok'
    ? 'e.g. enzo or https://www.tiktok.com/@enzo/live'
    : platform === 'youtube'
      ? 'e.g. @enzo or https://www.youtube.com/@enzo'
      : 'e.g. enzo';

const channelUrlPlaceholder = (platform: StreamerPlatform): string =>
  platform === 'youtube'
    ? 'e.g. https://www.youtube.com/@enzo/live'
    : platform === 'tiktok'
      ? 'e.g. https://www.tiktok.com/@enzo'
      : 'e.g. https://twitch.tv/enzo';

const channelHandleLabel = (s: Streamer): string => {
  if (s.platform === 'youtube') {
    if (s.channel_id.startsWith('@') || s.channel_id.startsWith('UC')) return s.channel_id;
    return `@${s.channel_id}`;
  }
  return `@${s.channel_id}`;
};

const formatDurationShort = (iso?: string | null): string | null => {
  if (!iso) return null;
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 0) return '0m';
  const mins = Math.floor(ms / 60000);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${hrs}h ${rem}m` : `${hrs}h`;
};

const buildLiveRateLine = (s: Streamer): string => {
  const liveFor = formatDurationShort(s.active_session_started_at);
  const clipsMade = s.session_clips_count ?? 0;
  const lastClipAgo = formatDurationShort(s.last_clip_at);
  const parts: string[] = [];
  if (liveFor) parts.push(`Live for ${liveFor}`);
  parts.push(`${clipsMade} ${clipsMade === 1 ? 'clip' : 'clips'} made`);
  if (lastClipAgo) {
    parts.push(`Last clip ${lastClipAgo} ago`);
  } else {
    parts.push('Waiting for first clip');
  }
  return parts.join(' · ');
};

interface StreamersViewProps {
  streamers: Streamer[];
  onAddStreamer: (data: any) => Promise<void>;
  onCheckLive: (id: number) => Promise<void>;
  onToggleRecording?: (id: number) => Promise<void>;
  onInstantCapture?: (id: number) => Promise<void>;
  onDeleteStreamer: (id: number) => Promise<void>;
  onUpdatePermission: (id: number, data: any) => Promise<void>;
  onUpdateStreamer?: (id: number, data: Partial<Streamer>) => Promise<void>;
  onRefresh?: () => Promise<void>;
  /** Clippers get a read-only view: their streamers, live status, nothing they can break. */
  isAdmin?: boolean;
  isTrial?: boolean;
}

const creatorKeyOf = (name: string): string =>
  (name || '').toLowerCase().replace(/[^a-z0-9]+/g, '');

const fmtResetDate = (iso: string | null): string => {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isFinite(d.getTime())
    ? d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
    : '';
};

export const StreamersView: React.FC<StreamersViewProps> = ({
  streamers,
  onAddStreamer,
  onCheckLive,
  onToggleRecording,
  onInstantCapture,
  onDeleteStreamer,
  onUpdatePermission,
  onUpdateStreamer,
  onRefresh,
  isAdmin = true,
  isTrial = false,
}) => {
  const feedback = useFeedback();
  const [showAddModal, setShowAddModal] = useState(false);
  const [selectedStreamerForPerm, setSelectedStreamerForPerm] = useState<Streamer | null>(null);
  const [editingStreamer, setEditingStreamer] = useState<Streamer | null>(null);
  const [checkingId, setCheckingId] = useState<number | null>(null);
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [capturingId, setCapturingId] = useState<number | null>(null);

  // Form states for adding streamer
  const [platform, setPlatform] = useState<StreamerPlatform>('tiktok');
  const [channelId, setChannelId] = useState('');
  const [channelUrl, setChannelUrl] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [clipLayout, setClipLayout] = useState<ClipLayout>('square');
  const [contentFocus, setContentFocus] = useState('');
  const [gender, setGender] = useState<'auto' | 'male' | 'female'>('auto');
  const [permissionStatus, setPermissionStatus] = useState<'granted' | 'pending'>('pending');
  const [notes, setNotes] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Form states for editing streamer
  const [editDisplayName, setEditDisplayName] = useState('');
  const [editChannelId, setEditChannelId] = useState('');
  const [editPlatform, setEditPlatform] = useState<StreamerPlatform>('twitch');
  const [editChannelUrl, setEditChannelUrl] = useState('');
  const [editClipLayout, setEditClipLayout] = useState<ClipLayout>('square');
  const [editContentFocus, setEditContentFocus] = useState('');
  const [editGender, setEditGender] = useState<'auto' | 'male' | 'female'>('auto');
  const [isUpdating, setIsUpdating] = useState(false);

  // Clipper catalogue, replacement quota, and unlisted-streamer requests.
  const [catalog, setCatalog] = useState<StreamerCatalogResponse | null>(null);
  const [catalogQuery, setCatalogQuery] = useState('');
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogBusy, setCatalogBusy] = useState<string | null>(null);
  const [replacingTarget, setReplacingTarget] = useState<CatalogCreator | null>(null);
  const [requests, setRequests] = useState<StreamerRequest[]>([]);
  const [requestName, setRequestName] = useState('');
  const [requestPlatform, setRequestPlatform] = useState('');
  const [requestHint, setRequestHint] = useState('');
  const [requestNote, setRequestNote] = useState('');
  const [requestBusy, setRequestBusy] = useState(false);
  const trialLocked = catalog?.trial_locked ?? isTrial;

  const loadCatalog = async (query: string) => {
    setCatalogLoading(true);
    try {
      setCatalog(await api.getStreamerCatalog(query));
    } catch (err: any) {
      feedback.error(err?.message || 'Could not load the streamer catalogue');
    } finally {
      setCatalogLoading(false);
    }
  };

  const loadRequests = async () => {
    try {
      setRequests(await api.getMyStreamerRequests());
    } catch {
      /* expired or transient: the catalogue still works */
    }
  };

  useEffect(() => {
    if (isAdmin) return;
    const timer = window.setTimeout(() => {
      loadCatalog(catalogQuery);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [isAdmin, catalogQuery]);

  useEffect(() => {
    if (isAdmin) return;
    loadRequests();
  }, [isAdmin]);

  const selectedCreators = useMemo(() => {
    const groups = new Map<string, { key: string; name: string; ids: number[]; platforms: string[] }>();
    streamers.forEach((s) => {
      const key = creatorKeyOf(s.display_name) || `streamer${s.id}`;
      const group = groups.get(key) || { key, name: s.display_name, ids: [], platforms: [] };
      if (!group.ids.includes(s.id)) group.ids.push(s.id);
      if (s.platform && !group.platforms.includes(s.platform)) group.platforms.push(s.platform);
      groups.set(key, group);
    });
    return Array.from(groups.values());
  }, [streamers]);

  const refreshCatalogAndWorkspace = async (query = catalogQuery) => {
    await loadCatalog(query);
    if (onRefresh) await onRefresh();
  };

  const handleSelectCreator = async (creator: CatalogCreator) => {
    const targetId = creator.streamer_ids[0];
    if (!targetId) return;
    setCatalogBusy(creator.creator_key);
    try {
      await api.selectCatalogStreamer(targetId);
      feedback.success(`${creator.display_name} is now on your plan.`);
      await refreshCatalogAndWorkspace();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not select that streamer');
    } finally {
      setCatalogBusy(null);
    }
  };

  const handleReplaceCreator = async (oldStreamerId: number) => {
    if (!replacingTarget || trialLocked) return;
    const targetId = replacingTarget.streamer_ids[0];
    if (!targetId) return;
    setCatalogBusy(replacingTarget.creator_key);
    try {
      await api.replaceCatalogStreamer(oldStreamerId, targetId);
      feedback.success(`${replacingTarget.display_name} replaced your old streamer.`);
      setReplacingTarget(null);
      await refreshCatalogAndWorkspace();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not replace that streamer');
    } finally {
      setCatalogBusy(null);
    }
  };

  const handleRequestSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!requestName.trim()) return;
    setRequestBusy(true);
    try {
      const created = await api.createStreamerRequest({
        streamer_name: requestName.trim(),
        platform: requestPlatform || undefined,
        channel_hint: requestHint.trim() || undefined,
        note: requestNote.trim() || undefined,
      });
      setRequests((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
      setRequestName('');
      setRequestPlatform('');
      setRequestHint('');
      setRequestNote('');
      feedback.success('Request sent to the admin. Once they add the streamer, search for them here.');
    } catch (err: any) {
      feedback.error(err?.message || 'Could not send the streamer request');
    } finally {
      setRequestBusy(false);
    }
  };

  const buildChannelUrl = (p: StreamerPlatform, id: string) => {
    const raw = id.trim();
    if (p === 'tiktok') return `https://www.tiktok.com/@${raw.replace(/^@/, '')}`;
    if (p === 'youtube') {
      if (/^https?:\/\//i.test(raw)) return raw;
      if (raw.startsWith('@')) return `https://www.youtube.com/${raw}`;
      if (/^UC[\w-]{20,}$/i.test(raw)) return `https://www.youtube.com/channel/${raw}`;
      return `https://www.youtube.com/@${raw}`;
    }
    return `https://twitch.tv/${raw}`;
  };

  const openEditModal = (s: Streamer) => {
    setEditingStreamer(s);
    setEditDisplayName(s.display_name);
    setEditChannelId(s.channel_id);
    setEditPlatform((s.platform as StreamerPlatform) || 'twitch');
    setEditChannelUrl(s.channel_url || '');
    setEditClipLayout((s.clip_layout as ClipLayout) || defaultLayoutFor(s.platform as StreamerPlatform));
    setEditContentFocus(s.content_focus || '');
    setEditGender(((s.gender as 'auto' | 'male' | 'female') || 'auto'));
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingStreamer || !onUpdateStreamer) return;
    if (!editDisplayName.trim() || !editChannelId.trim()) return;
    setIsUpdating(true);
    try {
      const computedUrl = editChannelUrl.trim() || buildChannelUrl(editPlatform, editChannelId.trim());
      await onUpdateStreamer(editingStreamer.id, {
        display_name: editDisplayName.trim(),
        channel_id: editChannelId.trim(),
        platform: editPlatform,
        channel_url: computedUrl,
        clip_layout: editClipLayout,
        content_focus: editContentFocus.trim(),
        gender: editGender,
      });
      setEditingStreamer(null);
    } catch (err: any) {
      feedback.error(err.message || 'Failed to update streamer details');
    } finally {
      setIsUpdating(false);
    }
  };

  const handleAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!channelId || !displayName) return;
    setIsSubmitting(true);
    try {
      const computedUrl = channelUrl || buildChannelUrl(platform, channelId);
      await onAddStreamer({
        platform,
        channel_id: channelId.trim(),
        channel_url: computedUrl,
        display_name: displayName,
        clip_layout: clipLayout,
        content_focus: contentFocus.trim(),
        gender,
        is_monitored: true,
        permission: {
          permission_status: permissionStatus,
          notes: notes || 'Direct streamer consent',
          authorized_by: 'Owner added in dashboard',
        },
      });
      setShowAddModal(false);
      setChannelId('');
      setChannelUrl('');
      setDisplayName('');
      setContentFocus('');
      setGender('auto');
      setNotes('');
    } catch (err: any) {
      feedback.error(err.message || 'Failed to add streamer');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCheck = async (id: number) => {
    setCheckingId(id);
    try {
      await onCheckLive(id);
    } finally {
      setCheckingId(null);
    }
  };

  const handleToggleRecord = async (id: number) => {
    if (!onToggleRecording) return;
    setTogglingId(id);
    try {
      await onToggleRecording(id);
    } catch (err: any) {
      feedback.error(err.message || 'Failed to toggle recording');
    } finally {
      setTogglingId(null);
    }
  };

  const handleInstantCapture = async (id: number) => {
    if (!onInstantCapture) return;
    setCapturingId(id);
    try {
      await onInstantCapture(id);
      feedback.success('Capture started — a 60-second slice is recording in the background. It will score and appear in Review shortly.');
    } catch (err: any) {
      feedback.error(err.message || 'Capture slice failed');
    } finally {
      setCapturingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Users}
        eyebrow={isAdmin ? 'Monitored Channels' : 'Your Channels'}
        title={isAdmin ? 'Streamer Allowlist' : 'Your Streamers'}
        subtitle={
          isAdmin
            ? 'Monitor authorized TikTok, Twitch and YouTube channels for live streams.'
            : 'The channels you have access to. Live status and clip availability update automatically.'
        }
        actions={
          isAdmin ? (
            <button onClick={() => setShowAddModal(true)} className={btnPrimary}>
              <Plus className="w-4 h-4" />
              Add Streamer
            </button>
          ) : undefined
        }
      />

      {!isAdmin && (
        <>
          <div className={`${cardCls} space-y-4 p-5`}>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
              <div>
                <h2 className="font-display text-base font-bold text-white">Streamer catalogue</h2>
                <p className="mt-1 max-w-xl text-xs leading-relaxed text-dim">
                  Pick from streamers added by the admin. A creator with the same name on TikTok
                  and Twitch counts as one slot.
                </p>
              </div>
              {catalog && (
                <div className="flex shrink-0 flex-wrap gap-2 text-center">
                  <div className={`${insetCls} px-3 py-1.5`}>
                    <div className="text-[9px] uppercase tracking-wide text-faint">Creators used</div>
                    <div className="text-sm font-bold tabular-nums text-white">
                      {catalog.allowance.used} / {catalog.allowance.total || '∞'}
                    </div>
                  </div>
                  <div className={`${insetCls} px-3 py-1.5`}>
                    <div className="text-[9px] uppercase tracking-wide text-faint">
                      {trialLocked ? 'Streamer lock' : 'Replacements left'}
                    </div>
                    <div className="text-sm font-bold tabular-nums text-white">
                      {trialLocked ? 'Trial' : `${catalog.replacement.remaining} / ${catalog.replacement.limit}`}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {trialLocked ? (
              <p className="text-[11px] leading-relaxed text-dim">
                Your trial stays on the first streamer you pick. You cannot switch streamers until you
                choose a paid plan.
              </p>
            ) : (
              catalog?.replacement.period_end && (
                <p className="text-[11px] text-faint">
                  Replacements reset{' '}
                  {catalog.replacement.period === 'subscription' ? 'when your billing period renews' : 'monthly'}{' '}
                  on {fmtResetDate(catalog.replacement.period_end)}.
                </p>
              )
            )}

            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
              <input
                id="streamer-catalog-search"
                type="text"
                value={catalogQuery}
                onChange={(e) => setCatalogQuery(e.target.value)}
                placeholder="Search admin-added streamers by name or handle"
                className={`${inputCls} pl-9`}
              />
            </div>

            {catalogLoading && !catalog ? (
              <div className="flex items-center gap-2 py-6 text-xs text-dim">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading the catalogue…
              </div>
            ) : catalog && catalog.creators.length > 0 ? (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {catalog.creators.map((creator) => {
                  const atLimit =
                    catalog.allowance.total > 0 && catalog.allowance.remaining <= 0;
                  const busy = catalogBusy === creator.creator_key;
                  const canReplace =
                    trialLocked ? !atLimit : !atLimit || catalog.replacement.remaining > 0;
                  return (
                    <div key={creator.creator_key} className={`${insetCls} space-y-3 p-3.5`}>
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-semibold text-white">
                            {creator.display_name}
                          </p>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5">
                            {creator.platforms.map((p) => (
                              <Badge key={p} tone={platformTone(p).tone}>
                                {platformTone(p).label}
                              </Badge>
                            ))}
                            {creator.is_live && (
                              <Badge tone="ok" dot="bg-emerald-400 animate-pulse">
                                Live
                              </Badge>
                            )}
                          </div>
                        </div>
                        {creator.selected && <Badge tone="ok">On your plan</Badge>}
                      </div>

                      <div className="space-y-1">
                        {creator.channels.map((ch) => (
                          <a
                            key={ch.id}
                            href={ch.channel_url}
                            target="_blank"
                            rel="noreferrer"
                            className="flex items-center gap-1.5 text-[11px] text-dim hover:text-tally transition-colors"
                          >
                            <span>{platformTone(ch.platform).label}</span>
                            <span className="truncate">@{ch.channel_id}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        ))}
                      </div>

                      {!creator.selected && (
                        <button
                          type="button"
                          onClick={() =>
                            atLimit
                              ? trialLocked
                                ? undefined
                                : setReplacingTarget(creator)
                              : handleSelectCreator(creator)
                          }
                          disabled={busy || !canReplace}
                          className={`${atLimit ? btnGhost : btnPrimary} w-full !py-2 !text-xs`}
                        >
                          {busy ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : atLimit ? (
                            <Repeat className="h-3.5 w-3.5" />
                          ) : (
                            <UserPlus className="h-3.5 w-3.5" />
                          )}
                          {atLimit
                            ? trialLocked
                              ? 'Locked on free trial'
                              : canReplace
                                ? 'Replace a streamer'
                                : 'No replacements left'
                            : 'Select streamer'}
                        </button>
                      )}
                      {creator.selected &&
                        creator.selected_streamer_ids.length < creator.streamer_ids.length && (
                          <button
                            type="button"
                            onClick={() => handleSelectCreator(creator)}
                            disabled={busy}
                            className={`${btnGhost} w-full !py-2 !text-xs`}
                          >
                            {busy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3.5 w-3.5" />
                            )}
                            Add new channels for this creator
                          </button>
                        )}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className={`${insetCls} px-4 py-6 text-center text-xs leading-relaxed text-dim`}>
                {catalogQuery.trim()
                  ? `No admin-added streamer matches “${catalogQuery.trim()}”.`
                  : 'No streamers have been added to the catalogue yet.'}{' '}
                Contact the admin to add them, then search again here.
              </div>
            )}
          </div>

          <div className={`${cardCls} space-y-4 p-5`}>
            <div>
              <h2 className="font-display text-base font-bold text-white">
                Can’t find your streamer?
              </h2>
              <p className="mt-1 max-w-2xl text-xs leading-relaxed text-dim">
                Only streamers added by the admin appear in the catalogue. Send a request with the
                name and platform. Once the admin adds them, search above and select them.
              </p>
            </div>
            <form onSubmit={handleRequestSubmit} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="text"
                required
                value={requestName}
                onChange={(e) => setRequestName(e.target.value)}
                placeholder="Streamer name"
                className={inputCls}
                aria-label="Streamer name"
              />
              <select
                value={requestPlatform}
                onChange={(e) => setRequestPlatform(e.target.value)}
                className={`${selectCls} w-full`}
                aria-label="Platform"
              >
                <option value="">Platform (optional)</option>
                <option value="tiktok">TikTok</option>
                <option value="twitch">Twitch</option>
                <option value="youtube">YouTube</option>
              </select>
              <input
                type="text"
                value={requestHint}
                onChange={(e) => setRequestHint(e.target.value)}
                placeholder="Username, handle or channel link (optional)"
                className={`${inputCls} sm:col-span-2`}
                aria-label="Channel hint"
              />
              <input
                type="text"
                value={requestNote}
                onChange={(e) => setRequestNote(e.target.value)}
                placeholder="Anything else the admin should know (optional)"
                className={`${inputCls} sm:col-span-2`}
                aria-label="Note"
              />
              <div className="flex justify-end sm:col-span-2">
                <button
                  type="submit"
                  disabled={requestBusy || !requestName.trim()}
                  className={btnPrimary}
                >
                  {requestBusy ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Send className="h-4 w-4" />
                  )}
                  Send request to admin
                </button>
              </div>
            </form>

            {requests.length > 0 && (
              <div className="space-y-2 border-t border-line pt-3">
                <p className="text-[11px] font-bold uppercase tracking-wider text-faint">
                  Your requests
                </p>
                {requests.map((r) => (
                  <div
                    key={r.id}
                    className={`${insetCls} flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs`}
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-white">{r.streamer_name}</span>
                      <span className="text-faint"> · {r.platform || 'platform not set'}</span>
                      {r.admin_note && (
                        <p className="mt-0.5 text-[11px] text-dim">Admin: {r.admin_note}</p>
                      )}
                    </div>
                    <Badge
                      tone={
                        r.status === 'resolved'
                          ? 'ok'
                          : r.status === 'rejected'
                            ? 'danger'
                            : 'warn'
                      }
                    >
                      {r.status}
                    </Badge>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {/* Virality Modulation Info Banner */}
      <div className={`${cardCls} p-4 flex items-start gap-3 text-xs`}>
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-amber-500/25 bg-amber-500/10">
          <Flame className="w-5 h-5 text-amber-400" />
        </span>
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2 font-bold text-white">
            <span>Smart Virality Detection Active</span>
            <Badge tone="warn">Min Viral Score: 70/100</Badge>
          </div>
          <p className="text-dim">
            Our AI continuously finds the best talking moments — funny banter, insightful takeaways, emotional beats, relatable conversations, and surprising reactions — and turns them into ready-to-post clips.
          </p>
        </div>
      </div>

      {/* Streamers Table / Card Grid */}
      {streamers.length === 0 && (
        <div className={`${cardCls} px-5 py-10 text-center text-xs leading-relaxed text-dim`}>
          {isAdmin
            ? 'No streamers yet. Add the first channel to start monitoring.'
            : 'You haven’t picked a streamer yet. Search the catalogue above and select one.'}
        </div>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {streamers.map((s) => {
          const perm = s.permissions?.[0];
          const isGranted = perm?.permission_status === 'granted';
          const isLive = s.live_status === 'live';

          return (
            <div key={s.id} className={`${cardCls} ${cardHoverCls} p-5 space-y-4 relative`}>
              {/* Header: Platform & Live badge */}
              <div className="flex items-center justify-between">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={platformTone(s.platform).tone}>{platformTone(s.platform).label}</Badge>
                  <Badge tone="neutral">{clipLayoutLabel(s.clip_layout)}</Badge>
                </div>
                <Badge
                  tone={isLive ? 'ok' : 'neutral'}
                  dot={isLive ? 'bg-emerald-400 animate-pulse' : 'bg-faint'}
                >
                  {isLive ? 'Live Now' : 'Offline'}
                </Badge>
              </div>

              {/* Streamer Name & Channel Link */}
              <div>
                <h3 className="font-display font-bold text-white text-base">{s.display_name}</h3>
                <a
                  href={s.channel_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-dim hover:text-tally flex items-center gap-1 mt-0.5 transition-colors"
                >
                  <span>{channelHandleLabel(s)}</span>
                  <ExternalLink className="w-3 h-3" />
                </a>
              </div>

              {/* Live Info if live */}
              {isLive && (
                <div className={`${insetCls} p-2.5 text-xs space-y-1`}>
                  <p className="font-medium text-white line-clamp-1">{s.stream_title || 'Live now'}</p>
                  <p className="text-[11px] text-emerald-300 font-semibold">
                    {s.viewer_count === 0
                      ? 'Viewer count unavailable'
                      : `${s.viewer_count.toLocaleString()} viewers`}
                    {' '}&bull; Recording active
                  </p>
                  <p className="text-[11px] text-dim">{buildLiveRateLine(s)}</p>
                </div>
              )}
              {!isLive && s.last_clip_at && (
                <p className="text-[11px] text-faint">
                  Last clip {formatDurationShort(s.last_clip_at)} ago
                </p>
              )}

              {/* Creator Permission Status Box */}
              <div className={`${insetCls} p-3 flex items-center justify-between text-xs`}>
                <div className="flex items-center gap-2">
                  <Shield className="w-3.5 h-3.5 text-dim" />
                  <span className="text-dim">Permission:</span>
                </div>
                <button
                  onClick={() => isAdmin && setSelectedStreamerForPerm(s)}
                  disabled={!isAdmin}
                  className={isAdmin ? 'cursor-pointer hover:opacity-90 transition-opacity' : 'cursor-default'}
                >
                  <Badge tone={isGranted ? 'ok' : 'warn'}>
                    {isGranted ? 'Granted' : 'Pending Consent'}
                  </Badge>
                </button>
              </div>

              {/* Auto-Record Toggle */}
              <div className={`${insetCls} p-3 flex items-center justify-between text-xs`}>
                <div className="flex items-center gap-2">
                  <div className={`w-2 h-2 rounded-full ${s.is_monitored ? 'bg-emerald-400 animate-pulse' : 'bg-faint'}`} />
                  <span className="text-white font-medium">Auto-Record:</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] font-bold text-dim">
                    {togglingId === s.id ? 'Updating...' : s.is_monitored ? 'RECORDING ON' : 'PAUSED (OFF)'}
                  </span>
                  {isAdmin ? (
                    <Toggle
                      checked={s.is_monitored}
                      onChange={() => handleToggleRecord(s.id)}
                      disabled={togglingId === s.id}
                      label="Toggle auto-record"
                    />
                  ) : (
                    <span className={`h-2 w-2 rounded-full ${s.is_monitored ? 'bg-emerald-400' : 'bg-faint'}`} />
                  )}
                </div>
              </div>

              {!isAdmin && (
                <button
                  type="button"
                  onClick={() => {
                    const input = document.getElementById(
                      'streamer-catalog-search'
                    ) as HTMLInputElement | null;
                    input?.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    input?.focus();
                  }}
                  className={`${btnGhost} w-full !py-2 !text-xs`}
                >
                  <Repeat className="h-3.5 w-3.5" />
                  Change streamer
                </button>
              )}

              {/* Actions Footer (admin only) */}
              {isAdmin && (
              <div className="flex items-center justify-between pt-2 border-t border-line gap-2">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleCheck(s.id)}
                    disabled={checkingId === s.id}
                    className={btnGhost}
                  >
                    <RefreshCw className={`w-3 h-3 ${checkingId === s.id ? 'animate-spin' : ''}`} />
                    Check Live
                  </button>

                  {isLive && onInstantCapture && (
                    <button
                      onClick={() => handleInstantCapture(s.id)}
                      disabled={capturingId === s.id}
                      className="inline-flex items-center gap-1.5 text-xs font-bold text-tally hover:text-white px-3.5 py-2.5 rounded-xl bg-tally/10 hover:bg-tally/20 border border-tally/30 transition-colors disabled:opacity-40"
                      title="Test live capture: records a 60-second slice, transcribes, tests viral filter, and generates vertical clip"
                    >
                      <Radio className={`w-3 h-3 ${capturingId === s.id ? 'animate-pulse' : ''}`} />
                      {capturingId === s.id ? 'Capturing 60s...' : 'Capture 60s Slice'}
                    </button>
                  )}
                </div>

                <div className="flex items-center gap-1">
                  <button
                    onClick={() => openEditModal(s)}
                    className={iconBtnCls}
                    title="Edit streamer display name and channel details"
                  >
                    <Edit3 className="w-4 h-4" />
                  </button>
                  <button
                    onClick={async () => {
                      const ok = await feedback.confirm({
                        title: `Remove ${s.display_name}?`,
                        message: 'They stop being monitored. Existing clips are kept.',
                        confirmLabel: 'Remove',
                        danger: true,
                      });
                      if (ok) onDeleteStreamer(s.id);
                    }}
                    className="inline-flex items-center justify-center h-8 w-8 rounded-lg text-faint hover:text-rose-300 hover:bg-rose-500/10 transition-colors"
                    title="Remove streamer"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Replace streamer modal (clipper) */}
      <Modal
        open={!!replacingTarget}
        onClose={() => setReplacingTarget(null)}
        title={`Replace a streamer with ${replacingTarget?.display_name ?? ''}`}
        description="Choosing who to replace removes their access immediately and uses one replacement."
      >
        <div className="space-y-3">
          {selectedCreators.length === 0 ? (
            <p className="text-xs text-dim">
              You don’t have a streamer to replace yet. Select this streamer directly instead.
            </p>
          ) : (
            selectedCreators.map((creator) => (
              <button
                key={creator.key}
                type="button"
                onClick={() => handleReplaceCreator(creator.ids[0])}
                disabled={catalogBusy !== null || (catalog?.replacement.remaining ?? 0) <= 0}
                className={`${insetCls} flex w-full items-center justify-between gap-3 px-3 py-2.5 text-left transition-colors hover:border-lineS disabled:cursor-not-allowed disabled:opacity-40`}
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-white">{creator.name}</p>
                  <p className="text-[11px] text-faint">
                    {creator.platforms.map((p) => platformTone(p).label).join(' · ') || 'Channel'}
                  </p>
                </div>
                {catalogBusy ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-dim" />
                ) : (
                  <Repeat className="h-4 w-4 shrink-0 text-tally" />
                )}
              </button>
            ))
          )}
          {catalog?.replacement && (
            <p className="text-[11px] text-faint">
              {catalog.replacement.remaining} of {catalog.replacement.limit} replacement(s) left
              {catalog.replacement.period_end
                ? ` · resets ${fmtResetDate(catalog.replacement.period_end)}`
                : ''}
              .
            </p>
          )}
          <button
            type="button"
            onClick={() => setReplacingTarget(null)}
            className={`${btnQuiet} w-full`}
          >
            Cancel
          </button>
        </div>
      </Modal>

      {/* Add Streamer Modal */}
      <Modal
        open={showAddModal}
        onClose={() => setShowAddModal(false)}
        title="Add Monitored Streamer"
        description="Only add streamers you have permission to clip according to your platform policy."
      >
        <form onSubmit={handleAddSubmit} className="space-y-4">
          <div>
            <label className={labelCls}>Platform</label>
            <select
              value={platform}
              onChange={(e: any) => {
                const next = e.target.value as StreamerPlatform;
                setPlatform(next);
                // Twitch and YouTube air in landscape, so the straight cut is the default.
                setClipLayout(defaultLayoutFor(next));
              }}
              className={`${selectCls} w-full`}
            >
              <option value="tiktok">TikTok</option>
              <option value="twitch">Twitch (IRL)</option>
              <option value="youtube">YouTube</option>
            </select>
          </div>

          <div>
            <label className={labelCls}>{channelInputLabel(platform)}</label>
            <input
              type="text"
              required
              placeholder={channelInputPlaceholder(platform)}
              value={channelId}
              onChange={(e) => setChannelId(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>Display Name</label>
            <input
              type="text"
              required
              placeholder="e.g. Enzo"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>Clip Layout</label>
            <select
              value={clipLayout}
              onChange={(e: any) => setClipLayout(e.target.value as ClipLayout)}
              className={`${selectCls} w-full`}
            >
              <optgroup label={platform === 'twitch' || platform === 'youtube' ? 'Landscape — as it aired (16:9)' : 'Landscape (16:9)'}>
                {CLIP_LAYOUT_OPTIONS.filter((o) => clipLayoutAspect(o.value) === '16:9').map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </optgroup>
              <optgroup label="Vertical (9:16)">
                {CLIP_LAYOUT_OPTIONS.filter((o) => clipLayoutAspect(o.value) === '9:16').map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </optgroup>
            </select>
            <p className="text-[11px] text-faint mt-1">
              {CLIP_LAYOUT_OPTIONS.find((o) => o.value === clipLayout)?.desc}
              {(platform === 'twitch' || platform === 'youtube') && clipLayout === 'switch_default'
                ? ` This is the ${platform === 'youtube' ? 'YouTube' : 'Twitch'} default.`
                : ''}
            </p>
          </div>

          <div>
            <label className={labelCls}>Content Focus (optional)</label>
            <input
              type="text"
              placeholder="e.g. love, relationships and dating advice"
              value={contentFocus}
              onChange={(e) => setContentFocus(e.target.value)}
              className={inputCls}
            />
            <div className="flex flex-wrap gap-1.5 mt-2">
              {CONTENT_FOCUS_PRESETS.map((preset) => {
                const active = contentFocus.trim().toLowerCase() === preset.value.toLowerCase();
                return (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => setContentFocus(active ? '' : preset.value)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                      active
                        ? 'bg-accent/20 text-accent border-accent/40'
                        : 'bg-surface2 text-muted border-line hover:text-ink hover:border-line-strong'
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
            <p className="text-[11px] text-faint mt-1.5">Pick a preset or type your own to guide the AI on what this streamer talks about.</p>
          </div>

          <div>
            <label className={labelCls}>Pronouns / Gender (backup for headlines)</label>
            <select
              value={gender}
              onChange={(e: any) => setGender(e.target.value)}
              className={`${selectCls} w-full`}
            >
              <option value="auto">Auto-detect from video</option>
              <option value="female">Female (she / her)</option>
              <option value="male">Male (he / him)</option>
            </select>
          </div>

          <div>
            <label className={labelCls}>Creator Permission Status</label>
            <select
              value={permissionStatus}
              onChange={(e: any) => setPermissionStatus(e.target.value)}
              className={`${selectCls} w-full`}
            >
              <option value="pending">Pending (Review only, no publishing yet)</option>
              <option value="granted">Granted (Authorized for highlight publishing)</option>
            </select>
          </div>

          <div>
            <label className={labelCls}>Permission Notes / License</label>
            <input
              type="text"
              placeholder="e.g. Permission granted via Discord / Creator license"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className={inputCls}
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-4 border-t border-line">
            <button
              type="button"
              onClick={() => setShowAddModal(false)}
              className={btnGhost}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className={btnPrimary}
            >
              {isSubmitting ? 'Adding...' : 'Add Channel'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Permission Edit Modal */}
      <Modal
        open={!!selectedStreamerForPerm}
        onClose={() => setSelectedStreamerForPerm(null)}
        title={`Creator Rights: ${selectedStreamerForPerm?.display_name ?? ''}`}
        description="Clips cannot be published unless creator permission is marked as Granted."
      >
        <div className="space-y-3">
          <button
            onClick={async () => {
              const permId = selectedStreamerForPerm?.permissions?.[0]?.id;
              if (permId) {
                await onUpdatePermission(permId, { permission_status: 'granted' });
                setSelectedStreamerForPerm(null);
              }
            }}
            className="w-full p-3 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-300 border border-emerald-500/25 text-xs font-bold text-left flex items-center justify-between transition-colors"
          >
            <div>
              <div className="font-bold">Set to Granted</div>
              <div className="text-[11px] text-emerald-300/80 font-normal">
                Creator gave rights to clip and publish highlights.
              </div>
            </div>
            <CheckCircle2 className="w-5 h-5 shrink-0" />
          </button>

          <button
            onClick={async () => {
              const permId = selectedStreamerForPerm?.permissions?.[0]?.id;
              if (permId) {
                await onUpdatePermission(permId, { permission_status: 'pending' });
                setSelectedStreamerForPerm(null);
              }
            }}
            className="w-full p-3 rounded-xl bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/25 text-xs font-bold text-left flex items-center justify-between transition-colors"
          >
            <div>
              <div className="font-bold">Set to Pending</div>
              <div className="text-[11px] text-amber-300/80 font-normal">
                Clips can be reviewed locally but cannot be posted to social channels.
              </div>
            </div>
            <AlertCircle className="w-5 h-5 shrink-0" />
          </button>

          <button
            onClick={() => setSelectedStreamerForPerm(null)}
            className={`${btnQuiet} w-full`}
          >
            Close
          </button>
        </div>
      </Modal>

      {/* Edit Streamer Modal */}
      <Modal
        open={!!editingStreamer}
        onClose={() => setEditingStreamer(null)}
        title="Edit Streamer Details"
        description="Fix any typos in the streamer name so newly generated clips and headlines use the correct name."
      >
        <form onSubmit={handleEditSubmit} className="space-y-4">
          <div>
            <label className={labelCls}>Display Name (Used in Clip Headlines)</label>
            <input
              type="text"
              required
              placeholder="e.g. TGG or IShowSpeed"
              value={editDisplayName}
              onChange={(e) => setEditDisplayName(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>Platform</label>
            <select
              value={editPlatform}
              onChange={(e: any) => {
                const next = e.target.value as StreamerPlatform;
                setEditPlatform(next);
                setEditChannelUrl(buildChannelUrl(next, editChannelId));
              }}
              className={`${selectCls} w-full`}
            >
              <option value="tiktok">TikTok</option>
              <option value="twitch">Twitch (IRL)</option>
              <option value="youtube">YouTube</option>
            </select>
          </div>

          <div>
            <label className={labelCls}>{channelInputLabel(editPlatform)}</label>
            <input
              type="text"
              required
              placeholder={channelInputPlaceholder(editPlatform)}
              value={editChannelId}
              onChange={(e) => setEditChannelId(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>Channel URL</label>
            <input
              type="url"
              placeholder={channelUrlPlaceholder(editPlatform)}
              value={editChannelUrl}
              onChange={(e) => setEditChannelUrl(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>Clip Layout</label>
            <select
              value={editClipLayout}
              onChange={(e: any) => setEditClipLayout(e.target.value as ClipLayout)}
              className={`${selectCls} w-full`}
            >
              {CLIP_LAYOUT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </div>

          <div>
            <label className={labelCls}>Content Focus (optional)</label>
            <input
              type="text"
              placeholder="e.g. love, relationships and dating advice"
              value={editContentFocus}
              onChange={(e) => setEditContentFocus(e.target.value)}
              className={inputCls}
            />
            <div className="flex flex-wrap gap-1.5 mt-2">
              {CONTENT_FOCUS_PRESETS.map((preset) => {
                const active = editContentFocus.trim().toLowerCase() === preset.value.toLowerCase();
                return (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => setEditContentFocus(active ? '' : preset.value)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                      active
                        ? 'bg-accent/20 text-accent border-accent/40'
                        : 'bg-surface2 text-muted border-line hover:text-ink hover:border-line-strong'
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <label className={labelCls}>Pronouns / Gender (backup for headlines)</label>
            <select
              value={editGender}
              onChange={(e: any) => setEditGender(e.target.value)}
              className={`${selectCls} w-full`}
            >
              <option value="auto">Auto-detect from video</option>
              <option value="female">Female (she / her)</option>
              <option value="male">Male (he / him)</option>
            </select>
          </div>

          <div className="flex items-center justify-end gap-2 pt-4 border-t border-line">
            <button
              type="button"
              onClick={() => setEditingStreamer(null)}
              className={btnQuiet}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isUpdating}
              className={btnPrimary}
            >
              {isUpdating ? 'Saving...' : 'Save Changes'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
