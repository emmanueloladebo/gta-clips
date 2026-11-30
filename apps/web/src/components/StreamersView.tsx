import React, { useState } from 'react';
import { Plus, Radio, RefreshCw, Trash2, CheckCircle2, AlertCircle, Shield, ExternalLink, Flame, Edit3 } from 'lucide-react';
import { Streamer } from '../types';

interface StreamersViewProps {
  streamers: Streamer[];
  onAddStreamer: (data: any) => Promise<void>;
  onCheckLive: (id: number) => Promise<void>;
  onToggleRecording?: (id: number) => Promise<void>;
  onInstantCapture?: (id: number) => Promise<void>;
  onDeleteStreamer: (id: number) => Promise<void>;
  onUpdatePermission: (id: number, data: any) => Promise<void>;
  onUpdateStreamer?: (id: number, data: Partial<Streamer>) => Promise<void>;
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
}) => {
  const [showAddModal, setShowAddModal] = useState(false);
  const [selectedStreamerForPerm, setSelectedStreamerForPerm] = useState<Streamer | null>(null);
  const [editingStreamer, setEditingStreamer] = useState<Streamer | null>(null);
  const [checkingId, setCheckingId] = useState<number | null>(null);
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [capturingId, setCapturingId] = useState<number | null>(null);

  // Form states for adding streamer
  const [platform, setPlatform] = useState<'twitch' | 'tiktok'>('tiktok');
  const [channelId, setChannelId] = useState('');
  const [channelUrl, setChannelUrl] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [clipLayout, setClipLayout] = useState<'square' | 'follow_speaker'>('square');
  const [contentFocus, setContentFocus] = useState('');
  const [permissionStatus, setPermissionStatus] = useState<'granted' | 'pending'>('pending');
  const [notes, setNotes] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Form states for editing streamer
  const [editDisplayName, setEditDisplayName] = useState('');
  const [editChannelId, setEditChannelId] = useState('');
  const [editPlatform, setEditPlatform] = useState<'twitch' | 'tiktok'>('twitch');
  const [editChannelUrl, setEditChannelUrl] = useState('');
  const [editClipLayout, setEditClipLayout] = useState<'square' | 'follow_speaker'>('square');
  const [editContentFocus, setEditContentFocus] = useState('');
  const [isUpdating, setIsUpdating] = useState(false);

  const buildChannelUrl = (p: 'twitch' | 'tiktok', id: string) =>
    p === 'tiktok' ? `https://www.tiktok.com/@${id}` : `https://twitch.tv/${id}`;

  const openEditModal = (s: Streamer) => {
    setEditingStreamer(s);
    setEditDisplayName(s.display_name);
    setEditChannelId(s.channel_id);
    setEditPlatform((s.platform as 'twitch' | 'tiktok') || 'twitch');
    setEditChannelUrl(s.channel_url || '');
    setEditClipLayout((s.clip_layout as 'square' | 'follow_speaker') || 'square');
    setEditContentFocus(s.content_focus || '');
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
      });
      setEditingStreamer(null);
    } catch (err: any) {
      alert(err.message || 'Failed to update streamer details');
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
        channel_id: channelId,
        channel_url: computedUrl,
        display_name: displayName,
        clip_layout: clipLayout,
        content_focus: contentFocus.trim(),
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
      setNotes('');
    } catch (err: any) {
      alert(err.message || 'Failed to add streamer');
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
      alert(err.message || 'Failed to toggle recording');
    } finally {
      setTogglingId(null);
    }
  };

  const handleInstantCapture = async (id: number) => {
    if (!onInstantCapture) return;
    setCapturingId(id);
    try {
      await onInstantCapture(id);
      alert('Capture started! We are recording a 60-second slice in the background. It will transcribe the audio, score for viral moments, and appear in Review shortly.');
    } catch (err: any) {
      alert(err.message || 'Capture slice failed');
    } finally {
      setCapturingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-black text-white">Streamer Allowlist</h1>
          <p className="text-xs text-slate-400">
            Monitor authorized TikTok and Twitch IRL channels for live talking streams.
          </p>
        </div>
        <button
          onClick={() => setShowAddModal(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl bg-gradient-to-r from-vice-pink to-vice-orange hover:opacity-95 text-white font-bold text-xs shadow-lg shadow-vice-pink/20 transition-all"
        >
          <Plus className="w-4 h-4" />
          Add Streamer
        </button>
      </div>

      {/* Virality Modulation Info Banner */}
      <div className="p-4 rounded-2xl bg-vice-card border border-vice-border flex items-start gap-3 text-xs">
        <Flame className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
        <div className="space-y-1">
          <div className="font-bold text-white flex items-center gap-2">
            <span>Smart Virality Detection Active</span>
            <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-400 border border-amber-500/30">
              Min Viral Score: 75/100
            </span>
          </div>
          <p className="text-slate-400">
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
            <div
              key={s.id}
              className="p-5 rounded-2xl bg-vice-card border border-vice-border hover:border-slate-700 transition-all space-y-4 relative"
            >
              {/* Header: Platform & Live badge */}
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-vice-dark text-slate-400 border border-vice-border">
                  {s.platform}
                </span>
                <span
                  className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                    isLive
                      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30 animate-pulse'
                      : 'bg-slate-800 text-slate-400 border-slate-700'
                  }`}
                >
                  {isLive ? 'Live Now' : 'Offline'}
                </span>
              </div>

              {/* Streamer Name & Channel Link */}
              <div>
                <h3 className="font-bold text-white text-base">{s.display_name}</h3>
                <a
                  href={s.channel_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-slate-400 hover:text-vice-cyan flex items-center gap-1 mt-0.5"
                >
                  <span>@{s.channel_id}</span>
                  <ExternalLink className="w-3 h-3" />
                </a>
              </div>

              {/* Live Info if live */}
              {isLive && (
                <div className="p-2.5 rounded-xl bg-vice-dark/60 border border-emerald-500/20 text-xs space-y-1">
                  <p className="font-medium text-slate-200 line-clamp-1">{s.stream_title || 'Live now'}</p>
                  <p className="text-[11px] text-emerald-400 font-semibold">
                    {s.platform === 'tiktok' && s.viewer_count === 0
                      ? 'Viewer count unavailable'
                      : `${s.viewer_count.toLocaleString()} viewers`}
                    {' '}&bull; Recording active
                  </p>
                </div>
              )}

              {/* Creator Permission Status Box */}
              <div className="p-3 rounded-xl bg-vice-dark border border-vice-border/80 flex items-center justify-between text-xs">
                <div className="flex items-center gap-2">
                  <Shield className="w-3.5 h-3.5 text-slate-400" />
                  <span className="text-slate-400">Permission:</span>
                </div>
                <button
                  onClick={() => setSelectedStreamerForPerm(s)}
                  className={`font-semibold px-2 py-0.5 rounded text-[11px] border cursor-pointer hover:underline ${
                    isGranted
                      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                      : 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                  }`}
                >
                  {isGranted ? 'Granted' : 'Pending Consent'}
                </button>
              </div>

              {/* Auto-Record Toggle */}
              <div className="p-3 rounded-xl bg-vice-dark border border-vice-border/80 flex items-center justify-between text-xs">
                <div className="flex items-center gap-2">
                  <div className={`w-2 h-2 rounded-full ${s.is_monitored ? 'bg-emerald-400 animate-pulse' : 'bg-slate-600'}`} />
                  <span className="text-slate-300 font-medium">Auto-Record:</span>
                </div>
                <button
                  type="button"
                  onClick={() => handleToggleRecord(s.id)}
                  disabled={togglingId === s.id}
                  className={`font-bold px-2.5 py-1 rounded-lg text-[11px] border transition-all cursor-pointer ${
                    s.is_monitored
                      ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/25'
                      : 'bg-slate-800 text-slate-400 border-slate-700 hover:bg-slate-700 hover:text-slate-200'
                  }`}
                >
                  {togglingId === s.id ? 'Updating...' : s.is_monitored ? 'RECORDING ON' : 'PAUSED (OFF)'}
                </button>
              </div>

              {/* Actions Footer */}
              <div className="flex items-center justify-between pt-2 border-t border-vice-border/60 gap-2">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleCheck(s.id)}
                    disabled={checkingId === s.id}
                    className="flex items-center gap-1.5 text-xs font-semibold text-slate-300 hover:text-white px-2.5 py-1.5 rounded-lg bg-vice-dark hover:bg-vice-hover border border-vice-border transition-colors disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3 h-3 ${checkingId === s.id ? 'animate-spin' : ''}`} />
                    Check Live
                  </button>

                  {isLive && onInstantCapture && (
                    <button
                      onClick={() => handleInstantCapture(s.id)}
                      disabled={capturingId === s.id}
                      className="flex items-center gap-1.5 text-xs font-bold text-vice-cyan hover:text-white px-2.5 py-1.5 rounded-lg bg-vice-cyan/10 hover:bg-vice-cyan/20 border border-vice-cyan/30 transition-all disabled:opacity-50"
                      title="Test live capture: records a 60-second slice, transcribes, tests viral filter, and generates vertical clip"
                    >
                      <Radio className={`w-3 h-3 ${capturingId === s.id ? 'animate-pulse text-vice-pink' : ''}`} />
                      {capturingId === s.id ? 'Capturing 60s...' : 'Capture 60s Slice'}
                    </button>
                  )}
                </div>

                <div className="flex items-center gap-1">
                  <button
                    onClick={() => openEditModal(s)}
                    className="p-1.5 text-slate-400 hover:text-white hover:bg-slate-700/50 rounded-lg transition-colors"
                    title="Edit streamer display name and channel details"
                  >
                    <Edit3 className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => {
                      if (confirm(`Remove ${s.display_name} from monitored streamers?`)) {
                        onDeleteStreamer(s.id);
                      }
                    }}
                    className="p-1.5 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition-colors"
                    title="Remove streamer"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Add Streamer Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-vice-card border border-vice-border rounded-2xl w-full max-w-md p-6 space-y-4">
            <h2 className="text-base font-bold text-white">Add Monitored Streamer</h2>
            <p className="text-xs text-slate-400">
              Only add streamers you have permission to clip according to your platform policy.
            </p>

            <form onSubmit={handleAddSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-300 font-semibold mb-1">Platform</label>
                <select
                  value={platform}
                  onChange={(e: any) => setPlatform(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white focus:outline-none focus:border-vice-pink"
                >
                  <option value="tiktok">TikTok</option>
                  <option value="twitch">Twitch (IRL)</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">
                  {platform === 'tiktok' ? 'TikTok Username or Link' : 'Twitch Username'}
                </label>
                <input
                  type="text"
                  required
                  placeholder={platform === 'tiktok' ? 'e.g. enzo or https://www.tiktok.com/@enzo/live' : 'e.g. enzo'}
                  value={channelId}
                  onChange={(e) => setChannelId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Display Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Enzo"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Clip Layout</label>
                <select
                  value={clipLayout}
                  onChange={(e: any) => setClipLayout(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white focus:outline-none focus:border-vice-pink"
                >
                  <option value="square">Square — full frame, all co-hosts visible (TikTok / desktop)</option>
                  <option value="follow_speaker">Follow Speaker — portrait crop on whoever is talking (IRL)</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Content Focus (optional)</label>
                <input
                  type="text"
                  placeholder="e.g. love, relationships and dating advice"
                  value={contentFocus}
                  onChange={(e) => setContentFocus(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
                <p className="text-[11px] text-slate-500 mt-1">Guides the AI on what this streamer talks about so it picks better moments.</p>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Creator Permission Status</label>
                <select
                  value={permissionStatus}
                  onChange={(e: any) => setPermissionStatus(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white focus:outline-none focus:border-vice-pink"
                >
                  <option value="pending">Pending (Review only, no publishing yet)</option>
                  <option value="granted">Granted (Authorized for highlight publishing)</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Permission Notes / License</label>
                <input
                  type="text"
                  placeholder="e.g. Permission granted via Discord / Creator license"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-vice-border">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 rounded-xl bg-vice-dark hover:bg-vice-hover text-slate-300 font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 rounded-xl bg-gradient-to-r from-vice-pink to-vice-orange text-white font-bold disabled:opacity-50"
                >
                  {isSubmitting ? 'Adding...' : 'Add Channel'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Permission Edit Modal */}
      {selectedStreamerForPerm && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-vice-card border border-vice-border rounded-2xl w-full max-w-md p-6 space-y-4">
            <h2 className="text-base font-bold text-white">
              Creator Rights: {selectedStreamerForPerm.display_name}
            </h2>
            <p className="text-xs text-slate-400">
              Clips cannot be published unless creator permission is marked as Granted.
            </p>

            <div className="space-y-3 pt-2">
              <button
                onClick={async () => {
                  const permId = selectedStreamerForPerm.permissions?.[0]?.id;
                  if (permId) {
                    await onUpdatePermission(permId, { permission_status: 'granted' });
                    setSelectedStreamerForPerm(null);
                  }
                }}
                className="w-full p-3 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 text-xs font-bold text-left flex items-center justify-between"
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
                  const permId = selectedStreamerForPerm.permissions?.[0]?.id;
                  if (permId) {
                    await onUpdatePermission(permId, { permission_status: 'pending' });
                    setSelectedStreamerForPerm(null);
                  }
                }}
                className="w-full p-3 rounded-xl bg-amber-500/10 hover:bg-amber-500/20 text-amber-400 border border-amber-500/30 text-xs font-bold text-left flex items-center justify-between"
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
                className="w-full py-2 text-xs font-semibold text-slate-400 hover:text-white"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit Streamer Modal */}
      {editingStreamer && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-vice-card border border-vice-border rounded-2xl w-full max-w-md p-6 space-y-4">
            <h2 className="text-base font-bold text-white">Edit Streamer Details</h2>
            <p className="text-xs text-slate-400">
              Fix any typos in the streamer name so newly generated clips and headlines use the correct name.
            </p>

            <form onSubmit={handleEditSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-300 font-semibold mb-1">Display Name (Used in Clip Headlines)</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. TGG or IShowSpeed"
                  value={editDisplayName}
                  onChange={(e) => setEditDisplayName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Platform</label>
                <select
                  value={editPlatform}
                  onChange={(e: any) => setEditPlatform(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white focus:outline-none focus:border-vice-pink"
                >
                  <option value="tiktok">TikTok</option>
                  <option value="twitch">Twitch (IRL)</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">
                  {editPlatform === 'tiktok' ? 'TikTok Username' : 'Twitch Username'}
                </label>
                <input
                  type="text"
                  required
                  placeholder="e.g. enzo"
                  value={editChannelId}
                  onChange={(e) => setEditChannelId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Channel URL</label>
                <input
                  type="url"
                  placeholder="e.g. https://www.tiktok.com/@enzo"
                  value={editChannelUrl}
                  onChange={(e) => setEditChannelUrl(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Clip Layout</label>
                <select
                  value={editClipLayout}
                  onChange={(e: any) => setEditClipLayout(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white focus:outline-none focus:border-vice-pink"
                >
                  <option value="square">Square — full frame, all co-hosts visible (TikTok / desktop)</option>
                  <option value="follow_speaker">Follow Speaker — portrait crop on whoever is talking (IRL)</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Content Focus (optional)</label>
                <input
                  type="text"
                  placeholder="e.g. love, relationships and dating advice"
                  value={editContentFocus}
                  onChange={(e) => setEditContentFocus(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white placeholder-slate-600 focus:outline-none focus:border-vice-pink"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-vice-border">
                <button
                  type="button"
                  onClick={() => setEditingStreamer(null)}
                  className="px-4 py-2 rounded-xl text-slate-400 hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isUpdating}
                  className="px-4 py-2 rounded-xl bg-gradient-to-r from-vice-pink to-vice-orange text-white font-bold disabled:opacity-50"
                >
                  {isUpdating ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
