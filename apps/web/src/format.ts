/**
 * Small, dependency-free formatters for access and activity timestamps.
 *
 * Everything is handled in local time and falls back to a dash rather than
 * "Invalid Date" so a missing or malformed value never breaks a row.
 */

export function relativeTime(iso?: string | null): string {
  if (!iso) return 'never';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '—';

  const diffMs = Date.now() - then;
  if (diffMs < 0) {
    // Future timestamps are only used for "expires in", handled separately.
    return new Date(iso).toLocaleDateString();
  }

  const minutes = Math.floor(diffMs / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m ago`;

  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;

  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;

  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** Compact countdown for a trial that has seconds left. */
export function timeLeft(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return 'no expiry';
  if (seconds <= 0) return 'expired';

  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);

  if (hours >= 48) return `${Math.floor(hours / 24)}d left`;
  if (hours >= 1) return `${hours}h ${minutes ? `${minutes}m ` : ''}left`;
  return `${Math.max(minutes, 1)}m left`;
}

/** Plain-language labels for the activity trail. */
const ACTION_LABELS: Record<string, string> = {
  'auth.login_success': 'Logged in',
  'auth.login_failed': 'Failed login attempt',
  'auth.logout': 'Logged out',
  'auth.trial_expired': 'Trial ended',
  'auth.visit': 'Visited the site',
  'clip.viewed': 'Opened a clip',
  'clip.downloaded': 'Downloaded a clip',
  'clip.approved': 'Approved a clip',
  'clip.rejected': 'Rejected a clip',
  'clip.headline_edited': 'Edited a headline',
  'streamer.viewed': 'Viewed a streamer',
  'admin.clipper_created': 'Created a clipper account',
  'admin.clipper_deleted': 'Deleted a clipper account',
  'admin.grant_changed': 'Changed access terms',
};

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] || action.replace(/[._]/g, ' ');
}
