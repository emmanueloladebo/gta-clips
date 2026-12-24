import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Copy,
  CreditCard,
  Image as ImageIcon,
  Link2,
  Loader2,
  Plus,
  Save,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import { useFeedback } from '../feedback';
import {
  AdminPaymentLinkAddon,
  AdminPaymentLinkPlan,
  AdminPaymentLinksResponse,
  PaymentProof,
} from '../types';
import { Badge, PageHeader, SectionTitle, cardCls, insetCls, inputCls, selectCls, btnPrimary, btnGhost } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Admin billing: revenue snapshot, customer billing rows, manual grants and
   price publishing. Price changes create a new immutable plan version, so an
   existing customer's amount is never rewritten.
   ───────────────────────────────────────────────────────────── */

interface Overview {
  active_subscriptions: number;
  past_due_subscriptions: number;
  collected_this_month_ngn: number;
  estimated_mrr_ngn: number;
  currency: string;
}

interface UserRow {
  id: number;
  username: string;
  email: string;
  is_admin: boolean;
  clips_downloaded: number;
}

const naira = (v: number | string): string => {
  const n = Number(v);
  return Number.isFinite(n) ? `₦${n.toLocaleString('en-NG')}` : String(v);
};

export const AdminBillingView: React.FC = () => {
  const feedback = useFeedback();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [billingByUser, setBillingByUser] = useState<Record<number, any>>({});
  const [loading, setLoading] = useState(true);
  const [grantingFor, setGrantingFor] = useState<number | null>(null);
  const [grantReason, setGrantReason] = useState('');
  const [grantQty, setGrantQty] = useState(1);
  const [grantDays, setGrantDays] = useState(30);

  // Manual plan attachment (after an off-platform payment)
  const [attachDrafts, setAttachDrafts] = useState<
    Record<number, { plan_code: string; duration_days: string; note: string }>
  >({});
  const [attachingFor, setAttachingFor] = useState<number | null>(null);

  // Price editor
  const [plans, setPlans] = useState<
    { code: string; name: string; price: string; included_streamers?: number }[]
  >([]);
  const [newPrice, setNewPrice] = useState('');
  const [pricePlan, setPricePlan] = useState('');
  const [publishing, setPublishing] = useState(false);

  // Direct Bachs payment links and their per-product callbacks
  const [paymentLinks, setPaymentLinks] = useState<AdminPaymentLinksResponse | null>(null);
  const [linkDrafts, setLinkDrafts] = useState<Record<string, string>>({});
  const linkServerRef = useRef<Record<string, string>>({});
  const [savingLink, setSavingLink] = useState<string | null>(null);

  // Payment proof review queue
  const [proofs, setProofs] = useState<PaymentProof[]>([]);
  const [proofFilter, setProofFilter] = useState<'pending' | 'all' | 'approved' | 'rejected'>('pending');
  const [proofDurations, setProofDurations] = useState<Record<number, string>>({});
  const [proofNotes, setProofNotes] = useState<Record<number, string>>({});
  const [reviewingId, setReviewingId] = useState<number | null>(null);
  const [screenshotUrls, setScreenshotUrls] = useState<Record<number, string>>({});
  const screenshotUrlsRef = useRef<Record<number, string>>({});
  const [loadingScreenshot, setLoadingScreenshot] = useState<number | null>(null);

  const load = async () => {
    const [ov, userList, linkData, proofData] = await Promise.allSettled([
      api.adminBillingOverview(),
      api.getUsers(),
      api.adminPaymentLinks(),
      api.adminListPaymentProofs(),
    ]);
    if (ov.status === 'fulfilled') setOverview(ov.value);
    if (linkData.status === 'fulfilled') {
      const data = linkData.value;
      setPaymentLinks(data);
      setPlans(
        data.plans.map((p) => ({
          code: p.code,
          name: p.name,
          price: p.price,
          included_streamers: p.included_streamers,
        }))
      );
      setPricePlan((prev) => prev || data.plans[0]?.code || '');

      const rows = [...data.plans, ...data.addons];
      const previousServer = linkServerRef.current;
      const nextServer: Record<string, string> = {};
      for (const row of rows) {
        nextServer[`${row.item_type}:${row.code}`] = row.payment_link || '';
      }
      setLinkDrafts((prev) => {
        const next = { ...prev };
        for (const [key, value] of Object.entries(nextServer)) {
          // Keep an unsaved edit if the admin is typing; otherwise sync to the
          // server value (e.g. a new price version clears the old link).
          if (!(key in next) || next[key] === (previousServer[key] ?? '')) {
            next[key] = value;
          }
        }
        return next;
      });
      linkServerRef.current = nextServer;
    }
    if (proofData.status === 'fulfilled') setProofs(proofData.value);
    if (userList.status === 'fulfilled') {
      const rows = (userList.value as any[]).filter((u) => !u.is_admin);
      setUsers(rows);
      const details = await Promise.allSettled(rows.map((u) => api.adminUserBilling(u.id)));
      const map: Record<number, any> = {};
      details.forEach((d, i) => {
        if (d.status === 'fulfilled') map[rows[i].id] = d.value;
      });
      setBillingByUser(map);
    }
    setLoading(false);
  };

  useEffect(() => {
    load();
    return () => {
      Object.values(screenshotUrlsRef.current).forEach((url) => URL.revokeObjectURL(url));
      screenshotUrlsRef.current = {};
    };
  }, []);

  const grant = async (userId: number) => {
    if (!grantReason.trim()) {
      feedback.error('A reason is required for a manual grant.');
      return;
    }
    setGrantingFor(userId);
    try {
      await api.adminGrantEntitlement(userId, { quantity: grantQty, days: grantDays, reason: grantReason.trim() });
      feedback.success('Slots granted and recorded in the audit log.');
      setGrantReason('');
      await load();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not grant slots');
    } finally {
      setGrantingFor(null);
    }
  };

  const defaultPlanCode = plans[0]?.code || '';

  const attachDraftFor = (userId: number) =>
    attachDrafts[userId] || {
      plan_code: defaultPlanCode,
      duration_days: '30',
      note: '',
    };

  const updateAttachDraft = (
    userId: number,
    patch: Partial<{ plan_code: string; duration_days: string; note: string }>
  ) => {
    setAttachDrafts((prev) => ({
      ...prev,
      [userId]: { ...attachDraftFor(userId), ...patch },
    }));
  };

  const attachPlan = async (userId: number) => {
    const draft = attachDraftFor(userId);
    const planCode = draft.plan_code || defaultPlanCode;
    const days = Math.floor(Number(draft.duration_days));
    if (!planCode) {
      feedback.error('No plan is available to attach.');
      return;
    }
    if (!Number.isFinite(days) || days < 1 || days > 3650) {
      feedback.error('Enter a duration between 1 and 3650 days.');
      return;
    }
    setAttachingFor(userId);
    try {
      const res = await api.adminAttachPlan(userId, {
        plan_code: planCode,
        duration_days: days,
        note: draft.note.trim() || undefined,
      });
      feedback.success(
        `${res.plan_name} attached for ${res.duration_days} day(s). The trial/old plan was replaced.`
      );
      setAttachDrafts((prev) => ({
        ...prev,
        [userId]: { plan_code: planCode, duration_days: draft.duration_days, note: '' },
      }));
      await load();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not attach the plan');
    } finally {
      setAttachingFor(null);
    }
  };

  const publishPrice = async () => {
    if (!pricePlan || !newPrice) return;
    setPublishing(true);
    try {
      await api.adminCreatePlanVersion({
        plan_code: pricePlan,
        amount: newPrice,
        included_streamers: plans.find((p) => p.code === pricePlan)?.included_streamers || 1,
        streamer_changes_per_month: 2,
      });
      feedback.success(
        'New price published. Existing customers keep their current price. Paste the new Bachs link for this price.'
      );
      setNewPrice('');
      await load();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not publish the new price');
    } finally {
      setPublishing(false);
    }
  };

  const savePaymentLink = async (itemType: 'plan' | 'addon', code: string) => {
    const key = `${itemType}:${code}`;
    const cleaned = (linkDrafts[key] || '').trim();
    setSavingLink(key);
    try {
      const res = await api.adminSetPaymentLink({
        item_type: itemType,
        item_code: code,
        payment_link: cleaned || null,
      });
      const savedLink = res.payment_link || '';
      linkServerRef.current = { ...linkServerRef.current, [key]: savedLink };
      setLinkDrafts((prev) => ({ ...prev, [key]: savedLink }));
      setPaymentLinks((prev) => {
        if (!prev) return prev;
        if (itemType === 'plan') {
          return {
            ...prev,
            plans: prev.plans.map((p) =>
              p.code === code ? { ...p, ...(res as AdminPaymentLinkPlan) } : p,
            ),
          };
        }
        return {
          ...prev,
          addons: prev.addons.map((a) =>
            a.code === code ? { ...a, ...(res as AdminPaymentLinkAddon) } : a,
          ),
        };
      });
      feedback.success(
        savedLink ? `${res.name} payment link saved.` : `${res.name} payment link cleared.`,
      );
    } catch (err: any) {
      feedback.error(err?.message || 'Could not save the payment link');
    } finally {
      setSavingLink(null);
    }
  };

  const copyUrl = async (value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value);
      feedback.success(`${label} copied.`);
    } catch {
      feedback.error('Could not copy automatically. Select the URL and copy it manually.');
    }
  };

  const defaultProofDays = paymentLinks?.period_days || 30;

  const proofDaysFor = (proofId: number) =>
    proofDurations[proofId] ?? String(defaultProofDays);

  const reviewProof = async (proof: PaymentProof, action: 'approve' | 'reject') => {
    let days: number | undefined;
    if (action === 'approve') {
      days = Math.floor(Number(proofDaysFor(proof.id)));
      if (!Number.isFinite(days) || days < 1 || days > 3650) {
        feedback.error('Enter a duration between 1 and 3650 days.');
        return;
      }
    }
    setReviewingId(proof.id);
    try {
      await api.adminReviewPaymentProof(proof.id, {
        action,
        duration_days: days,
        admin_note: proofNotes[proof.id]?.trim() || undefined,
      });
      feedback.success(
        action === 'approve'
          ? `${proof.item_name} approved for ${proof.username}.`
          : 'Payment proof rejected. Nothing was granted.',
      );
      setProofNotes((prev) => ({ ...prev, [proof.id]: '' }));
      await load();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not review the payment proof');
    } finally {
      setReviewingId(null);
    }
  };

  const toggleScreenshot = async (proof: PaymentProof) => {
    const existing = screenshotUrlsRef.current[proof.id];
    if (existing) {
      URL.revokeObjectURL(existing);
      delete screenshotUrlsRef.current[proof.id];
      setScreenshotUrls((prev) => {
        const next = { ...prev };
        delete next[proof.id];
        return next;
      });
      return;
    }
    setLoadingScreenshot(proof.id);
    try {
      const blob = await api.adminProofScreenshot(proof.id);
      const url = URL.createObjectURL(blob);
      screenshotUrlsRef.current = { ...screenshotUrlsRef.current, [proof.id]: url };
      setScreenshotUrls((prev) => ({ ...prev, [proof.id]: url }));
    } catch (err: any) {
      feedback.error(err?.message || 'Could not load the screenshot');
    } finally {
      setLoadingScreenshot(null);
    }
  };

  const filteredProofs = proofs.filter(
    (proof) => proofFilter === 'all' || proof.status === proofFilter,
  );
  const pendingProofCount = proofs.filter((proof) => proof.status === 'pending').length;

  const renderCallback = (label: string, url: string, hint: string) => (
    <div className="min-w-0">
      <div className="mb-1 flex items-center justify-between gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-faint">{label}</span>
        <span className="text-[10px] text-faint">{hint}</span>
      </div>
      <div className="flex items-center gap-1.5">
        <input
          type="text"
          readOnly
          value={url}
          aria-label={label}
          onFocus={(e) => e.currentTarget.select()}
          className={`${inputCls} min-w-0 flex-1 !py-1.5 !font-mono !text-[11px] text-dim`}
        />
        <button
          type="button"
          onClick={() => copyUrl(url, label)}
          className={`${btnGhost} shrink-0 !px-2.5 !py-1.5`}
          aria-label={`Copy ${label}`}
          title={`Copy ${label}`}
        >
          <Copy className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );

  const renderLinkEditor = (
    itemType: 'plan' | 'addon',
    item: AdminPaymentLinkPlan | AdminPaymentLinkAddon,
  ) => {
    const key = `${itemType}:${item.code}`;
    const draft = linkDrafts[key] ?? '';
    const changed = draft.trim() !== (item.payment_link || '');
    return (
      <div key={key} className={`${insetCls} space-y-3 p-3.5`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-white">
              {item.name}{' '}
              <span className="font-normal text-dim">
                · {naira(item.price)} · {item.period_days ?? defaultProofDays} days
              </span>
            </p>
            <p className="mt-0.5 text-[11px] text-faint">
              {itemType === 'plan'
                ? `${(item as AdminPaymentLinkPlan).included_streamers} streamer slot(s) per period`
                : `Add-on code: ${item.code}`}
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            {itemType === 'addon' && !(item as AdminPaymentLinkAddon).is_active && (
              <Badge tone="neutral">inactive</Badge>
            )}
            <Badge tone={item.purchasable ? 'ok' : 'warn'}>
              {item.purchasable ? 'Link live' : 'No link'}
            </Badge>
          </div>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="url"
            value={draft}
            onChange={(e) =>
              setLinkDrafts((prev) => ({ ...prev, [key]: e.target.value }))
            }
            placeholder="https://pay.bachs.africa/..."
            aria-label={`Bachs payment link for ${item.name}`}
            className={`${inputCls} min-w-0 flex-1 !font-mono !text-xs`}
          />
          <button
            type="button"
            onClick={() => savePaymentLink(itemType, item.code)}
            disabled={savingLink === key || !changed}
            className={`${btnPrimary} shrink-0 !py-2 !text-xs`}
          >
            {savingLink === key ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            {draft.trim() ? 'Save link' : 'Clear link'}
          </button>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2">
          {renderCallback('Success callback', item.success_url, 'Opens proof form')}
          {renderCallback('Failure callback', item.failure_url, 'Shows failed payment')}
        </div>
      </div>
    );
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-16 text-sm text-dim">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading billing…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        icon={CreditCard}
        eyebrow="Admin · Revenue"
        title="Revenue & billing"
        subtitle="Payment links, payment proofs, customer access and prices. Every manual change is audit-logged."
      />

      {/* Snapshot */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          ['Active plans', overview?.active_subscriptions ?? 0, 'ok'],
          ['Past due', overview?.past_due_subscriptions ?? 0, 'warn'],
          ['Collected this month', naira(overview?.collected_this_month_ngn ?? 0), 'neutral'],
          ['Estimated MRR', naira(overview?.estimated_mrr_ngn ?? 0), 'neutral'],
        ].map(([label, value, tone]) => (
          <div key={String(label)} className={`${cardCls} p-4`}>
            <div className="text-[10px] uppercase tracking-wide text-faint">{label}</div>
            <div className="mt-1 font-display text-xl font-bold text-white">{value}</div>
            {label === 'Estimated MRR' && (
              <div className="mt-0.5 text-[10px] text-faint">Estimate, not banked money</div>
            )}
          </div>
        ))}
      </div>

      {/* Payment links */}
      <SectionTitle
        right={
          <span className="text-[11px] text-faint">
            {paymentLinks?.currency || 'NGN'} · {paymentLinks?.period_days ?? 30}-day purchases
          </span>
        }
      >
        Bachs payment links
      </SectionTitle>
      <div className={`${cardCls} space-y-4 p-5`}>
        <p className="text-xs leading-relaxed text-dim">
          Paste the exact Bachs payment link for each product. Pricing and billing buttons open
          these links. Returning from payment unlocks nothing — access is added only after you
          approve the customer's payment proof below. Publishing a new price version clears the
          link until you paste the one that matches the new amount.
        </p>

        {paymentLinks && paymentLinks.plans.length > 0 ? (
          <div className="space-y-3">
            <p className="text-[11px] font-bold uppercase tracking-wider text-faint">Plans</p>
            {paymentLinks.plans.map((item) => renderLinkEditor('plan', item))}
          </div>
        ) : (
          <p className="text-xs text-faint">No active plans configured.</p>
        )}

        {paymentLinks && paymentLinks.addons.length > 0 && (
          <div className="space-y-3">
            <p className="text-[11px] font-bold uppercase tracking-wider text-faint">Add-ons</p>
            {paymentLinks.addons.map((item) => renderLinkEditor('addon', item))}
          </div>
        )}
      </div>

      {/* Payment proofs */}
      <SectionTitle
        right={
          <div className="flex items-center gap-2">
            {pendingProofCount > 0 && <Badge tone="warn">{pendingProofCount} pending</Badge>}
            <select
              value={proofFilter}
              onChange={(e) => setProofFilter(e.target.value as typeof proofFilter)}
              className={`${selectCls} !py-1.5 !text-xs`}
              aria-label="Filter payment proofs"
            >
              <option value="pending">Pending</option>
              <option value="all">All</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
          </div>
        }
      >
        Payment proofs
      </SectionTitle>
      <div className={`${cardCls} space-y-3 p-5`}>
        <p className="text-xs leading-relaxed text-dim">
          Customers submit a transaction reference and optional screenshot after paying. Approving
          attaches the plan or adds one streamer slot for the chosen duration. Rejecting grants
          nothing. Both are audit-logged.
        </p>
        {filteredProofs.length === 0 ? (
          <p className="py-4 text-center text-xs text-dim">
            {proofFilter === 'pending' ? 'No payment proofs waiting for review.' : 'No payment proofs in this view.'}
          </p>
        ) : (
          filteredProofs.map((proof) => {
            const isPending = proof.status === 'pending';
            const busy = reviewingId === proof.id;
            const shotUrl = screenshotUrls[proof.id];
            return (
              <div key={proof.id} className={`${insetCls} space-y-2.5 p-3.5`}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-white">
                      {proof.item_name} · {naira(proof.amount)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-faint">
                      {proof.username || `User #${proof.user_id}`}
                      {proof.email ? ` · ${proof.email}` : ''} · {proof.item_type} / {proof.item_code}
                    </p>
                  </div>
                  <Badge
                    tone={
                      proof.status === 'approved'
                        ? 'ok'
                        : proof.status === 'rejected'
                          ? 'danger'
                          : 'warn'
                    }
                  >
                    {proof.status}
                  </Badge>
                </div>

                <div className="space-y-1 text-[11px] leading-relaxed text-dim">
                  <p>
                    Ref:{' '}
                    <span className="break-all font-mono text-white">{proof.transaction_ref}</span>
                    {' · '}
                    {new Date(proof.created_at).toLocaleString()}
                  </p>
                  {proof.note && <p>Customer note: {proof.note}</p>}
                  {proof.admin_note && <p>Admin note: {proof.admin_note}</p>}
                  {proof.reviewed_by && proof.reviewed_at && (
                    <p>
                      Reviewed by {proof.reviewed_by} on {new Date(proof.reviewed_at).toLocaleString()}
                    </p>
                  )}
                </div>

                {proof.has_screenshot && (
                  <div>
                    <button
                      type="button"
                      onClick={() => toggleScreenshot(proof)}
                      disabled={loadingScreenshot === proof.id}
                      className={`${btnGhost} !py-1.5 !text-xs`}
                    >
                      {loadingScreenshot === proof.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <ImageIcon className="h-3.5 w-3.5" />
                      )}
                      {shotUrl ? 'Hide screenshot' : 'View screenshot'}
                      {proof.proof_filename ? ` · ${proof.proof_filename}` : ''}
                    </button>
                    {shotUrl && (
                      <a href={shotUrl} target="_blank" rel="noreferrer" className="mt-2 block">
                        <img
                          src={shotUrl}
                          alt={`Payment proof screenshot for ${proof.transaction_ref}`}
                          className="max-h-96 w-auto max-w-full rounded-lg border border-line object-contain"
                        />
                      </a>
                    )}
                  </div>
                )}

                {isPending && (
                  <div className="flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:items-center">
                    <label className="flex items-center gap-1.5 text-[11px] text-faint">
                      Days
                      <input
                        type="number"
                        min={1}
                        max={3650}
                        value={proofDaysFor(proof.id)}
                        onChange={(e) =>
                          setProofDurations((prev) => ({ ...prev, [proof.id]: e.target.value }))
                        }
                        className={`${inputCls} !w-20 !py-1.5 !text-xs`}
                        aria-label={`Duration in days for proof #${proof.id}`}
                      />
                    </label>
                    <input
                      type="text"
                      value={proofNotes[proof.id] || ''}
                      onChange={(e) =>
                        setProofNotes((prev) => ({ ...prev, [proof.id]: e.target.value }))
                      }
                      maxLength={1000}
                      placeholder="Admin note / rejection reason (optional)"
                      className={`${inputCls} min-w-0 flex-1 !py-1.5 !text-xs`}
                      aria-label={`Admin note for proof #${proof.id}`}
                    />
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        onClick={() => reviewProof(proof, 'approve')}
                        disabled={busy}
                        className={`${btnPrimary} !py-1.5 !text-xs`}
                      >
                        {busy ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        )}
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => reviewProof(proof, 'reject')}
                        disabled={busy}
                        className={`${btnGhost} !py-1.5 !text-xs !text-danger`}
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Price publishing */}
      <SectionTitle>Publish a new price</SectionTitle>
      <div className={`${cardCls} space-y-3 p-5`}>
        <p className="text-xs leading-relaxed text-dim">
          Creates a new price version. Customers already on a plan keep the price they agreed to —
          nothing is rewritten.
        </p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <select value={pricePlan} onChange={(e) => setPricePlan(e.target.value)} className={`${selectCls} sm:w-48`}>
            {plans.map((p) => (
              <option key={p.code} value={p.code}>
                {p.name} — {naira(p.price)}
              </option>
            ))}
          </select>
          <input
            type="text"
            inputMode="decimal"
            placeholder="New price, e.g. 7500.00"
            value={newPrice}
            onChange={(e) => setNewPrice(e.target.value)}
            className={`${inputCls} sm:flex-1`}
          />
          <button type="button" onClick={publishPrice} disabled={publishing || !newPrice} className={`${btnPrimary} shrink-0`}>
            {publishing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            Publish
          </button>
        </div>
      </div>

      {/* Customers */}
      <SectionTitle right={<span className="text-[11px] text-faint">{users.length} clipper account(s)</span>}>
        Customer access
      </SectionTitle>

      <div className="space-y-3">
        {users.map((u) => {
          const billing = billingByUser[u.id];
          const allowance = billing?.allowance;
          const sub = billing?.subscription;
          const isTrial = billing?.access_type === 'trial' && !sub;
          const accessExpired = Boolean(billing?.access_expired);
          const accessLabel = accessExpired
            ? isTrial
              ? 'Trial ended'
              : 'Access ended'
            : sub?.status === 'active'
              ? 'Active plan'
              : isTrial
                ? 'Trial'
                : sub?.status || 'no plan';
          const accessTone = accessExpired
            ? 'danger'
            : sub?.status === 'active'
              ? 'ok'
              : isTrial
                ? 'gold'
                : 'neutral';
          const attachDraft = attachDraftFor(u.id);
          return (
            <div key={u.id} className={`${cardCls} p-4`}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-white">{u.username}</p>
                  <p className="truncate text-[11px] text-faint">{u.email}</p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={accessTone}>{accessLabel}</Badge>
                  {sub?.is_grandfathered && <Badge tone="info">grandfathered</Badge>}
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[
                  ['Plan slots', allowance?.included_plan ?? 0],
                  ...(allowance?.trial ? ([['Trial slot', allowance.trial]] as [string, number][]) : []),
                  ['Paid extra', allowance?.paid_addon ?? 0],
                  ['Rewards', allowance?.referral ?? 0],
                  ['Total', allowance?.total ?? 0],
                  ['Assigned', billing?.assigned_streamers ?? 0],
                ].map(([label, value]) => (
                  <div key={String(label)} className={`${insetCls} px-3 py-1.5 text-center`}>
                    <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                    <div className="text-sm font-bold tabular-nums text-white">{value}</div>
                  </div>
                ))}
              </div>

              {(sub?.period_end || billing?.access_expires_at) && (
                <p className="mt-2 text-[11px] text-faint">
                  {accessExpired ? 'Access ended' : 'Access until'}{' '}
                  {new Date(sub?.period_end || billing.access_expires_at).toLocaleString()}
                </p>
              )}
              {billing?.replacement && (
                <p className="mt-0.5 text-[11px] text-faint">
                  Streamer replacements this period: {billing.replacement.remaining} of{' '}
                  {billing.replacement.limit} left
                </p>
              )}

              <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={grantQty}
                  onChange={(e) => setGrantQty(Math.max(1, Number(e.target.value) || 1))}
                  className={`${inputCls} !w-16 !py-1.5 !text-xs`}
                  aria-label="Slots"
                />
                <span className="text-[11px] text-faint">slot(s) for</span>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={grantDays}
                  onChange={(e) => setGrantDays(Math.max(1, Number(e.target.value) || 1))}
                  className={`${inputCls} !w-20 !py-1.5 !text-xs`}
                  aria-label="Days"
                />
                <span className="text-[11px] text-faint">days —</span>
                <input
                  type="text"
                  placeholder="Reason (required)"
                  value={grantingFor === u.id ? grantReason : ''}
                  onFocus={() => { setGrantingFor(u.id); }}
                  onChange={(e) => setGrantReason(e.target.value)}
                  className={`${inputCls} min-w-0 flex-1 !py-1.5 !text-xs`}
                />
                <button
                  type="button"
                  onClick={() => grant(u.id)}
                  disabled={grantingFor !== u.id}
                  className={`${btnGhost} shrink-0 !py-1.5 !text-xs`}
                >
                  <Plus className="h-3.5 w-3.5" /> Grant
                </button>
              </div>

              <div className="mt-3 space-y-2 rounded-xl border border-line bg-ink/60 p-3">
                <p className="text-[11px] font-bold uppercase tracking-wider text-faint">
                  Attach plan after manual payment
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={attachDraft.plan_code || defaultPlanCode}
                    onChange={(e) => updateAttachDraft(u.id, { plan_code: e.target.value })}
                    className={`${selectCls} !py-1.5 !text-xs`}
                    aria-label={`Plan for ${u.username}`}
                  >
                    {plans.map((p) => (
                      <option key={p.code} value={p.code}>
                        {p.name}
                        {p.included_streamers != null
                          ? ` · ${p.included_streamers} streamer${p.included_streamers === 1 ? '' : 's'}`
                          : ''}{' '}
                        — {naira(p.price)}
                      </option>
                    ))}
                  </select>
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    value={attachDraft.duration_days}
                    onChange={(e) => updateAttachDraft(u.id, { duration_days: e.target.value })}
                    className={`${inputCls} !w-20 !py-1.5 !text-xs`}
                    aria-label="Duration in days"
                  />
                  <span className="text-[11px] text-faint">days</span>
                  <input
                    type="text"
                    value={attachDraft.note}
                    onChange={(e) => updateAttachDraft(u.id, { note: e.target.value })}
                    placeholder="Payment reference / note (optional)"
                    className={`${inputCls} min-w-0 flex-1 !py-1.5 !text-xs`}
                  />
                  <button
                    type="button"
                    onClick={() => attachPlan(u.id)}
                    disabled={attachingFor === u.id || plans.length === 0}
                    className={`${btnPrimary} shrink-0 !py-1.5 !text-xs`}
                  >
                    {attachingFor === u.id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Link2 className="h-3.5 w-3.5" />
                    )}
                    Attach plan
                  </button>
                </div>
                <p className="text-[11px] leading-relaxed text-faint">
                  Starts now, replaces a trial immediately, and expires after the chosen days.
                  Audit-logged only — no payment transaction row is created.
                </p>
              </div>
            </div>
          );
        })}
        {users.length === 0 && (
          <div className={`${cardCls} px-5 py-10 text-center text-xs text-dim`}>No clipper accounts yet.</div>
        )}
      </div>
    </div>
  );
};
