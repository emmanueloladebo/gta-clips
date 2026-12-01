import React, { useState, useEffect } from 'react';
import { Film, Check, X, Clock, Play, Tag, Flame, ShieldAlert, AlertCircle, RefreshCw, Trash2, LayoutTemplate, Eye, Loader2 } from 'lucide-react';
import { Clip, ClipLayout, CLIP_LAYOUT_OPTIONS, clipLayoutLabel } from '../types';
import { api } from '../api';

interface ReviewViewProps {
  clips: Clip[];
  onReviewClip: (id: number, action: 'approve' | 'reject', meta?: any) => Promise<void>;
  onReRenderClip?: (id: number, headline: string, caption?: string, tags?: string, layout?: string) => Promise<any>;
  onDeleteClips: (ids: number[]) => Promise<{ deleted_count: number; deleted_ids: number[]; not_found_ids: number[] }>;
}

/** Small layout sample rendered by the API on demand (fast, cached). */
const LayoutPreviewThumb: React.FC<{ clipId: number; layout: string }> = ({ clipId, layout }) => {
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  return (
    <div className="aspect-[9/16] w-full bg-vice-dark relative flex items-center justify-center">
      {status === 'loading' && <Loader2 className="w-4 h-4 text-slate-600 animate-spin" />}
      {status === 'error' && <LayoutTemplate className="w-4 h-4 text-slate-700" />}
      <img
        src={api.clipLayoutPreviewFrameUrl(clipId, layout)}
        alt={`${layout} layout preview`}
        loading="lazy"
        onLoad={() => setStatus('ready')}
        onError={() => setStatus('error')}
        className={`absolute inset-0 w-full h-full object-cover transition-opacity duration-300 ${
          status === 'ready' ? 'opacity-100' : 'opacity-0'
        }`}
      />
    </div>
  );
};

export const ReviewView: React.FC<ReviewViewProps> = ({ clips, onReviewClip, onReRenderClip, onDeleteClips }) => {
  const [selectedClipId, setSelectedClipId] = useState<number | null>(clips[0]?.id || null);
  const [selectedClipIds, setSelectedClipIds] = useState<number[]>([]);
  const [filter, setFilter] = useState<'pending_review' | 'approved' | 'published' | 'rejected' | 'all'>('pending_review');
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editTags, setEditTags] = useState('');
  const [editLayout, setEditLayout] = useState<ClipLayout>('square');
  const [isProcessing, setIsProcessing] = useState(false);
  const [isReRendering, setIsReRendering] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(Date.now());
  const [videoLoading, setVideoLoading] = useState(true);
  const [draftFailed, setDraftFailed] = useState(false);

  const filteredClips = clips.filter((c) => {
    if (filter === 'all') return true;
    return c.approval_status === filter;
  });

  const activeClip = clips.find((c) => c.id === selectedClipId) || filteredClips[0];
  const visibleClipIds = filteredClips.map((clip) => clip.id);
  const allVisibleSelected = visibleClipIds.length > 0 &&
    visibleClipIds.every((id) => selectedClipIds.includes(id));

  // Fast layout preview: show a low-res draft of a not-yet-applied layout in the phone frame.
  const committedLayout = (activeClip?.clip_layout as ClipLayout) || 'square';
  const draftActive = !!activeClip && editLayout !== committedLayout;
  const showDraft = draftActive && !draftFailed;
  const previewKey = activeClip
    ? `video-${activeClip.id}-${showDraft ? `draft-${editLayout}` : 'full'}-${refreshNonce}`
    : 'none';

  useEffect(() => {
    setSelectedClipIds([]);
  }, [filter]);

  useEffect(() => {
    if (activeClip) {
      setEditTitle(activeClip.title);
      setEditDescription(activeClip.description || '');
      setEditTags(activeClip.tags || '');
      setEditLayout((activeClip.clip_layout as ClipLayout) || 'square');
    }
  }, [activeClip?.id, activeClip?.title]);

  // Reset fallback + spinner whenever the layout candidate or clip changes.
  useEffect(() => {
    setDraftFailed(false);
  }, [editLayout, activeClip?.id]);

  useEffect(() => {
    setVideoLoading(true);
  }, [previewKey]);

  const handleSelectClip = (clip: Clip) => {
    setSelectedClipId(clip.id);
    setEditTitle(clip.title);
    setEditDescription(clip.description || '');
    setEditTags(clip.tags || '');
    setEditLayout((clip.clip_layout as ClipLayout) || 'square');
  };

  const handleReRender = async () => {
    if (!activeClip || !onReRenderClip) return;
    const headline = editTitle.trim() || activeClip.title;
    if (!headline) return;
    setIsReRendering(true);
    try {
      const updated = await onReRenderClip(
        activeClip.id,
        headline,
        editDescription || activeClip.description || '',
        editTags || activeClip.tags || '',
        editLayout
      );
      setRefreshNonce(Date.now());
      if (updated) {
        setEditTitle(updated.title);
        if (updated.description) setEditDescription(updated.description);
        if (updated.tags) setEditTags(updated.tags);
        if (updated.clip_layout) setEditLayout(updated.clip_layout as ClipLayout);
      }
    } catch (err: any) {
      alert(err.message || 'Failed to re-render clip');
    } finally {
      setIsReRendering(false);
    }
  };

  const handleApprove = async () => {
    if (!activeClip) return;
    setIsProcessing(true);
    try {
      await onReviewClip(activeClip.id, 'approve', {
        custom_title: editTitle || activeClip.title,
        custom_description: editDescription || activeClip.description,
        custom_tags: editTags || activeClip.tags,
      });
    } catch (err: any) {
      alert(err.message || 'Approval failed');
    } finally {
      setIsProcessing(false);
    }
  };

  const handleReject = async () => {
    if (!activeClip) return;
    setIsProcessing(true);
    try {
      await onReviewClip(activeClip.id, 'reject');
    } catch (err: any) {
      alert(err.message || 'Rejection failed');
    } finally {
      setIsProcessing(false);
    }
  };

  const toggleSelectAll = () => {
    setSelectedClipIds((current) => (
      allVisibleSelected
        ? current.filter((id) => !visibleClipIds.includes(id))
        : [...new Set([...current, ...visibleClipIds])]
    ));
  };

  const toggleClipSelection = (id: number) => {
    setSelectedClipIds((current) => (
      current.includes(id) ? current.filter((selectedId) => selectedId !== id) : [...current, id]
    ));
  };

  const handleDeleteSelected = async () => {
    if (selectedClipIds.length === 0) return;
    const confirmed = window.confirm(
      `Permanently delete ${selectedClipIds.length} selected clip${selectedClipIds.length === 1 ? '' : 's'} and their media?`
    );
    if (!confirmed) return;

    setIsDeleting(true);
    try {
      const result = await onDeleteClips(selectedClipIds);
      setSelectedClipIds([]);
      if (result.not_found_ids.length > 0) {
        alert(`${result.deleted_count} clips deleted. ${result.not_found_ids.length} were already unavailable.`);
      } else {
        alert(`${result.deleted_count} clips deleted.`);
      }
    } catch (err: any) {
      alert(err.message || 'Failed to delete selected clips');
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* View Header & Filter Tabs */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-black text-white">Clip Review Station</h1>
          <p className="text-xs text-slate-400">
            Preview 9:16 vertical clips, tweak titles, and approve for social publishing.
          </p>
        </div>

        <div className="flex items-center gap-1.5 p-1 rounded-xl bg-vice-card border border-vice-border text-xs font-semibold">
          {(['pending_review', 'approved', 'published', 'rejected', 'all'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setFilter(tab)}
              className={`px-3 py-1.5 rounded-lg transition-all capitalize ${
                filter === tab
                  ? 'bg-vice-pink text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {tab.replace('_', ' ')}
            </button>
          ))}
        </div>
      </div>

      {filteredClips.length === 0 ? (
        <div className="p-12 rounded-2xl bg-vice-card border border-vice-border text-center space-y-3">
          <div className="w-12 h-12 mx-auto rounded-full bg-vice-dark flex items-center justify-center text-slate-500">
            <Film className="w-6 h-6" />
          </div>
          <h3 className="font-bold text-white">No Clips Found</h3>
          <p className="text-xs text-slate-400 max-w-sm mx-auto">
            {filter === 'pending_review'
              ? 'All caught up! Newly rendered highlights will appear here ready for review.'
              : `No clips in the ${filter.replace('_', ' ')} list.`}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Clips List (4 cols) */}
          <div className="lg:col-span-5 space-y-3 max-h-[720px] overflow-y-auto pr-1">
            <div className="sticky top-0 z-10 flex items-center justify-between gap-3 p-3 rounded-xl bg-vice-card border border-vice-border">
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAll}
                  disabled={isDeleting || filteredClips.length === 0}
                  className="accent-fuchsia-500"
                  aria-label="Select all visible clips"
                />
                Select all ({filteredClips.length})
              </label>
              <button
                type="button"
                onClick={handleDeleteSelected}
                disabled={isDeleting || selectedClipIds.length === 0}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-400 text-xs font-bold hover:bg-rose-500/20 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Trash2 className="w-3.5 h-3.5" />
                {isDeleting ? 'Deleting...' : `Delete selected${selectedClipIds.length ? ` (${selectedClipIds.length})` : ''}`}
              </button>
            </div>
            {filteredClips.map((clip) => {
              const isSelected = activeClip?.id === clip.id;
              const isApproved = clip.approval_status === 'approved';
              const isPublished = clip.approval_status === 'published';
              const isRejected = clip.approval_status === 'rejected';

              return (
                <div
                  key={clip.id}
                  onClick={() => handleSelectClip(clip)}
                  className={`relative p-3.5 rounded-2xl border transition-all cursor-pointer flex gap-3.5 ${
                    isSelected
                      ? 'bg-vice-hover border-vice-pink shadow-lg shadow-vice-pink/10'
                      : 'bg-vice-card border-vice-border hover:border-slate-700'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedClipIds.includes(clip.id)}
                    onClick={(event) => event.stopPropagation()}
                    onChange={() => toggleClipSelection(clip.id)}
                    disabled={isDeleting}
                    aria-label={`Select clip: ${clip.title}`}
                    className="absolute top-3 right-3 z-10 accent-fuchsia-500"
                  />
                  {/* Thumbnail box */}
                  <div className="w-20 h-28 rounded-xl bg-vice-dark border border-slate-800 shrink-0 overflow-hidden relative flex items-center justify-center">
                    <img
                      src={`/api/clips/${clip.id}/thumbnail`}
                      alt="thumbnail"
                      className="w-full h-full object-cover"
                      onError={(e) => {
                        if (clip.r2_thumbnail_url && e.currentTarget.src !== clip.r2_thumbnail_url) {
                          e.currentTarget.src = clip.r2_thumbnail_url;
                        }
                      }}
                    />
                    <span className="absolute bottom-1 right-1 text-[10px] font-black bg-black/80 px-1 py-0.5 rounded text-white">
                      {clip.duration_seconds.toFixed(0)}s
                    </span>
                  </div>

                  {/* Clip Details */}
                  <div className="flex-1 min-w-0 flex flex-col justify-between py-0.5">
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                            isPublished
                              ? 'bg-sky-500/10 text-sky-400 border-sky-500/30'
                              : isApproved
                              ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                              : isRejected
                              ? 'bg-rose-500/10 text-rose-400 border-rose-500/30'
                              : 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                          }`}
                        >
                          {clip.approval_status.replace('_', ' ')}
                        </span>
                        <span className="text-[10px] text-slate-400 flex items-center gap-1">
                          <Clock className="w-3 h-3" />
                          24h TTL
                        </span>
                      </div>
                      <h4 className="font-bold text-white text-xs line-clamp-2">{clip.title}</h4>
                    </div>

                    <div className="text-[11px] text-slate-400 flex items-center justify-between pt-2 border-t border-vice-border/60">
                      <span className="truncate">{clipLayoutLabel(clip.clip_layout)}</span>
                      <span className="text-vice-cyan font-semibold shrink-0">Ready</span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Active Clip Preview & Review Studio (7 cols) */}
          {activeClip && (
            <div className="lg:col-span-7 p-6 rounded-2xl bg-vice-card border border-vice-border space-y-6">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 items-center">
                {/* 9:16 Phone Frame Mockup */}
                <div className="flex flex-col items-center">
                  <div className="w-full max-w-[240px] mx-auto aspect-[9/16] rounded-3xl bg-black border-4 border-slate-800 shadow-2xl overflow-hidden relative flex items-center justify-center">
                    {videoLoading && (
                      <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-black/60 text-slate-300">
                        <Loader2 className="w-5 h-5 animate-spin" />
                        <span className="text-[10px] font-semibold">
                          {showDraft ? 'Rendering fast preview…' : 'Loading clip…'}
                        </span>
                      </div>
                    )}
                    <video
                      key={previewKey}
                      controls
                      playsInline
                      preload="metadata"
                      autoPlay={showDraft}
                      muted={showDraft}
                      loop={showDraft}
                      className="w-full h-full object-cover"
                      poster={
                        showDraft
                          ? api.clipLayoutPreviewFrameUrl(activeClip.id, editLayout)
                          : `/api/clips/${activeClip.id}/thumbnail`
                      }
                      onLoadedData={() => setVideoLoading(false)}
                      onError={() => {
                        if (showDraft) {
                          setDraftFailed(true);
                        } else {
                          setVideoLoading(false);
                        }
                      }}
                    >
                      {showDraft ? (
                        <source src={api.clipLayoutPreviewClipUrl(activeClip.id, editLayout)} type="video/mp4" />
                      ) : (
                        <>
                          <source src={`/api/clips/${activeClip.id}/stream`} type="video/mp4" />
                          {activeClip.r2_url && <source src={activeClip.r2_url} type="video/mp4" />}
                        </>
                      )}
                      Your browser does not support the video tag.
                    </video>
                  </div>
                  {showDraft ? (
                    <div className="mt-2 w-full max-w-[240px] mx-auto text-center space-y-1">
                      <span className="inline-flex items-center gap-1 text-[10px] font-bold text-vice-cyan bg-vice-cyan/10 border border-vice-cyan/30 px-2 py-0.5 rounded-full">
                        <Eye className="w-3 h-3" /> Fast draft preview
                      </span>
                      <p className="text-[10px] text-slate-400">
                        Quick low-res sample of{' '}
                        <strong className="text-slate-200">{clipLayoutLabel(editLayout)}</strong>. Click{' '}
                        <strong>Re-render Clip</strong> to burn the full-quality version.
                      </p>
                    </div>
                  ) : (
                    <a
                      href={`/api/clips/${activeClip.id}/stream`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-2 text-[11px] font-medium text-slate-400 hover:text-vice-pink underline flex items-center gap-1"
                    >
                      Open / Download MP4
                    </a>
                  )}
                </div>

                {/* Metadata & Actions Column */}
                <div className="space-y-4 text-xs">
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        Headline (Centered White Card Badge)
                      </span>
                      {onReRenderClip && (
                        <button
                          type="button"
                          onClick={handleReRender}
                          disabled={isReRendering || !(editTitle || activeClip.title)}
                          className="flex items-center gap-1 text-[11px] font-bold text-vice-pink hover:text-vice-orange disabled:opacity-40 transition-colors cursor-pointer"
                        >
                          <RefreshCw className={`w-3 h-3 ${isReRendering ? 'animate-spin' : ''}`} />
                          {isReRendering ? 'Re-rendering Video...' : 'Re-render Clip'}
                        </button>
                      )}
                    </div>
                    <input
                      type="text"
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      placeholder="e.g. THE MOMENT SHE SAID YES 💍"
                      className="w-full mt-1.5 px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white text-xs font-semibold focus:outline-none focus:border-vice-pink"
                    />
                    <p className="mt-1 text-[10px] text-slate-400">
                      Edit the headline and/or layout, then click <strong>Re-render Clip</strong> to re-burn the headline and re-frame the video in the selected layout.
                    </p>
                  </div>

                  <div>
                    <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                      Post Caption (TikTok / Socials)
                    </span>
                    <textarea
                      rows={2}
                      value={editDescription !== '' ? editDescription : (activeClip.description || '')}
                      onChange={(e) => setEditDescription(e.target.value)}
                      placeholder="Short natural hook for the post"
                      className="w-full mt-1 px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white text-xs focus:outline-none focus:border-vice-pink resize-none"
                    />
                  </div>

                  <div>
                    <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                      Hashtags (Optional — add your own)
                    </span>
                    <input
                      type="text"
                      value={editTags || activeClip.tags || ''}
                      onChange={(e) => setEditTags(e.target.value)}
                      placeholder="#yourhashtags"
                      className="w-full mt-1 px-3 py-2 rounded-xl bg-vice-dark border border-vice-border text-white text-xs focus:outline-none focus:border-vice-pink font-mono"
                    />
                  </div>

                  {/* Video Layout Picker — visual samples */}
                  <div>
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-1.5">
                        <LayoutTemplate className="w-3.5 h-3.5 text-vice-cyan" />
                        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Video Layout
                        </span>
                      </div>
                      <span className="text-[10px] text-slate-500">Tap to preview</span>
                    </div>
                    <div className="grid grid-cols-3 gap-2 mt-2">
                      {CLIP_LAYOUT_OPTIONS.map((option) => {
                        const selected = editLayout === option.value;
                        return (
                          <button
                            type="button"
                            key={option.value}
                            onClick={() => setEditLayout(option.value)}
                            title={option.label}
                            className={`relative rounded-xl overflow-hidden border text-left transition-all ${
                              selected
                                ? 'border-vice-pink ring-2 ring-vice-pink/40'
                                : 'border-vice-border hover:border-slate-600'
                            }`}
                          >
                            <LayoutPreviewThumb clipId={activeClip.id} layout={option.value} />
                            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/95 via-black/70 to-transparent px-1.5 pt-4 pb-1">
                              <p className="text-[9px] font-bold text-white leading-tight truncate">
                                {option.short}
                              </p>
                            </div>
                            {selected && (
                              <span className="absolute top-1 right-1 w-4 h-4 rounded-full bg-vice-pink flex items-center justify-center shadow">
                                <Check className="w-2.5 h-2.5 text-white" />
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                    <p className="mt-2 text-[10px] text-slate-400">
                      {CLIP_LAYOUT_OPTIONS.find((o) => o.value === editLayout)?.desc}
                      <br />
                      Pick a framing to see a fast draft above, then click <strong>Re-render Clip</strong> to apply it.
                    </p>
                  </div>

                  {/* Highlights Spec Card */}
                  <div className="p-3.5 rounded-xl bg-vice-dark border border-vice-border space-y-2">
                    <div className="flex items-center justify-between text-slate-300">
                      <span>Video Layout:</span>
                      <span className="font-semibold text-vice-cyan">
                        {clipLayoutLabel(editLayout)}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-slate-300">
                      <span>Aspect Ratio:</span>
                      <span className="font-semibold text-white">9:16 (1080x1920)</span>
                    </div>
                    <div className="flex items-center justify-between text-slate-300">
                      <span>Length:</span>
                      <span className="font-semibold text-white">{activeClip.duration_seconds.toFixed(0)} seconds</span>
                    </div>
                    <div className="flex items-center justify-between text-slate-300">
                      <span>Media Retention:</span>
                      <span className="font-semibold text-emerald-400">Deletes after 24h</span>
                    </div>
                  </div>

                  {/* Review Action Buttons */}
                  <div className="pt-2 space-y-2">
                    <button
                      onClick={handleApprove}
                      disabled={isProcessing}
                      className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-500 hover:opacity-95 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 disabled:opacity-50 transition-all"
                    >
                      <Check className="w-4 h-4" />
                      Approve & Queue for Publishing
                    </button>

                    <button
                      onClick={handleReject}
                      disabled={isProcessing}
                      className="w-full flex items-center justify-center gap-2 py-2 rounded-xl bg-vice-dark hover:bg-rose-500/10 text-slate-400 hover:text-rose-400 border border-vice-border text-xs font-semibold transition-all"
                    >
                      <X className="w-4 h-4" />
                      Reject Clip
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
