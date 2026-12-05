/** Shared AI virality-score helpers used across the review and collections views. */

/** Colour tone for a score (0–100): green = strong, lime = good, amber = borderline, rose = weak. */
export const scoreTone = (score: number): string =>
  score >= 85
    ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
    : score >= 75
      ? 'bg-lime-500/10 text-lime-300 border-lime-500/30'
      : score >= 65
        ? 'bg-amber-500/10 text-amber-300 border-amber-500/30'
        : 'bg-rose-500/10 text-rose-300 border-rose-500/30';

/** Minimum-score filter. Anything at/above the picked bar is kept. */
export type ScoreFilterKey = 'all' | '85' | '75' | '65' | 'low';

export const SCORE_FILTERS: { key: ScoreFilterKey; label: string }[] = [
  { key: 'all', label: 'Any score' },
  { key: '85', label: '85+ · elite' },
  { key: '75', label: '75+ · strong' },
  { key: '65', label: '65+ · passable' },
  { key: 'low', label: 'Under 65 · weak' },
];

export const matchesScoreFilter = (score: number | undefined, key: ScoreFilterKey): boolean => {
  if (key === 'all') return true;
  if (typeof score !== 'number') return false;
  if (key === '85') return score >= 85;
  if (key === '75') return score >= 75;
  if (key === '65') return score >= 65;
  return score < 65;
};
