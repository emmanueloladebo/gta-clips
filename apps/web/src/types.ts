export type HeadlineStyle =
  | 'white_card'
  | 'dark_pill'
  | 'bold_stroke'
  | 'yellow_pop'
  | 'breaking_red'
  | 'hug_white';

export interface HeadlineStyleOption {
  value: HeadlineStyle;
  label: string;
  hint: string;
  swatchClass: string;
}

export const HEADLINE_STYLE_OPTIONS: HeadlineStyleOption[] = [
  { value: 'white_card', label: 'Classic White', hint: 'Rounded card', swatchClass: 'bg-white text-black' },
  { value: 'dark_pill', label: 'Dark Glass', hint: 'Sleek translucent', swatchClass: 'bg-slate-900 text-white border border-white/25' },
  { value: 'bold_stroke', label: 'Creator Stroke', hint: 'No box · outline', swatchClass: 'bg-zinc-800 text-white font-black' },
  { value: 'yellow_pop', label: 'Highlight Yellow', hint: 'High contrast', swatchClass: 'bg-yellow-400 text-black' },
  { value: 'breaking_red', label: 'Hot Red', hint: 'Drama & alerts', swatchClass: 'bg-rose-600 text-white' },
  { value: 'hug_white', label: 'TikTok Hug', hint: 'Per-line pills', swatchClass: 'bg-white text-black ring-2 ring-white/40' },
];

export type ClipLayout =
  | 'switch_default'
  | 'square'
  | 'follow_speaker'
  | 'fullscreen_fill'
  | 'letterbox_blur'
  | 'punch_in'
  | 'split_screen'
  | 'auto_speaker'
  | 'twitch_desktop';

export const CLIP_LAYOUT_OPTIONS: { value: ClipLayout; label: string; short: string; desc: string }[] = [
  { value: 'switch_default', label: 'Default Switch — straight 16:9 cut of the live frame', short: 'Default Switch', desc: 'Cuts the clip exactly as it aired — full 16:9 frame, no crop, no overlays' },
  { value: 'square', label: 'Square Frame — full frame, all co-hosts visible', short: 'Square Frame', desc: 'Whole frame over a blurred fill — everyone stays visible' },
  { value: 'follow_speaker', label: 'Follow Speaker — portrait crop that follows the speaker', short: 'Follow Speaker', desc: 'Portrait crop that glides with the speaker' },
  { value: 'fullscreen_fill', label: 'Full-Screen Fill — zoom-crop to fill the frame', short: 'Full-Screen Fill', desc: 'Zoom-crop so the frame fills 9:16 edge to edge' },
  { value: 'letterbox_blur', label: 'Letterbox + Blur — whole frame over a blurred backdrop', short: 'Letterbox + Blur', desc: 'Entire frame uncropped over a blurred backdrop' },
  { value: 'punch_in', label: 'Punch-In Portrait — sharp static center crop', short: 'Punch-In', desc: 'Sharp, static center portrait crop' },
  { value: 'split_screen', label: 'Split Screen — two stacked panels', short: 'Split Screen', desc: 'Wide frame on top, zoom-crop below' },
  { value: 'auto_speaker', label: 'Auto Speaker Switch — cuts between two speakers', short: 'Auto Speaker', desc: 'Cuts to whoever is talking, frames both when together' },
  { value: 'twitch_desktop', label: 'Twitch Desktop — gameplay on the bottom, facecam on top', short: 'Twitch Desktop', desc: 'Streamer facecam on top, main gameplay filling the bottom' },
];

export const clipLayoutLabel = (value?: string): string =>
  CLIP_LAYOUT_OPTIONS.find((o) => o.value === value)?.label.split('—')[0].trim() || 'Square Frame';

export type EditStyle = 'punch_pop' | 'white_flare' | 'speaker_spotlight';

export interface EditTemplateOption {
  key: EditStyle;
  name: string;
  tagline: string;
  description: string;
  bestFor: string;
  demo: string;
  poster: string;
}

/** Premade finishing edits shown in Review Station. */
export const EDIT_TEMPLATES: EditTemplateOption[] = [
  {
    key: 'punch_pop',
    name: 'Punch Pop',
    tagline: 'Beat-synced bounce, flashes and a low thump',
    description:
      'A rhythmic camera punch with a subtle shake, sharper colour, quick white flashes and a soft bass hit. Built for hooks, reactions and punchlines that need to land immediately.',
    bestFor: 'Hooks, reactions, funny moments',
    demo: '/demos/punch-pop.mp4',
    poster: '/demos/punch-pop.jpg',
  },
  {
    key: 'white_flare',
    name: 'White Flare',
    tagline: 'Bloom, glossy grade and timed light bursts',
    description:
      'A dreamy bloom grade with lifted contrast, fine film grain, a soft vignette and double white light bursts on the beat. Adds polish and movement without hiding the moment.',
    bestFor: 'Emotional beats, reveals, aesthetic clips',
    demo: '/demos/white-flare.mp4',
    poster: '/demos/white-flare.jpg',
  },
  {
    key: 'speaker_spotlight',
    name: 'Speaker Spotlight',
    tagline: 'Face-tracked active speaker window above both guests',
    description:
      'A full-width top spotlight follows the guest who is actually speaking, tracked from their face and mouth movement, while the main screen keeps both guests visible edge to edge. When the speaker changes, the spotlight glides over with a white flare and a soft pop-whoosh.',
    bestFor: 'Two-guest lives, co-host banter, square frames',
    demo: '/demos/speaker-spotlight.mp4',
    poster: '/demos/speaker-spotlight.jpg',
  },
];

export const editTemplateLabel = (value?: EditStyle | null): string =>
  EDIT_TEMPLATES.find((t) => t.key === value)?.name || 'Clean';

/** Default Switch is the only landscape delivery; every other layout is 9:16. */
export const clipLayoutAspect = (value?: string): '16:9' | '9:16' =>
  value === 'switch_default' ? '16:9' : '9:16';

export interface Streamer {
  id: number;
  platform: 'twitch' | 'tiktok' | 'youtube';
  channel_id: string;
  channel_url: string;
  display_name: string;
  avatar_url?: string;
  clip_layout: ClipLayout;
  edit_style?: EditStyle | null;
  content_focus?: string;
  gender?: 'auto' | 'male' | 'female' | string;
  is_monitored: boolean;
  live_status: 'offline' | 'live' | 'unknown';
  stream_title?: string;
  game_name?: string;
  viewer_count: number;
  last_checked_at?: string;
  created_at: string;
  active_session_started_at?: string | null;
  session_clips_count?: number;
  last_clip_at?: string | null;
  last_segment_at?: string | null;
  permissions: CreatorPermission[];
}

export interface CreatorPermission {
  id: number;
  streamer_id: number;
  permission_status: 'granted' | 'pending' | 'denied' | 'revoked';
  authorized_by?: string;
  license_url?: string;
  notes?: string;
  valid_until?: string;
  created_at: string;
  updated_at: string;
}

export interface Clip {
  id: number;
  candidate_id?: number;
  streamer_id: number;
  title: string;
  context_summary?: string;
  description?: string;
  tags?: string;
  portrait_video_path?: string;
  thumbnail_path?: string;
  duration_seconds: number;
  r2_key?: string;
  r2_thumbnail_key?: string;
  r2_url?: string;
  r2_thumbnail_url?: string;
  file_size_bytes: number;
  resolution: string;
  aspect_ratio: string;
  clip_layout?: ClipLayout;
  edit_style?: EditStyle | null;
  score?: number;
  excitement_score?: number;
  clarity_score?: number;
  headline_options?: { angle: string; text: string }[];
  hook_score?: number;
  audio_clarity_score?: number;
  pacing_score?: number;
  ready_to_post_score?: number;
  approval_status: 'pending_review' | 'approved' | 'rejected' | 'published';
  auto_post_eligible: boolean;
  created_at: string;
  updated_at?: string;
  expires_at: string;
}

export interface Candidate {
  id: number;
  segment_id: number;
  start_second: number;
  end_second: number;
  duration_seconds: number;
  score: number;
  excitement_score: number;
  clarity_score: number;
  hook_summary: string;
  why_highlight: string;
  evidence_quote: string;
  safety_flags?: string[];
  visual_score?: number;
  visual_description?: string;
  status: string;
  created_at: string;
}

export interface DestinationAccount {
  id: number;
  platform: string;
  account_name: string;
  external_account_id: string;
  is_active: boolean;
  auto_post_enabled: boolean;
  created_at: string;
}

export interface PublishJob {
  id: number;
  clip_id: number;
  destination_account_id: number;
  platform: string;
  status: 'pending' | 'queued' | 'submitted' | 'published' | 'failed';
  idempotency_key: string;
  external_post_id?: string;
  scheduled_at?: string;
  published_at?: string;
  error_message?: string;
  retry_count: number;
  created_at: string;
}

export interface StorageUsage {
  r2_used_bytes: number;
  r2_soft_limit_bytes: number;
  r2_hard_limit_bytes: number;
  r2_soft_limit_exceeded: boolean;
  r2_hard_limit_exceeded: boolean;
  r2_object_count: number;
  scratch_used_bytes: number;
  scratch_limit_bytes: number;
  scratch_limit_exceeded: boolean;
  media_ttl_hours: number;
  raw_ttl_hours: number;
  scratch_disk_total_bytes: number;
  scratch_disk_free_bytes: number;
}

export interface SystemMetrics {
  total_streamers_monitored: number;
  active_live_streams: number;
  total_clips_ready: number;
  total_clips_published: number;
  r2_storage_gb: number;
  scratch_storage_gb: number;
  estimated_api_usage: {
    deepgram_minutes: number;
    groq_prompt_tokens: number;
    groq_completion_tokens: number;
    bandwidth_gb: number;
  };
}

export interface CostLineItem {
  key: string;
  label: string;
  usd: number;
  detail?: string | null;
}

export interface CostStreamer {
  streamer_id: number;
  name: string;
  usd: number;
  clips: number;
}

export interface DailyCost {
  date: string;
  usd: number;
}

export interface CostReport {
  window_days: number;
  generated_at: string;
  total_usd: number;
  provider_total_usd: number;
  infra_total_usd: number;
  line_items: CostLineItem[];
  usage: {
    deepgram_minutes: number;
    prompt_tokens: number;
    completion_tokens: number;
    bandwidth_gb: number;
    render_hours: number;
    r2_storage_gb: number;
  };
  clips_produced: number;
  clips_approved: number;
  cost_per_clip: number | null;
  cost_per_approved_clip: number | null;
  projected_monthly_usd: number;
  daily: DailyCost[];
  by_streamer: CostStreamer[];
}

export interface HealthStatus {
  status: string;
  environment: string;
  database_connected: boolean;
  storage_r2_healthy: boolean;
  scratch_disk_healthy: boolean;
  workers_active: number;
  auto_post_enabled: boolean;
  blockers: string[];
}

export interface PlatformStreamerStatus {
  streamer_id: number;
  display_name: string;
  platform: 'twitch' | 'tiktok' | 'youtube' | string;
  live_status: 'live' | 'offline';
  recording: boolean;
  recording_since: string | null;
  processing_segments: number;
  clips_ready: number;
  stalled: boolean;
  failed_captures: number;
  failed_transcriptions: number;
  failed_renders: number;
  failed_or_stalled: boolean;
  last_capture_at: string | null;
}

export interface PlatformStatus {
  generated_at: string;
  status: 'operational' | 'attention';
  streamers_total: number;
  live_streamers: number;
  offline_streamers: number;
  recording_streamers: number;
  processing_segments: number;
  clips_ready: number;
  stalled_captures: number;
  failed_captures: number;
  failed_transcriptions: number;
  failed_renders: number;
  failed_or_stalled: number;
  last_successful_capture_at: string | null;
  streamers: PlatformStreamerStatus[];
  notice: { note: string; updated_at: string | null };
}

export interface OperationsScorecard {
  generated_at: string;
  signups: { total: number; reached_first_clip: number; rate: number | null };
  payment_proofs: {
    approved_count: number;
    pending_count: number;
    avg_approval_minutes: number | null;
    median_approval_minutes: number | null;
  };
  failures: {
    failed_captures_7d: number;
    failed_captures_total: number;
    failed_transcriptions_7d: number;
    failed_transcriptions_total: number;
    failed_renders_7d: number;
    failed_renders_total: number;
    legacy_render_errors: number;
  };
  trial_conversion: { trial_users: number; converted: number; rate: number | null };
  support_issues: {
    total: number;
    open: number;
    by_category: { category: string; count: number; open: number }[];
  };
  billing: {
    active_subscriptions: number;
    past_due_subscriptions: number;
    collected_this_month_ngn: number;
    estimated_mrr_ngn: number;
    currency: string;
  };
}

export interface StalledCaptureItem {
  streamer_id: number;
  streamer_name: string;
  platform: string;
  channel_url: string;
  live_since: string | null;
  last_segment_at: string | null;
  quiet_minutes: number;
  threshold_minutes: number;
}

export interface FailedSegmentItem {
  segment_id: number;
  session_id: number;
  streamer_id: number;
  streamer_name: string;
  platform: string;
  error_message: string;
  created_at: string | null;
}

export interface FailedRenderItem {
  candidate_id: number;
  segment_id: number;
  status: string;
  retired: boolean;
  streamer_id: number;
  streamer_name: string;
  platform: string;
  error_message: string;
  failed_at: string | null;
  attempts: number;
}

export interface OperationsFailureQueue {
  generated_at: string;
  stalled_captures: StalledCaptureItem[];
  failed_captures: FailedSegmentItem[];
  failed_transcriptions: FailedSegmentItem[];
  failed_renders: FailedRenderItem[];
}

export interface SupportIssue {
  id: number;
  category: string;
  summary: string;
  detail: string | null;
  user_email: string | null;
  status: 'open' | 'resolved';
  created_by: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface AiModelSettings {
  router_enabled: boolean;
  groq_enabled?: boolean;
  fastrouter_enabled?: boolean;
  openrouter_enabled?: boolean;
  primary_provider: '9router' | 'groq' | 'fastrouter' | 'openrouter';
  router_model_id: string;
  groq_model_id: string;
  fastrouter_model_id?: string;
  openrouter_model_id?: string;
  router_available: boolean;
  groq_available: boolean;
  fastrouter_available?: boolean;
  openrouter_available?: boolean;
}

export type AccessType = 'standard' | 'trial';

export interface UserProfile {
  id: number;
  username: string;
  email: string;
  is_active: boolean;
  is_admin: boolean;
  created_at: string;
  streamer_ids: number[];

  // Access terms. Present on the admin list; may be null on /me.
  access_type?: AccessType | null;
  access_expires_at?: string | null;
  access_seconds_remaining?: number | null;
  access_expired?: boolean;
  access_note?: string | null;

  // Derived from recorded activity. Present on the admin list only.
  last_login_at?: string | null;
  last_seen_at?: string | null;
  clips_downloaded?: number;
  clips_viewed?: number;
  login_count?: number;

  // Signed-in browsers currently allowed for this account (admin list only).
  active_devices?: number;
}

export interface DeviceSession {
  id: number;
  label?: string | null;
  user_agent?: string | null;
  ip_address?: string | null;
  first_seen_at: string;
  last_seen_at: string;
  is_current: boolean;
}

export interface ActivityEvent {
  id: number;
  action: string;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export interface SegmentSearchItem {
  id: number;
  session_id: number;
  sequence_num: number;
  streamer_id: number;
  streamer_name: string;
  streamer_handle: string;
  start_time: string;
  end_time?: string | null;
  duration_seconds: number;
  status: string;
  disk_bytes: number;
  transcript_text: string;
  snippet: string;
  match_offset_sec?: number | null;
  on_disk: boolean;
}

export interface DailyAnalyticsDay {
  date: string;
  clips_downloaded: number;
  clips_viewed: number;
  visits: number;
  logins: number;
  active_clippers: number;
}

export interface ClipperAnalyticsRow {
  user_id: number;
  username: string;
  email: string;
  is_admin: boolean;
  is_active: boolean;
  today_downloaded: number;
  today_viewed: number;
  yesterday_downloaded: number;
  yesterday_viewed: number;
  period_downloaded: number;
  period_viewed: number;
  period_visits: number;
  last_seen_at: string | null;
}

export interface DailyAnalyticsResponse {
  days: number;
  today: string;
  yesterday: string;
  summary: {
    today_downloaded: number;
    today_viewed: number;
    today_active_clippers: number;
    yesterday_downloaded: number;
    yesterday_viewed: number;
    period_downloaded: number;
    period_viewed: number;
    total_clippers: number;
  };
  daily: DailyAnalyticsDay[];
  clippers: ClipperAnalyticsRow[];
}

export interface ClipperUsageRow {
  user_id: number;
  username: string;
  email: string;
  is_admin: boolean;
  clips_downloaded: number;
  clips_viewed: number;
  clips_approved: number;
  active_days: number;
  last_seen_at: string | null;
  streamer_ids: number[];
}

export interface ClipperUsageResponse {
  window_days: number;
  generated_at: string;
  total_clips_downloaded: number;
  active_clippers: number;
  rows: ClipperUsageRow[];
}

/* ── Billing ─────────────────────────────────────────────── */
export interface BillingPlan {
  code: string;
  name: string;
  price: string;
  currency: string;
  included_streamers: number;
  streamer_changes_per_month: number;
  payment_link: string | null;
  purchasable: boolean;
  billing: 'prepaid' | 'recurring';
  period_days: number;
}

export interface BillingAddon {
  code: string;
  name: string;
  price: string;
  currency: string;
  interval: string;
  period_days: number | null;
  payment_link: string | null;
  purchasable: boolean;
}

export interface BillingPlansResponse {
  currency: string;
  plans: BillingPlan[];
}

export type PaymentProofStatus = 'pending' | 'approved' | 'rejected';

export interface PaymentProof {
  id: number;
  user_id: number;
  username?: string | null;
  email?: string | null;
  item_type: 'plan' | 'addon';
  item_code: string;
  item_name: string;
  amount: string;
  currency: string;
  transaction_ref: string;
  note: string | null;
  has_screenshot: boolean;
  proof_filename?: string | null;
  screenshot_url?: string | null;
  status: PaymentProofStatus;
  admin_note: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  subscription_id: number | null;
  created_at: string;
}

export interface AdminPaymentLinkPlan {
  item_type: 'plan';
  code: string;
  name: string;
  price: string;
  currency: string;
  included_streamers: number;
  streamer_changes_per_month: number;
  plan_version_id: number;
  payment_link: string | null;
  purchasable: boolean;
  billing: 'prepaid' | 'recurring';
  period_days: number;
  success_url: string;
  failure_url: string;
}

export interface AdminPaymentLinkAddon {
  item_type: 'addon';
  code: string;
  name: string;
  price: string;
  currency: string;
  interval: string;
  period_days: number | null;
  addon_id: number;
  is_active: boolean;
  payment_link: string | null;
  purchasable: boolean;
  success_url: string;
  failure_url: string;
}

export interface AdminPaymentLinksResponse {
  currency: string;
  period_days: number;
  plans: AdminPaymentLinkPlan[];
  addons: AdminPaymentLinkAddon[];
}

export interface BillingAllowance {
  included_plan: number;
  paid_addon: number;
  referral: number;
  admin: number;
  trial?: number;
  total: number;
}

export interface ReplacementWindow {
  limit: number;
  used: number;
  remaining: number;
  period: 'month' | 'subscription' | string;
  period_start: string | null;
  period_end: string | null;
}

export interface MySubscription {
  plan: string | null;
  status: string | null;
  amount: string | null;
  currency: string;
  next_charge_at: string | null;
  price_locked_until: string | null;
  manual_renewal: boolean;
  cancel_at_period_end: boolean;
  allowance: BillingAllowance;
  access_type?: AccessType | null;
  access_expires_at?: string | null;
  access_seconds_remaining?: number | null;
  access_expired?: boolean;
  replacement?: ReplacementWindow;
}

export interface CatalogChannel {
  id: number;
  platform: 'twitch' | 'tiktok' | 'youtube' | string;
  channel_id: string;
  channel_url: string;
  display_name: string;
  live_status?: string | null;
  is_monitored?: boolean;
  selected: boolean;
}

export interface CatalogCreator {
  creator_key: string;
  display_name: string;
  avatar_url?: string | null;
  platforms: string[];
  channels: CatalogChannel[];
  streamer_ids: number[];
  is_live: boolean;
  selected: boolean;
  selected_streamer_ids: number[];
}

export interface StreamerCatalogResponse {
  creators: CatalogCreator[];
  allowance: { total: number; used: number; remaining: number };
  replacement: ReplacementWindow;
  trial_locked?: boolean;
  selected?: boolean;
  replaced?: boolean;
  creator_key?: string;
  streamer_ids?: number[];
}

export interface StreamerRequest {
  id: number;
  user_id: number;
  username?: string;
  streamer_name: string;
  platform: string | null;
  channel_hint: string | null;
  note: string | null;
  status: 'pending' | 'resolved' | 'rejected';
  admin_note: string | null;
  resolved_streamer_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface BillingTransaction {
  id: number;
  date: string;
  amount: string;
  currency: string;
  status: string;
  description: string | null;
  receipt_url: string | null;
}

export interface ReferralReward {
  slots: number;
  status: string;
  starts_at: string;
  expires_at: string | null;
}

export interface ReferralProgress {
  code: string;
  link: string;
  referred: number;
  qualified: number;
  required_for_reward: number;
  towards_next_reward: number;
  rewards_earned: number;
  reward_days: number;
  rewards: ReferralReward[];
}
