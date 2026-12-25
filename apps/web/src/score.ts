/** Shared AI virality-score helpers used across the review and collections views. */

/** Colour tone for a score (0–100): green = strong, lime = good, amber = borderline, rose = weak. */
export const scoreTone = (score: number): string =>
  score >= 85
    ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
    : score >= 75
      ? 'bg-lime-50 text-lime-800 border-lime-200'
      : score >= 65
        ? 'bg-amber-50 text-amber-800 border-amber-200'
        : 'bg-rose-50 text-rose-800 border-rose-200';

/** Minimum-score filter. Anything at/above the picked bar is kept. */
export type ScoreFilterKey = 'all' | '90' | '85' | '75' | '65' | 'low';

export const SCORE_FILTERS: { key: ScoreFilterKey; label: string }[] = [
  { key: 'all', label: 'Any score' },
  { key: '90', label: '90+ · viral' },
  { key: '85', label: '85+ · elite' },
  { key: '75', label: '75+ · strong' },
  { key: '65', label: '65+ · passable' },
  { key: 'low', label: 'Under 65 · weak' },
];

export const matchesScoreFilter = (score: number | undefined, key: ScoreFilterKey): boolean => {
  if (key === 'all') return true;
  if (typeof score !== 'number') return false;
  if (key === '90') return score >= 90;
  if (key === '85') return score >= 85;
  if (key === '75') return score >= 75;
  if (key === '65') return score >= 65;
  return score < 65;
};

/** Ready-to-Post score filter. */
export type PostingScoreFilterKey = 'all' | '90' | '85' | '75';

export const POSTING_SCORE_FILTERS: { key: PostingScoreFilterKey; label: string }[] = [
  { key: 'all', label: 'Any posting score' },
  { key: '90', label: 'Posting 90+ · top' },
  { key: '85', label: 'Posting 85+ · high' },
  { key: '75', label: 'Posting 75+ · good' },
];

export const matchesPostingScoreFilter = (
  readyScore: number | undefined,
  key: PostingScoreFilterKey,
): boolean => {
  if (key === 'all') return true;
  if (typeof readyScore !== 'number') return false;
  if (key === '90') return readyScore >= 90;
  if (key === '85') return readyScore >= 85;
  return readyScore >= 75;
};
