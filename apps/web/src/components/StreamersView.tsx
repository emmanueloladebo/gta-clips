import React, { useState } from 'react';
import { useFeedback } from '../feedback';
import { Plus, Radio, Users, RefreshCw, Trash2, CheckCircle2, AlertCircle, Shield, ExternalLink, Flame, Edit3 } from 'lucide-react';
import {
  Streamer, ClipLayout, CLIP_LAYOUT_OPTIONS, clipLayoutAspect, clipLayoutLabel,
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
  /** Clippers get a read-only view: their streamers, live status, nothing they can break. */
  isAdmin?: boolean;
}

export const StreamersView: React.FC<StreamersViewProps> = ({
  streamers,
  onAddStreamer,
  onCheckLive,
  onToggleRecording,
  onInstantCapture,
  onDeleteStreamer,
  onUpdatePermission,
  onUpdateStreamer,
  isAdmin = true,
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
            <p className="text-[11px] text-faint mt-1">Guides the AI on what this streamer talks about so it picks better moments.</p>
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
