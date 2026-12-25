import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Clock,
  CreditCard,
  FileWarning,
  Loader2,
  MessageSquare,
  Receipt,
  RefreshCw,
  Save,
  Timer,
  Users,
} from 'lucide-react';
import { api } from '../api';
import type {
  OperationsFailureQueue,
  OperationsScorecard,
  SupportIssue,
} from '../types';
import {
  Badge,
  PageHeader,
  SectionTitle,
  btnGhost,
  btnPrimary,
  cardCls,
  inputCls,
  labelCls,
  selectCls,
  textareaCls,
} from '../ui';
import { relativeTime } from '../format';

const CATEGORY_LABELS: Record<string, string> = {
  payment_access: 'Payment / access',
  capture_clips: 'Capture / clips',
  streamer_request: 'Streamer request',
  billing_refund: 'Billing / refund',
  other: 'Other',
};

const formatMinutes = (minutes: number | null): string => {
  if (minutes === null || minutes === undefined) return 'No data';
  if (minutes < 1) return '<1 min';
  if (minutes < 60) return `${Math.round(minutes)} min`;
  const hours = Math.floor(minutes / 60);
  const mins = Math.round(minutes % 60);
  if (hours < 24) return mins ? `${hours}h ${mins}m` : `${hours}h`;
  const days = Math.floor(hours / 24);
  const rem = hours % 24;
  return rem ? `${days}d ${rem}h` : `${days}d`;
};

const formatPercent = (rate: number | null): string => {
  if (rate === null || rate === undefined) return '—';
  return `${Math.round(rate * 1000) / 10}%`;
};

const formatWhen = (iso: string | null) => {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString();
};

const EmptyRow: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p className="px-4 py-5 text-xs text-faint">{children}</p>
);

const FailureSection: React.FC<{
  title: string;
  count: number;
  children: React.ReactNode;
}> = ({ title, count, children }) => (
  <div className={`${cardCls} overflow-hidden`}>
    <div className="flex items-center justify-between border-b border-line px-4 py-3">
      <h3 className="text-xs font-bold uppercase tracking-wide text-dim">{title}</h3>
      <Badge tone={count > 0 ? 'warn' : 'neutral'}>{count}</Badge>
    </div>
    <div className="max-h-72 divide-y divide-line overflow-y-auto">{children}</div>
  </div>
);

export const OperationsView: React.FC = () => {
  const [scorecard, setScorecard] = useState<OperationsScorecard | null>(null);
  const [failures, setFailures] = useState<OperationsFailureQueue | null>(null);
  const [issues, setIssues] = useState<SupportIssue[]>([]);
  const [issueFilter, setIssueFilter] = useState<'all' | 'open' | 'resolved'>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [noticeDraft, setNoticeDraft] = useState('');
  const [noticeUpdatedAt, setNoticeUpdatedAt] = useState<string | null>(null);
  const [noticeSaving, setNoticeSaving] = useState(false);
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);

  const [formCategory, setFormCategory] = useState('payment_access');
  const [formSummary, setFormSummary] = useState('');
  const [formDetail, setFormDetail] = useState('');
  const [formEmail, setFormEmail] = useState('');
  const [issueSaving, setIssueSaving] = useState(false);

  const loadIssues = useCallback(async (filter: 'all' | 'open' | 'resolved') => {
    const rows = await api.adminSupportIssues(filter);
    setIssues(rows);
  }, []);

  const loadOperations = useCallback(async () => {
    setError(null);
    const [scorecardRes, failuresRes, issuesRes] = await Promise.allSettled([
      api.adminScorecard(),
      api.adminFailureQueue(),
      api.adminSupportIssues(issueFilter),
    ]);
    if (scorecardRes.status === 'fulfilled') setScorecard(scorecardRes.value);
    if (failuresRes.status === 'fulfilled') setFailures(failuresRes.value);
    if (issuesRes.status === 'fulfilled') setIssues(issuesRes.value);
    const rejected = [scorecardRes, failuresRes, issuesRes].find((r) => r.status === 'rejected');
    if (rejected && rejected.status === 'rejected') {
      setError(String((rejected.reason as any)?.message || 'Could not load operations data.'));
    }
    setLoading(false);
  }, [issueFilter]);

  useEffect(() => {
    loadOperations();
  }, [loadOperations]);

  useEffect(() => {
    let alive = true;
    api
      .adminGetStatusNotice()
      .then((data) => {
        if (!alive) return;
        setNoticeDraft(data.note || '');
        setNoticeUpdatedAt(data.updated_at);
      })
      .catch(() => {
        /* surfaced by the main load */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') loadOperations();
    }, 30000);
    return () => clearInterval(timer);
  }, [loadOperations]);

  const saveNotice = async () => {
    setNoticeSaving(true);
    setNoticeMessage(null);
    try {
      const saved = await api.adminSetStatusNotice(noticeDraft);
      setNoticeDraft(saved.note || '');
      setNoticeUpdatedAt(saved.updated_at);
      setNoticeMessage('Status note saved.');
    } catch (err: any) {
      setNoticeMessage(String(err?.message || 'Could not save the status note.'));
    } finally {
      setNoticeSaving(false);
    }
  };

  const submitIssue = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formSummary.trim()) return;
    setIssueSaving(true);
    setError(null);
    try {
      await api.adminCreateSupportIssue({
        category: formCategory,
        summary: formSummary.trim(),
        detail: formDetail.trim() || undefined,
        user_email: formEmail.trim() || undefined,
      });
      setFormSummary('');
      setFormDetail('');
      setFormEmail('');
      await loadOperations();
    } catch (err: any) {
      setError(String(err?.message || 'Could not log the issue.'));
    } finally {
      setIssueSaving(false);
    }
  };

  const toggleIssue = async (issue: SupportIssue) => {
    try {
      await api.adminUpdateSupportIssue(issue.id, {
        status: issue.status === 'open' ? 'resolved' : 'open',
      });
      await loadIssues(issueFilter);
      const scoreRes = await api.adminScorecard().catch(() => null);
      if (scoreRes) setScorecard(scoreRes);
    } catch (err: any) {
      setError(String(err?.message || 'Could not update the issue.'));
    }
  };

  const s = scorecard;
  const totalFailures7d = s
    ? s.failures.failed_captures_7d +
      s.failures.failed_transcriptions_7d +
      s.failures.failed_renders_7d
    : 0;
  const topIssue = s?.support_issues.by_category[0];

  return (
    <div className="space-y-7">
      <PageHeader
        icon={ClipboardList}
        eyebrow="Admin"
        title="Operations"
        subtitle="One place for the scorecard, capture and render failures, support issue notes and the public status note."
        actions={
          <button type="button" onClick={() => loadOperations()} className={btnGhost}>
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        }
      />

      {error && (
        <div className={`${cardCls} border-rose-500/30 bg-rose-500/[0.06] px-4 py-3 text-xs text-rose-300`}>
          {error}
        </div>
      )}

      {/* Scorecard */}
      <section className="space-y-3">
        <SectionTitle>Scorecard</SectionTitle>
        {loading && !s ? (
          <div className={`${cardCls} flex items-center gap-2 p-6 text-xs text-dim`}>
            <Loader2 className="h-4 w-4 animate-spin" /> Loading scorecard…
          </div>
        ) : s ? (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <div className={`${cardCls} p-5`}>
              <div className="flex items-start justify-between">
                <span className="text-xs font-medium text-dim">Signups reaching first clip</span>
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-accent/30 bg-accent/15 text-accent">
                  <Users className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-4 font-display text-2xl font-bold text-white">
                {s.signups.reached_first_clip} / {s.signups.total}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">
                {formatPercent(s.signups.rate)} opened or downloaded at least one clip.
              </p>
            </div>

            <div className={`${cardCls} p-5`}>
              <div className="flex items-start justify-between">
                <span className="text-xs font-medium text-dim">Proof submitted → approved</span>
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-amber-500/25 bg-amber-500/10 text-amber-500">
                  <Timer className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-4 font-display text-2xl font-bold text-white">
                {formatMinutes(s.payment_proofs.avg_approval_minutes)}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">
                Average across {s.payment_proofs.approved_count} approved
                {s.payment_proofs.median_approval_minutes !== null
                  ? ` · median ${formatMinutes(s.payment_proofs.median_approval_minutes)}`
                  : ''}
                {s.payment_proofs.pending_count > 0
                  ? ` · ${s.payment_proofs.pending_count} pending`
                  : ''}
              </p>
            </div>

            <div className={`${cardCls} p-5`}>
              <div className="flex items-start justify-between">
                <span className="text-xs font-medium text-dim">Failures (last 7 days)</span>
                <span
                  className={`flex h-8 w-8 items-center justify-center rounded-lg border ${
                    totalFailures7d > 0
                      ? 'border-danger/25 bg-danger/10 text-danger'
                      : 'border-ok/25 bg-ok/10 text-ok'
                  }`}
                >
                  <AlertTriangle className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-4 font-display text-2xl font-bold text-white">{totalFailures7d}</div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">
                {s.failures.failed_captures_7d} capture · {s.failures.failed_transcriptions_7d}{' '}
                transcript · {s.failures.failed_renders_7d} render
              </p>
            </div>

            <div className={`${cardCls} p-5`}>
              <div className="flex items-start justify-between">
                <span className="text-xs font-medium text-dim">Trial → paid</span>
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-ok/25 bg-ok/10 text-ok">
                  <CreditCard className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-4 font-display text-2xl font-bold text-white">
                {s.trial_conversion.converted} / {s.trial_conversion.trial_users}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">
                {formatPercent(s.trial_conversion.rate)} of trial accounts reached a paid plan.
              </p>
            </div>

            <div className={`${cardCls} p-5`}>
              <div className="flex items-start justify-between">
                <span className="text-xs font-medium text-dim">Most common support issue</span>
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-sky-500/25 bg-sky-500/10 text-sky-500">
                  <MessageSquare className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-4 truncate font-display text-lg font-bold text-white">
                {topIssue ? CATEGORY_LABELS[topIssue.category] || topIssue.category : 'None logged'}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-faint">
                {topIssue
                  ? `${topIssue.count} logged · ${topIssue.open} open`
                  : 'Log real issues below as they come in.'}
              </p>
            </div>
          </div>
        ) : null}

        {s && s.billing && (
          <div className={`${cardCls} flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-xs text-dim`}>
            <span className="inline-flex items-center gap-1.5">
              <Receipt className="h-3.5 w-3.5 text-tally" />
              Active subscriptions: <strong className="text-white">{s.billing.active_subscriptions}</strong>
            </span>
            <span>
              Collected this month:{' '}
              <strong className="text-white">
                ₦{Number(s.billing.collected_this_month_ngn || 0).toLocaleString('en-NG')}
              </strong>
            </span>
            <span>
              Support issues: <strong className="text-white">{s.support_issues.open}</strong> open of{' '}
              {s.support_issues.total}
            </span>
          </div>
        )}
      </section>

      {/* Failure queue */}
      <section className="space-y-3">
        <SectionTitle>Failure queue</SectionTitle>
        {failures ? (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <FailureSection title="Stalled captures" count={failures.stalled_captures.length}>
              {failures.stalled_captures.length === 0 ? (
                <EmptyRow>No live captures are quiet past the alert threshold.</EmptyRow>
              ) : (
                failures.stalled_captures.map((row) => (
                  <div key={row.streamer_id} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-white">{row.streamer_name}</span>
                      <Badge tone="warn">{row.quiet_minutes}m quiet</Badge>
                    </div>
                    <p className="mt-1 text-[11px] text-dim">
                      Live since {formatWhen(row.live_since)} · last segment{' '}
                      {row.last_segment_at ? relativeTime(row.last_segment_at) : 'never'} (threshold{' '}
                      {row.threshold_minutes}m)
                    </p>
                  </div>
                ))
              )}
            </FailureSection>

            <FailureSection title="Failed captures" count={failures.failed_captures.length}>
              {failures.failed_captures.length === 0 ? (
                <EmptyRow>No failed capture segments.</EmptyRow>
              ) : (
                failures.failed_captures.map((row) => (
                  <div key={row.segment_id} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-white">{row.streamer_name}</span>
                      <span className="text-[10px] text-faint">
                        Segment #{row.segment_id} · {relativeTime(row.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 break-words text-[11px] text-dim">{row.error_message}</p>
                  </div>
                ))
              )}
            </FailureSection>

            <FailureSection
              title="Failed transcriptions"
              count={failures.failed_transcriptions.length}
            >
              {failures.failed_transcriptions.length === 0 ? (
                <EmptyRow>No failed transcription segments.</EmptyRow>
              ) : (
                failures.failed_transcriptions.map((row) => (
                  <div key={row.segment_id} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-white">{row.streamer_name}</span>
                      <span className="text-[10px] text-faint">
                        Segment #{row.segment_id} · {relativeTime(row.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 break-words text-[11px] text-dim">{row.error_message}</p>
                  </div>
                ))
              )}
            </FailureSection>

            <FailureSection title="Failed renders" count={failures.failed_renders.length}>
              {failures.failed_renders.length === 0 ? (
                <EmptyRow>No failed clip renders.</EmptyRow>
              ) : (
                failures.failed_renders.map((row) => (
                  <div key={row.candidate_id} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-white">
                        {row.streamer_name} · Candidate #{row.candidate_id}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <Badge tone="warn">{row.attempts} tries</Badge>
                        {row.retired && <Badge tone="danger">Retired</Badge>}
                      </div>
                    </div>
                    <p className="mt-1 break-words text-[11px] text-dim">{row.error_message}</p>
                    <p className="mt-1 text-[10px] text-faint">
                      Failed {relativeTime(row.failed_at)}
                    </p>
                  </div>
                ))
              )}
            </FailureSection>
          </div>
        ) : (
          <div className={`${cardCls} flex items-center gap-2 p-6 text-xs text-dim`}>
            <Loader2 className="h-4 w-4 animate-spin" /> Loading failure queue…
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,0.75fr)]">
        {/* Support issue log */}
        <section className="space-y-3">
          <SectionTitle
            right={
              <div className="flex items-center gap-1">
                {(['all', 'open', 'resolved'] as const).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    onClick={() => setIssueFilter(filter)}
                    className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold capitalize transition-colors ${
                      issueFilter === filter
                        ? 'bg-accent/20 text-white'
                        : 'text-dim hover:text-white'
                    }`}
                  >
                    {filter}
                  </button>
                ))}
              </div>
            }
          >
            Support issue log
          </SectionTitle>

          <form onSubmit={submitIssue} className={`${cardCls} space-y-3 p-4`}>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className={labelCls} htmlFor="issue-category">
                  Category
                </label>
                <select
                  id="issue-category"
                  value={formCategory}
                  onChange={(e) => setFormCategory(e.target.value)}
                  className={`${selectCls} w-full`}
                >
                  {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className={labelCls} htmlFor="issue-email">
                  Clipper email (optional)
                </label>
                <input
                  id="issue-email"
                  type="email"
                  value={formEmail}
                  onChange={(e) => setFormEmail(e.target.value)}
                  className={inputCls}
                  placeholder="name@example.com"
                />
              </div>
            </div>
            <div>
              <label className={labelCls} htmlFor="issue-summary">
                What came in
              </label>
              <input
                id="issue-summary"
                value={formSummary}
                onChange={(e) => setFormSummary(e.target.value)}
                className={inputCls}
                placeholder="Short summary of the support issue"
                required
              />
            </div>
            <div>
              <label className={labelCls} htmlFor="issue-detail">
                Details and resolution (optional)
              </label>
              <textarea
                id="issue-detail"
                rows={2}
                value={formDetail}
                onChange={(e) => setFormDetail(e.target.value)}
                className={textareaCls}
                placeholder="What was checked, what fixed it, or what is still open"
              />
            </div>
            <button type="submit" disabled={issueSaving || !formSummary.trim()} className={btnPrimary}>
              {issueSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <ClipboardList className="h-4 w-4" />}
              Log issue
            </button>
          </form>

          <div className={`${cardCls} divide-y divide-line overflow-hidden`}>
            {issues.length === 0 ? (
              <EmptyRow>No support issues logged for this filter.</EmptyRow>
            ) : (
              issues.map((issue) => (
                <div key={issue.id} className="flex items-start gap-3 px-4 py-3.5">
                  <button
                    type="button"
                    onClick={() => toggleIssue(issue)}
                    className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border transition-colors ${
                      issue.status === 'resolved'
                        ? 'border-ok/30 bg-ok/10 text-ok'
                        : 'border-line bg-ink text-faint hover:text-white'
                    }`}
                    title={issue.status === 'open' ? 'Mark resolved' : 'Reopen issue'}
                    aria-label={issue.status === 'open' ? 'Mark resolved' : 'Reopen issue'}
                  >
                    {issue.status === 'resolved' ? (
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    ) : (
                      <Clock className="h-3.5 w-3.5" />
                    )}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-white">{issue.summary}</span>
                      <Badge tone={issue.status === 'resolved' ? 'ok' : 'warn'}>
                        {issue.status}
                      </Badge>
                    </div>
                    <p className="mt-1 text-[11px] text-dim">
                      {CATEGORY_LABELS[issue.category] || issue.category}
                      {issue.user_email ? ` · ${issue.user_email}` : ''} ·{' '}
                      {relativeTime(issue.created_at)}
                      {issue.resolved_at ? ` · resolved ${relativeTime(issue.resolved_at)}` : ''}
                    </p>
                    {issue.detail && (
                      <p className="mt-1 whitespace-pre-line text-[11px] leading-relaxed text-dim">
                        {issue.detail}
                      </p>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Status notice */}
        <section className="space-y-3">
          <SectionTitle>Public status note</SectionTitle>
          <div className={`${cardCls} space-y-3 p-4`}>
            <p className="text-xs leading-relaxed text-dim">
              This note appears on the public Status page and on every clipper&apos;s Overview. Use it
              for known issues, planned maintenance or a short recovery update. Leave it blank to
              remove the note.
            </p>
            <textarea
              rows={6}
              value={noticeDraft}
              onChange={(e) => {
                setNoticeDraft(e.target.value);
                setNoticeMessage(null);
              }}
              className={textareaCls}
              placeholder="Example: We are seeing slower clip delivery for TikTok captures while we check a capture issue. Downloaded clips and existing recordings are unaffected."
              maxLength={2000}
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[10px] text-faint">
                {noticeUpdatedAt
                  ? `Last saved ${relativeTime(noticeUpdatedAt)}`
                  : 'No note saved yet'}
              </span>
              <button
                type="button"
                onClick={saveNotice}
                disabled={noticeSaving}
                className={btnPrimary}
              >
                {noticeSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                Save note
              </button>
            </div>
            {noticeMessage && (
              <p className="text-[11px] text-dim">{noticeMessage}</p>
            )}
          </div>

          <div className={`${cardCls} flex items-start gap-2.5 p-4 text-[11px] leading-relaxed text-dim`}>
            <FileWarning className="mt-0.5 h-4 w-4 shrink-0 text-tally" />
            <div>
              <p className="font-semibold text-white">What the scorecard counts</p>
              <p className="mt-1">
                First clip means a signed-up clipper opened or downloaded at least one clip. Proof time
                is from submission to admin approval. Failures use the last 7 days and link to the
                queue above. Support issues come only from what you log here.
              </p>
            </div>
          </div>
        </section>
      </div>

      {s && (
        <p className="flex items-center gap-1.5 text-[10px] text-faint">
          <Activity className="h-3 w-3" /> Generated {formatWhen(s.generated_at)}
          {failures ? ` · failures checked ${relativeTime(failures.generated_at)}` : ''}
        </p>
      )}
    </div>
  );
};
