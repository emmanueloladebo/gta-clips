import {
  Streamer, Clip, Candidate, DestinationAccount,
  PublishJob, StorageUsage, SystemMetrics, CostReport, HealthStatus, AiModelSettings, UserProfile,
  ActivityEvent, AccessType, SegmentSearchItem, DailyAnalyticsResponse, DeviceSession,
  ClipperUsageResponse, BillingPlan, BillingAddon, BillingPlansResponse, MySubscription,
  BillingTransaction, ReferralProgress, StreamerCatalogResponse, StreamerRequest,
  PaymentProof, AdminPaymentLinksResponse, AdminPaymentLinkPlan, AdminPaymentLinkAddon,
  PlatformStatus, OperationsScorecard, OperationsFailureQueue, SupportIssue
} from './types';

const API_BASE = '/api';

export function getAuthToken(): string | null {
  return localStorage.getItem('liveclips_auth_token');
}

export function setAuthToken(token: string): void {
  localStorage.setItem('liveclips_auth_token', token);
}

export function removeAuthToken(): void {
  localStorage.removeItem('liveclips_auth_token');
}

async function requestWithResponse<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<{ data: T; response: Response }> {
  const token = getAuthToken();
  const headers = new Headers(options.headers || {});
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  if (!isFormData) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    const rawDetail = errorData?.detail;
    const detail = Array.isArray(rawDetail)
      ? rawDetail.map((item: any) => item?.msg || String(item)).join('; ')
      : typeof rawDetail === 'string'
        ? rawDetail
        : '';
    throw new Error(detail || 'API request failed');
  }

  return { data: await res.json(), response: res };
}

async function request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const { data } = await requestWithResponse<T>(endpoint, options);
  return data;
}

export const api = {
  // Auth
  login: async (username: string, password: string) => {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);
    const res = await fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: formData,
    });
    if (!res.ok) {
      // Surface the server's reason (expired trial, paused account) rather than
      // a generic message the person cannot act on.
      const data = await res.json().catch(() => null);
      const detail = typeof data?.detail === 'string' ? data.detail : null;
      throw new Error(detail || 'Incorrect username or password');
    }
    const data = await res.json();
    setAuthToken(data.access_token);
    return data;
  },

  register: (data: { username: string; email: string; password: string; referral_code?: string }) =>
    request<UserProfile>('/auth/register', { method: 'POST', body: JSON.stringify(data) }),
  getMe: () => request<UserProfile>('/auth/me'),
  logout: () => request<{ ok: boolean }>('/auth/logout', { method: 'POST' }),
  getUsers: () => request<UserProfile[]>('/auth/users'),
  getUserActivity: (id: number, limit = 50) =>
    request<ActivityEvent[]>(`/auth/users/${id}/activity?limit=${limit}`),
  sendCustomEmail: (data: {
    subject: string;
    message: string;
    target: 'all' | 'single';
    user_id?: number;
    badge?: string;
    cta_label?: string;
    cta_url?: string;
  }) =>
    request<{ sent_count: number; skipped_count: number; failed_count: number }>(
      '/auth/users/send-email',
      { method: 'POST', body: JSON.stringify(data) },
    ),
  getDailyAnalytics: (days = 14, userId?: number) => {
    const params = new URLSearchParams({
      days: String(days),
      tz_offset_minutes: String(new Date().getTimezoneOffset()),
    });
    if (userId) params.set('user_id', String(userId));
    return request<DailyAnalyticsResponse>(`/auth/analytics/daily?${params.toString()}`);
  },
  createClipperUser: (data: {
    username: string;
    email: string;
    password: string;
    streamer_ids: number[];
    access_type?: AccessType;
    trial_hours?: number;
    note?: string;
  }) =>
    request<UserProfile>('/auth/users', { method: 'POST', body: JSON.stringify(data) }),
  updateClipperUser: (id: number, data: {
    is_active?: boolean;
    password?: string;
    streamer_ids?: number[];
    access_type?: AccessType;
    trial_hours?: number;
    note?: string;
  }) =>
    request<UserProfile>(`/auth/users/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteClipperUser: (id: number) =>
    request<any>(`/auth/users/${id}`, { method: 'DELETE' }),
  getUserDevices: (id: number) =>
    request<DeviceSession[]>(`/auth/users/${id}/devices`),
  revokeUserDevice: (userId: number, deviceId: number) =>
    request<{ revoked: boolean }>(`/auth/users/${userId}/devices/${deviceId}`, {
      method: 'DELETE',
    }),
  resetUserDevices: (id: number) =>
    request<{ revoked: number }>(`/auth/users/${id}/devices/reset`, {
      method: 'POST',
    }),

  // Streamers
  getStreamers: () => request<Streamer[]>('/streamers'),
  addStreamer: (data: Partial<Streamer> & { permission?: any }) =>
    request<Streamer>('/streamers', { method: 'POST', body: JSON.stringify(data) }),
  checkStreamerLive: (id: number) =>
    request<Streamer>(`/streamers/${id}/check-live`, { method: 'POST' }),
  toggleStreamerRecording: (id: number) =>
    request<Streamer>(`/streamers/${id}/toggle-recording`, { method: 'POST' }),
  updateStreamer: (id: number, data: Partial<Streamer>) =>
    request<Streamer>(`/streamers/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  triggerInstantCapture: (id: number, duration: number = 60) =>
    request<any>(`/streamers/${id}/capture-now?duration=${duration}`, { method: 'POST' }),
  deleteStreamer: (id: number) =>
    request<void>(`/streamers/${id}`, { method: 'DELETE' }),

  // Streamer catalogue (clipper self-service)
  getStreamerCatalog: (q = '') =>
    request<StreamerCatalogResponse>(`/streamers/catalog${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`),
  selectCatalogStreamer: (streamerId: number) =>
    request<StreamerCatalogResponse>('/streamers/catalog/select', {
      method: 'POST',
      body: JSON.stringify({ streamer_id: streamerId }),
    }),
  replaceCatalogStreamer: (oldStreamerId: number, newStreamerId: number) =>
    request<StreamerCatalogResponse>('/streamers/catalog/replace', {
      method: 'POST',
      body: JSON.stringify({ old_streamer_id: oldStreamerId, new_streamer_id: newStreamerId }),
    }),
  getMyStreamerRequests: () => request<StreamerRequest[]>('/streamers/requests'),
  createStreamerRequest: (data: { streamer_name: string; platform?: string; channel_hint?: string; note?: string }) =>
    request<StreamerRequest>('/streamers/requests', { method: 'POST', body: JSON.stringify(data) }),
  adminGetStreamerRequests: () => request<StreamerRequest[]>('/streamers/admin/requests'),
  adminUpdateStreamerRequest: (id: number, data: { status?: 'pending' | 'resolved' | 'rejected'; admin_note?: string }) =>
    request<StreamerRequest>(`/streamers/admin/requests/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  // Permissions
  updatePermission: (id: number, data: any) =>
    request<any>(`/permissions/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),

  // Candidates & Clips
  getCandidates: () => request<Candidate[]>('/candidates'),
  getClips: async (status?: string) => {
    const { data, response } = await requestWithResponse<Clip[]>(
      `/clips${status ? `?approval_status=${status}` : ''}`,
    );
    const rawHidden = response.headers.get('X-Trial-Locked-Clips');
    const parsed = rawHidden ? Number.parseInt(rawHidden, 10) : 0;
    return {
      clips: data,
      hiddenCount: Number.isFinite(parsed) ? Math.max(0, parsed) : 0,
    };
  },
  deleteClips: (clipIds: number[]) =>
    request<{ deleted_count: number; deleted_ids: number[]; not_found_ids: number[] }>('/clips/bulk', {
      method: 'DELETE',
      body: JSON.stringify({ clip_ids: clipIds }),
    }),
  bulkApproveClips: (clipIds: number[]) =>
    request<{
      approved_count: number;
      approved_ids: number[];
      blocked_ids: number[];
      not_found_ids: number[];
    }>('/clips/bulk-approve', {
      method: 'POST',
      body: JSON.stringify({ clip_ids: clipIds }),
    }),
  createManualClip: (segmentId: number, data: { start_sec: number; end_sec: number; headline?: string; layout?: string }) =>
    request<Clip>(`/segments/${segmentId}/manual-clip`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  markClipViewed: (id: number) =>
    fetch(`${API_BASE}/clips/${id}/view`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${getAuthToken()}` },
      keepalive: true,
    }).catch(() => {}),
  reviewClip: (id: number, action: 'approve' | 'reject', customMeta?: any) =>
    request<Clip>(`/clips/${id}/review`, {
      method: 'POST',
      body: JSON.stringify({ action, ...customMeta }),
    }),
  reRenderClip: (
    id: number,
    headline: string,
    caption?: string,
    tags?: string,
    layout?: string,
    headlineStyle?: string,
    editStyle?: string,
  ) =>
    request<Clip>(`/clips/${id}/re-render`, {
      method: 'POST',
      body: JSON.stringify({
        headline,
        caption,
        tags,
        layout,
        headline_style: headlineStyle,
        ...(editStyle !== undefined ? { edit_style: editStyle } : {}),
      }),
    }),
  bulkReRenderClips: (clipIds: number[], layout: string) =>
    request<{ queued_count: number; clip_ids: number[]; layout: string; message: string }>('/clips/bulk-re-render', {
      method: 'POST',
      body: JSON.stringify({ clip_ids: clipIds, layout }),
    }),

  // Fast, low-cost layout previews (served as plain <img>/<video> sources).
  clipLayoutPreviewFrameUrl: (id: number, layout: string) =>
    `${API_BASE}/clips/${id}/layout-preview/${layout}/frame`,
  clipLayoutPreviewClipUrl: (id: number, layout: string) =>
    `${API_BASE}/clips/${id}/layout-preview/${layout}/clip`,
  // Low-bitrate playback proxy for in-app viewing (data-light); `v` busts the
  // browser cache when a clip is re-rendered.
  clipPreviewUrl: (id: number, v?: number | string) =>
    `${API_BASE}/clips/${id}/preview${v !== undefined ? `?v=${v}` : ''}`,
  // Small grid-sized thumbnail (downscaled server-side).
  clipThumbUrl: (id: number, width = 320, v?: number | string) =>
    `${API_BASE}/clips/${id}/thumbnail?w=${width}${v !== undefined ? `&v=${v}` : ''}`,
  clipDownloadUrl: (id: number) => `${API_BASE}/clips/${id}/download`,
  // One ZIP at full quality; the browser stays on the page because the response
  // is an attachment.
  bulkClipDownloadUrl: (ids: number[]) =>
    `${API_BASE}/clips/bulk/download?ids=${ids.join(',')}`,

  // Billing
  getBillingPlans: () => request<BillingPlansResponse>('/billing/plans'),
  getMySubscription: () => request<MySubscription>('/billing/subscription'),
  startCheckout: (planCode: string) =>
    request<{ checkout_url: string; transaction_id: number }>('/billing/checkout', {
      method: 'POST',
      body: JSON.stringify({ plan_code: planCode }),
    }),
  getAddons: () => request<BillingAddon[]>('/billing/addons'),
  startAddonCheckout: (addonCode: string) =>
    request<{ checkout_url: string; transaction_id: number }>('/billing/checkout/addon', {
      method: 'POST',
      body: JSON.stringify({ addon_code: addonCode }),
    }),
  submitPaymentProof: (form: FormData) =>
    request<PaymentProof>('/billing/proofs', { method: 'POST', body: form }),
  getMyPaymentProofs: () => request<PaymentProof[]>('/billing/proofs'),
  adminPaymentLinks: () => request<AdminPaymentLinksResponse>('/billing/admin/payment-links'),
  adminSetPaymentLink: (data: { item_type: 'plan' | 'addon'; item_code: string; payment_link: string | null }) =>
    request<AdminPaymentLinkPlan | AdminPaymentLinkAddon>('/billing/admin/payment-links', {
      method: 'PUT',
      body: JSON.stringify(data),
    }),
  adminListPaymentProofs: (status?: PaymentProof['status'] | 'all') =>
    request<PaymentProof[]>(`/billing/admin/proofs${status && status !== 'all' ? `?status=${status}` : ''}`),
  adminReviewPaymentProof: (proofId: number, data: { action: 'approve' | 'reject'; duration_days?: number; admin_note?: string }) =>
    request<{ proof: PaymentProof; allowance: any }>(`/billing/admin/proofs/${proofId}/review`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  adminProofScreenshot: async (proofId: number): Promise<Blob> => {
    const token = getAuthToken();
    const res = await fetch(`${API_BASE}/billing/admin/proofs/${proofId}/screenshot`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(typeof errorData?.detail === 'string' ? errorData.detail : 'Could not load screenshot');
    }
    return res.blob();
  },
  getMyTransactions: () => request<BillingTransaction[]>('/billing/transactions'),
  adminBillingOverview: () =>
    request<{ active_subscriptions: number; past_due_subscriptions: number; collected_this_month_ngn: number; estimated_mrr_ngn: number; currency: string }>('/billing/admin/overview'),
  adminUserBilling: (userId: number) => request<any>(`/billing/admin/users/${userId}/billing`),
  adminGrantEntitlement: (userId: number, data: { quantity: number; days: number; reason: string }) => {
    const params = new URLSearchParams({ quantity: String(data.quantity), days: String(data.days), reason: data.reason });
    return request<{ allowance: any }>(`/billing/admin/users/${userId}/entitlements?${params.toString()}`, { method: 'POST' });
  },
  adminAttachPlan: (userId: number, data: { plan_code: string; duration_days: number; note?: string }) =>
    request<any>(`/billing/admin/users/${userId}/attach-plan`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  adminCreatePlanVersion: (data: { plan_code: string; amount: string; included_streamers: number; streamer_changes_per_month?: number }) =>
    request<any>('/billing/admin/plan-versions', { method: 'POST', body: JSON.stringify(data) }),
  getMyReferrals: () => request<ReferralProgress>('/billing/referrals'),

  // Publishing
  getDestinations: () => request<DestinationAccount[]>('/publishing/destinations'),
  syncZernioDestinations: () =>
    request<DestinationAccount[]>('/publishing/destinations/sync', { method: 'POST' }),
  addDestination: (data: any) =>
    request<DestinationAccount>('/publishing/destinations', { method: 'POST', body: JSON.stringify(data) }),
  deleteDestination: (id: number) =>
    request<void>(`/publishing/destinations/${id}`, { method: 'DELETE' }),
  getPublishJobs: () => request<PublishJob[]>('/publishing/jobs'),
  publishClip: (clip_id: number, destination_account_id: number) =>
    request<PublishJob>('/publishing/publish', {
      method: 'POST',
      body: JSON.stringify({ clip_id, destination_account_id }),
    }),
  retryPublishJob: (id: number) =>
    request<PublishJob>(`/publishing/jobs/${id}/retry`, { method: 'POST' }),
  refreshPublishJob: (id: number) =>
    request<PublishJob>(`/publishing/jobs/${id}/refresh-status`, { method: 'POST' }),
  getAutoPostStatus: () => request<{ auto_post_enabled: boolean; mode: string }>('/publishing/auto-post-status'),

  // Storage & Health
  getStorageUsage: () => request<StorageUsage>('/storage/usage'),
  triggerCleanup: () => request<any>('/storage/cleanup', { method: 'POST' }),
  getMetrics: () => request<SystemMetrics>('/metrics/summary'),
  getClipPostingPrompt: (clipId: number) =>
    request<{
      clip_id: number;
      streamer_name: string;
      context_summary: string;
      context_before: string;
      transcript_clip: string;
      context_after: string;
      prompt: string;
    }>(`/clips/${clipId}/posting-prompt`),
  getClipperUsage: (days = 30) =>
    request<ClipperUsageResponse>(`/metrics/clipper-usage?days=${days}`),
  getCostReport: (days: number = 30) => request<CostReport>(`/metrics/cost?days=${days}`),
  getHealth: () => request<HealthStatus>('/health'),
  getPlatformStatus: () => request<PlatformStatus>('/health/status'),

  // Admin operations
  adminScorecard: () => request<OperationsScorecard>('/operations/admin/scorecard'),
  adminFailureQueue: () => request<OperationsFailureQueue>('/operations/admin/failures'),
  adminSupportIssues: (status: 'all' | 'open' | 'resolved' = 'all') =>
    request<SupportIssue[]>(`/operations/admin/issues?status=${status}`),
  adminCreateSupportIssue: (data: {
    category: string;
    summary: string;
    detail?: string;
    user_email?: string;
  }) =>
    request<SupportIssue>('/operations/admin/issues', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  adminUpdateSupportIssue: (id: number, data: {
    category?: string;
    summary?: string;
    detail?: string;
    user_email?: string;
    status?: 'open' | 'resolved';
  }) =>
    request<SupportIssue>(`/operations/admin/issues/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  adminGetStatusNotice: () =>
    request<{ note: string; updated_at: string | null }>('/operations/admin/notice'),
  adminSetStatusNotice: (note: string) =>
    request<{ note: string; updated_at: string | null }>('/operations/admin/notice', {
      method: 'PUT',
      body: JSON.stringify({ note }),
    }),

  // AI Engines & Model Settings
  getAiModelSettings: () => request<AiModelSettings>('/settings/ai-models'),
  updateAiModelSettings: (data: Partial<AiModelSettings>) =>
    request<AiModelSettings>('/settings/ai-models', { method: 'PATCH', body: JSON.stringify(data) }),
  toggleRouterEngine: () =>
    request<AiModelSettings>('/settings/ai-models/toggle-router', { method: 'POST' }),

  // Live Scratch Segments
  searchSegments: (q?: string, streamerId?: number, limit = 40) => {
    const params = new URLSearchParams();
    if (q && q.trim()) params.set('q', q.trim());
    if (streamerId) params.set('streamer_id', String(streamerId));
    params.set('limit', String(limit));
    return request<SegmentSearchItem[]>(`/segments/search?${params.toString()}`);
  },
  segmentStreamUrl: (id: number) =>
    `${API_BASE}/segments/${id}/stream?token=${encodeURIComponent(getAuthToken() || '')}`,
  segmentDownloadUrl: (id: number) =>
    `${API_BASE}/segments/${id}/download?token=${encodeURIComponent(getAuthToken() || '')}`,
  downloadMergedSegments: async (segmentIds: number[]): Promise<void> => {
    const token = getAuthToken();
    const res = await fetch(`${API_BASE}/segments/download-merged`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ segment_ids: segmentIds }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Download failed' }));
      throw new Error(err.detail || `Download failed (${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `merged_${segmentIds.length}_segments.mp4`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};
