import React, { useState } from 'react';
import { useFeedback } from '../feedback';
import { Send, Plus, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react';
import { DestinationAccount, PublishJob, Clip } from '../types';
import {
  PageHeader,
  btnPrimary,
  btnGhost,
  btnDanger,
  iconBtnCls,
  cardCls,
  cardHoverCls,
  SectionTitle,
  Badge,
  Modal,
  inputCls,
  selectCls,
  labelCls,
} from '../ui';

interface PublishingViewProps {
  destinations: DestinationAccount[];
  jobs: PublishJob[];
  clips: Clip[];
  autoPostEnabled: boolean;
  onAddDestination: (data: any) => Promise<void>;
  onDeleteDestination?: (id: number) => Promise<void>;
  onSyncZernio?: () => Promise<void>;
  onPublishClip: (clipId: number, destId: number) => Promise<void>;
  onRetryJob: (jobId: number) => Promise<void>;
  onRefreshJob?: (jobId: number) => Promise<void>;
}

export const PublishingView: React.FC<PublishingViewProps> = ({
  destinations,
  jobs,
  clips,
  autoPostEnabled,
  onAddDestination,
  onDeleteDestination,
  onSyncZernio,
  onPublishClip,
  onRetryJob,
  onRefreshJob,
}) => {
  const feedback = useFeedback();
  const [showAddModal, setShowAddModal] = useState(false);
  const [platform, setPlatform] = useState('tiktok');
  const [accountName, setAccountName] = useState('');
  const [externalId, setExternalId] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [retryingId, setRetryingId] = useState<number | null>(null);
  const [refreshingId, setRefreshingId] = useState<number | null>(null);

  // Manual publish modal
  const [showPublishModal, setShowPublishModal] = useState(false);
  const [selectedClipId, setSelectedClipId] = useState<number>(clips[0]?.id || 0);
  const [selectedDestId, setSelectedDestId] = useState<number>(destinations[0]?.id || 0);

  const approvedClips = clips.filter((c) => c.approval_status === 'approved');

  const handleAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accountName || !externalId) return;
    setIsSubmitting(true);
    try {
      await onAddDestination({
        platform,
        account_name: accountName,
        external_account_id: externalId,
        is_active: true,
        auto_post_enabled: false,
      });
      setShowAddModal(false);
      setAccountName('');
      setExternalId('');
    } catch (err: any) {
      feedback.error(err.message || 'Failed to add destination');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleManualPublish = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedClipId || !selectedDestId) return;
    setIsSubmitting(true);
    try {
      await onPublishClip(selectedClipId, selectedDestId);
      setShowPublishModal(false);
    } catch (err: any) {
      feedback.error(err.message || 'Publishing failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRetry = async (jobId: number) => {
    setRetryingId(jobId);
    try {
      await onRetryJob(jobId);
    } catch (err: any) {
      feedback.error(err.message || 'Retry failed');
    } finally {
      setRetryingId(null);
    }
  };

  const handleRefreshStatus = async (jobId: number) => {
    if (!onRefreshJob) return;
    setRefreshingId(jobId);
    try {
      await onRefreshJob(jobId);
      feedback.success('Status refreshed from the platform.');
    } catch (err: any) {
      feedback.error(err.message || 'Could not check the post status');
    } finally {
      setRefreshingId(null);
    }
  };

  const handleSyncZernio = async () => {
    if (!onSyncZernio) return;
    setIsSyncing(true);
    try {
      await onSyncZernio();
    } catch (err: any) {
      feedback.error(err.message || 'Syncing Zernio accounts failed');
    } finally {
      setIsSyncing(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Send}
        eyebrow="Distribution"
        title="Publishing Hub"
        subtitle="Schedule and publish approved vertical clips through Zernio."
        actions={
          <>
            {onSyncZernio && (
              <button
                onClick={handleSyncZernio}
                disabled={isSyncing}
                className={btnGhost}
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
                {isSyncing ? 'Syncing...' : 'Sync Zernio Accounts'}
              </button>
            )}

            <button onClick={() => setShowAddModal(true)} className={btnGhost}>
              <Plus className="w-4 h-4" />
              Connect Account
            </button>

            <button
              onClick={() => setShowPublishModal(true)}
              disabled={approvedClips.length === 0 || destinations.length === 0}
              className={btnPrimary}
            >
              <Send className="w-3.5 h-3.5" />
              Publish Approved Clip
            </button>
          </>
        }
      />

      {/* Safety Banner */}
      <div className={`${cardCls} p-4 flex items-start gap-3 text-xs`}>
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-emerald-500/25 bg-emerald-500/10">
          <ShieldCheck className="w-5 h-5 text-emerald-400" />
        </span>
        <div className="space-y-1">
          <div className="font-bold text-white">Review-Before-Post Guard Active</div>
          <p className="text-dim">
            Auto-post is disabled by default. Every clip must have confirmed creator rights and explicit approval before submission to social networks.
          </p>
        </div>
      </div>

      {/* Connected Accounts Bar */}
      <div className="space-y-3">
        <SectionTitle>Connected Social Accounts ({destinations.length})</SectionTitle>
        {destinations.length === 0 ? (
          <div className={`${cardCls} p-6 text-center text-xs text-dim space-y-2`}>
            <p>No publishing accounts connected yet.</p>
            <button
              onClick={() => setShowAddModal(true)}
              className="font-semibold text-tally hover:underline transition-colors"
            >
              Connect YouTube Shorts, TikTok, or Instagram Reels &rarr;
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {destinations.map((dest) => (
              <div
                key={dest.id}
                className={`${cardCls} ${cardHoverCls} p-4 space-y-2 relative group`}
              >
                <div className="flex items-center justify-between">
                  <Badge tone="neutral">{dest.platform.replace('_', ' ')}</Badge>
                  <div className="flex items-center gap-2">
                    <span className="w-2 h-2 rounded-full bg-emerald-400" title="Active" />
                    {onDeleteDestination && (
                      <button
                        onClick={async () => {
                          const ok = await feedback.confirm({
                            title: `Remove ${dest.account_name}?`,
                            message: 'This destination stops receiving clips.',
                            confirmLabel: 'Remove',
                            danger: true,
                          });
                          if (ok) onDeleteDestination(dest.id);
                        }}
                        className={iconBtnCls}
                        title="Remove destination"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
                <h4 className="font-display font-bold text-white text-sm">{dest.account_name}</h4>
                <p className="text-[11px] text-faint">ID: {dest.external_account_id}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Publishing Jobs List */}
      <div className="space-y-3">
        <SectionTitle>Publish Queue &amp; History ({jobs.length})</SectionTitle>

        {jobs.length === 0 ? (
          <div className={`${cardCls} p-8 text-center text-xs text-dim`}>
            No publish jobs yet. Approve a clip in the review station to send it here.
          </div>
        ) : (
          <div className="space-y-2">
            {jobs.map((job) => {
              const isPublished = job.status === 'published';
              const isFailed = job.status === 'failed';

              return (
                <div
                  key={job.id}
                  className={`${cardCls} flex flex-col gap-3 p-4 text-xs sm:flex-row sm:items-center sm:justify-between sm:gap-4`}
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={isPublished ? 'ok' : isFailed ? 'danger' : 'warn'}>
                        {job.status}
                      </Badge>
                      <span className="font-bold text-white">Clip #{job.clip_id}</span>
                      <span className="text-dim">&bull; {job.platform.replace('_', ' ')}</span>
                    </div>
                    {job.external_post_id && (
                      <p className="break-all text-[11px] text-faint">
                        Zernio ID: <span className="font-mono text-white">{job.external_post_id}</span>
                      </p>
                    )}
                    {job.error_message && (
                      <p className="break-words text-[11px] text-rose-300">{job.error_message}</p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {onRefreshJob && job.external_post_id && !isFailed && (
                      <button
                        onClick={() => handleRefreshStatus(job.id)}
                        disabled={refreshingId === job.id}
                        className={`${btnGhost} flex-1 sm:flex-none`}
                        title="Ask the platform for this post's real status"
                      >
                        <RefreshCw className={`w-3 h-3 ${refreshingId === job.id ? 'animate-spin' : ''}`} />
                        Check status
                      </button>
                    )}
                    {isFailed && (
                      <button
                        onClick={() => handleRetry(job.id)}
                        disabled={retryingId === job.id}
                        className={`${btnDanger} flex-1 sm:flex-none`}
                      >
                        <RefreshCw className={`w-3 h-3 ${retryingId === job.id ? 'animate-spin' : ''}`} />
                        Retry
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Connect Account Modal */}
      <Modal
        open={showAddModal}
        onClose={() => setShowAddModal(false)}
        title="Connect Publishing Destination"
      >
        <form onSubmit={handleAddSubmit} className="space-y-4">
          <div>
            <label className={labelCls}>Platform</label>
            <select
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
              className={`${selectCls} w-full`}
            >
              <option value="youtube_shorts">YouTube Shorts</option>
              <option value="tiktok">TikTok</option>
              <option value="instagram_reels">Instagram Reels</option>
              <option value="x">X (Twitter)</option>
            </select>
          </div>

          <div>
            <label className={labelCls}>Account Name</label>
            <input
              type="text"
              required
              placeholder="e.g. @LiveClipsDaily"
              value={accountName}
              onChange={(e) => setAccountName(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label className={labelCls}>External Account ID</label>
            <input
              type="text"
              required
              placeholder="e.g. UC12345678 or tiktok_handle"
              value={externalId}
              onChange={(e) => setExternalId(e.target.value)}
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
              {isSubmitting ? 'Connecting...' : 'Connect Account'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Manual Publish Modal */}
      <Modal
        open={showPublishModal}
        onClose={() => setShowPublishModal(false)}
        title="Publish Approved Clip"
      >
        <form onSubmit={handleManualPublish} className="space-y-4">
          <div>
            <label className={labelCls}>Select Approved Clip</label>
            <select
              value={selectedClipId}
              onChange={(e) => setSelectedClipId(Number(e.target.value))}
              className={`${selectCls} w-full`}
            >
              {approvedClips.map((c) => (
                <option key={c.id} value={c.id}>
                  #{c.id}: {c.title} ({c.duration_seconds.toFixed(0)}s)
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className={labelCls}>Select Destination</label>
            <select
              value={selectedDestId}
              onChange={(e) => setSelectedDestId(Number(e.target.value))}
              className={`${selectCls} w-full`}
            >
              {destinations.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.account_name} ({d.platform.replace('_', ' ')})
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center justify-end gap-2 pt-4 border-t border-line">
            <button
              type="button"
              onClick={() => setShowPublishModal(false)}
              className={btnGhost}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className={btnPrimary}
            >
              {isSubmitting ? 'Publishing...' : 'Publish Now'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
