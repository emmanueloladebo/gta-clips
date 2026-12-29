import React, { useEffect, useState } from 'react';
import {
  CreditCard,
  Clock,
  Loader2,
  ArrowRight,
  Gift,
  Copy,
  CheckCircle2,
  Users,
  Receipt,
  AlertCircle,
} from 'lucide-react';
import { BillingAddon, BillingPlan, BillingTransaction, MySubscription, PaymentProof, ReferralProgress } from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { Badge, PageHeader, SectionTitle, cardCls, insetCls, btnPrimary, btnGhost } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Billing panel: current access, renewal, payment history, referrals.
   Prepaid model — every action is an explicit one-time purchase.
   ───────────────────────────────────────────────────────────── */

const naira = (value: string | null): string => {
  if (!value) return '—';
  const amount = Number(value);
  return Number.isFinite(amount) ? `₦${amount.toLocaleString('en-NG')}` : `₦${value}`;
};

const daysLeft = (iso: string | null): number | null => {
  if (!iso) return null;
  const end = new Date(iso).getTime();
  if (!Number.isFinite(end)) return null;
  return Math.max(0, Math.ceil((end - Date.now()) / 86_400_000));
};

const fmtDate = (iso: string | null): string => {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isFinite(d.getTime()) ? d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—';
};

const durationLeft = (seconds: number | null | undefined): string => {
  if (seconds == null) return '';
  if (seconds <= 0) return 'ended';
  const days = Math.floor(seconds / 86_400);
  if (days >= 1) return `${days} day${days === 1 ? '' : 's'}`;
  const hours = Math.floor(seconds / 3600);
  const mins = Math.ceil((seconds % 3600) / 60);
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${Math.max(1, mins)}m`;
};

export const BillingView: React.FC = () => {
  const feedback = useFeedback();
  const [subscription, setSubscription] = useState<MySubscription | null>(null);
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [transactions, setTransactions] = useState<BillingTransaction[]>([]);
  const [referrals, setReferrals] = useState<ReferralProgress | null>(null);
  const [addons, setAddons] = useState<BillingAddon[]>([]);
  const [proofs, setProofs] = useState<PaymentProof[]>([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    const [sub, planData, txns, refs, addonData, proofData] = await Promise.allSettled([
      api.getMySubscription(),
      api.getBillingPlans(),
      api.getMyTransactions(),
      api.getMyReferrals(),
      api.getAddons(),
      api.getMyPaymentProofs(),
    ]);
    if (addonData.status === 'fulfilled') setAddons(addonData.value);
    if (proofData.status === 'fulfilled') setProofs(proofData.value);
    if (sub.status === 'fulfilled') setSubscription(sub.value);
    if (planData.status === 'fulfilled') setPlans(planData.value.plans);
    if (txns.status === 'fulfilled') setTransactions(txns.value);
    if (refs.status === 'fulfilled') setReferrals(refs.value);
    setLoading(false);
  };

  useEffect(() => {
    load();
  }, []);

  const openPaymentLink = (name: string, paymentLink: string | null) => {
    if (!paymentLink) {
      feedback.error(`${name} is not available for purchase yet.`);
      return;
    }
    window.location.href = paymentLink;
  };

  const buyAddon = (addon: BillingAddon) => openPaymentLink(addon.name, addon.payment_link);

  const buy = (plan: BillingPlan) => openPaymentLink(plan.name, plan.payment_link);

  const copy = async (label: string, value: string) => {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(value);
      else {
        const a = document.createElement('textarea');
        a.value = value;
        a.style.position = 'fixed';
        a.style.opacity = '0';
        document.body.appendChild(a);
        a.select();
        document.execCommand('copy');
        a.remove();
      }
      feedback.success(`${label} copied.`);
    } catch {
      feedback.error(`Could not copy ${label.toLowerCase()}.`);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-16 text-sm text-dim">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading your billing…
      </div>
    );
  }

  const remaining = daysLeft(subscription?.next_charge_at ?? null);
  const accessExpired = Boolean(subscription?.access_expired);
  const isTrial = subscription?.access_type === 'trial';
  const active = subscription?.status === 'active' && !accessExpired;
  const trialActive = isTrial && !accessExpired;
  const hasAccess = active || trialActive;
  const allowance = subscription?.allowance;
  const replacement = subscription?.replacement;

  const allowanceCards: [string, number][] = [
    ['Plan slots', allowance?.included_plan ?? 0],
    ...(allowance?.trial ? ([['Trial slot', allowance.trial]] as [string, number][]) : []),
    ['Paid extra', allowance?.paid_addon ?? 0],
    ['Rewards', allowance?.referral ?? 0],
    ...(allowance?.admin ? ([['Admin', allowance.admin]] as [string, number][]) : []),
    ['Total', allowance?.total ?? 0],
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={CreditCard}
        eyebrow="Billing"
        title="Your plan"
        subtitle="Pay as you go. Nothing renews automatically — you choose when to top up."
      />

      {accessExpired && (
        <div className="flex items-start gap-3 rounded-2xl border border-rose-500/25 bg-rose-500/10 p-4 text-xs leading-relaxed text-rose-100">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" />
          <div>
            <p className="font-bold text-white">
              {isTrial ? 'Your 24-hour trial has ended' : 'Your access has ended'}
            </p>
            <p className="mt-0.5">
              Streamers, clips and downloads are locked until you choose a plan below. Already paid
              outside the app? Send the admin your receipt so they can attach your plan.
            </p>
          </div>
        </div>
      )}

      {/* Current access */}
      <div className={`${cardCls} p-5 sm:p-6`}>
        <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-display text-lg font-bold text-white">
                {subscription?.plan || (isTrial ? '24-hour trial' : 'No plan yet')}
              </h2>
              <Badge
                tone={
                  accessExpired
                    ? 'danger'
                    : active
                      ? 'ok'
                      : trialActive
                        ? 'gold'
                        : subscription?.status === 'past_due'
                          ? 'warn'
                          : 'neutral'
                }
              >
                {accessExpired
                  ? isTrial
                    ? 'Trial ended'
                    : 'Access ended'
                  : active
                    ? 'Active'
                    : trialActive
                      ? 'Trial'
                      : subscription?.status || 'inactive'}
              </Badge>
            </div>
            <p className="mt-1 text-xs text-dim">
              {accessExpired
                ? 'Buy a plan below to unlock your workspace again.'
                : active && remaining !== null
                  ? `${remaining} day${remaining === 1 ? '' : 's'} left · renews never automatically`
                  : trialActive
                    ? `Trial access · ${durationLeft(subscription?.access_seconds_remaining)} left · 1 streamer locked for the trial · clips scored 75 to 87.9`
                    : 'Buy a plan below to start capturing clips.'}
            </p>
            {!accessExpired && (active || trialActive) && (
              <p className="mt-0.5 text-[11px] text-faint">
                Access until {fmtDate(subscription?.access_expires_at ?? subscription?.next_charge_at ?? null)}
              </p>
            )}
            {replacement && hasAccess && (
              <p className="mt-1 text-[11px] text-faint">
                Streamer replacements this {replacement.period === 'subscription' ? 'billing period' : 'month'}:{' '}
                <span className="font-semibold text-dim">{replacement.remaining} of {replacement.limit} left</span>
                {replacement.period_end ? ` · resets ${fmtDate(replacement.period_end)}` : ''}
              </p>
            )}
          </div>

          {hasAccess && (
            <div className="flex flex-wrap gap-2">
              {allowanceCards.map(([label, value]) => (
                <div key={label} className={`${insetCls} px-3 py-2 text-center`}>
                  <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                  <div className="text-base font-bold tabular-nums text-white">{value}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Plans */}
      <SectionTitle>Choose a plan</SectionTitle>
      <p className="text-xs leading-relaxed text-dim">
        Pay on Bachs, then submit your transaction reference and receipt so we can activate your plan.
      </p>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {plans.map((plan) => {
          const isCurrent = subscription?.plan === plan.name;
          return (
            <div key={plan.code} className={`${cardCls} flex flex-col p-4`}>
              <div className="flex items-center justify-between">
                <h3 className="font-display text-sm font-bold text-white">{plan.name}</h3>
                {isCurrent && <Badge tone="ok">Current</Badge>}
              </div>
              <p className="mt-1 text-xs text-dim">{plan.included_streamers} streamer(s)</p>
              <div className="mt-3 font-display text-xl font-extrabold text-white">
                {naira(plan.price)}
                <span className="ml-1 text-[11px] font-semibold text-faint">/ {plan.period_days}d</span>
              </div>
              <button
                type="button"
                onClick={() => buy(plan)}
                disabled={!plan.purchasable}
                className={`${btnPrimary} mt-4 w-full !py-2 !text-xs`}
              >
                <ArrowRight className="h-3.5 w-3.5" />
                {plan.purchasable
                  ? `${isCurrent ? 'Renew' : 'Buy'} ${plan.name}`
                  : 'Coming soon'}
              </button>
            </div>
          );
        })}
      </div>

      {/* Extra streamers */}
      {addons.length > 0 && (
        <>
          <SectionTitle>Extra streamers</SectionTitle>
          <div className={`${cardCls} p-5`}>
            {addons.map((addon) => (
              <div key={addon.code} className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-white">{addon.name}</p>
                  <p className="mt-0.5 text-xs leading-relaxed text-dim">
                    One more creator for {addon.period_days ?? 30} days. Bought once — never renews by itself.
                    After paying, submit your payment proof on the next screen.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => buyAddon(addon)}
                  disabled={!addon.purchasable}
                  className={`${btnPrimary} shrink-0 !py-2.5 !text-xs`}
                >
                  <ArrowRight className="h-3.5 w-3.5" />
                  {addon.purchasable ? `Add for ${naira(addon.price)}` : 'Coming soon'}
                </button>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Payment proofs */}
      {proofs.length > 0 && (
        <>
          <SectionTitle>Payment proofs</SectionTitle>
          <div className={`${cardCls} divide-y divide-line overflow-hidden`}>
            {proofs.map((proof) => (
              <div key={proof.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-white">
                    {proof.item_name} · {naira(proof.amount)}
                  </p>
                  <p className="mt-0.5 text-[11px] text-faint">
                    Ref: <span className="font-mono text-dim">{proof.transaction_ref}</span> · {fmtDate(proof.created_at)}
                  </p>
                  {proof.admin_note && (
                    <p className="mt-1 text-[11px] leading-relaxed text-dim">Admin note: {proof.admin_note}</p>
                  )}
                </div>
                <Badge
                  tone={proof.status === 'approved' ? 'ok' : proof.status === 'rejected' ? 'danger' : 'warn'}
                  className="self-start"
                >
                  {proof.status}
                </Badge>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Referrals */}
      {referrals && (
        <>
          <SectionTitle
            right={
              <span className="text-[11px] text-faint">
                {referrals.towards_next_reward}/{referrals.required_for_reward} towards next reward
              </span>
            }
          >
            Refer a clipper
          </SectionTitle>
          <div className={`${cardCls} space-y-4 p-5`}>
            <div className="flex items-start gap-3">
              <Gift className="mt-0.5 h-4 w-4 shrink-0 text-tally" />
              <p className="text-xs leading-relaxed text-dim">
                Refer <span className="font-semibold text-white">{referrals.required_for_reward} paying clippers</span> and get{' '}
                <span className="font-semibold text-white">+1 streamer slot free for {referrals.reward_days} days</span>.
                It expires on its own and never changes what you pay.
              </p>
            </div>

            <div className="flex flex-col gap-2 sm:flex-row">
              <div className={`${insetCls} flex flex-1 items-center justify-between gap-2 px-3 py-2`}>
                <span className="truncate font-mono text-xs text-white">{referrals.link}</span>
                <button
                  type="button"
                  onClick={() => copy('Referral link', referrals.link)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-line px-2 py-1 text-[11px] font-semibold text-dim hover:text-white"
                >
                  <Copy className="h-3 w-3" /> Copy
                </button>
              </div>
              <div className={`${insetCls} flex items-center justify-between gap-2 px-3 py-2 sm:w-44`}>
                <span className="font-mono text-xs font-bold tracking-wider text-white">{referrals.code}</span>
                <button
                  type="button"
                  onClick={() => copy('Referral code', referrals.code)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-line px-2 py-1 text-[11px] font-semibold text-dim hover:text-white"
                >
                  <Copy className="h-3 w-3" />
                </button>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 text-center">
              {[
                ['Referred', referrals.referred],
                ['Paid', referrals.qualified],
                ['Rewards', referrals.rewards_earned],
              ].map(([label, value]) => (
                <div key={String(label)} className={`${insetCls} py-2`}>
                  <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                  <div className="text-base font-bold tabular-nums text-white">{value}</div>
                </div>
              ))}
            </div>

            {referrals.rewards.length > 0 && (
              <div className="space-y-1.5">
                {referrals.rewards.map((reward, i) => (
                  <div key={i} className="flex items-center justify-between rounded-lg bg-ink px-3 py-2 text-[11px]">
                    <span className="flex items-center gap-1.5 text-slate-300">
                      <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                      +{reward.slots} slot{reward.slots === 1 ? '' : 's'}
                    </span>
                    <span className="text-faint">
                      {reward.status === 'active' ? `until ${fmtDate(reward.expires_at)}` : reward.status}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {/* Payment history */}
      <SectionTitle>Payment history</SectionTitle>
      <div className={`${cardCls} overflow-hidden`}>
        {transactions.length === 0 ? (
          <div className="px-5 py-10 text-center text-xs text-dim">No payments yet.</div>
        ) : (
          <>
            {/* Cards on phones, table from sm up */}
            <div className="divide-y divide-line sm:hidden">
              {transactions.map((tx) => (
                <div key={tx.id} className="flex items-start justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-semibold text-white">{tx.description || 'Payment'}</p>
                    <p className="text-[11px] text-faint">{fmtDate(tx.date)}</p>
                  </div>
                  <div className="shrink-0 text-right">
                    <p className="text-xs font-bold tabular-nums text-white">{naira(tx.amount)}</p>
                    <Badge tone={tx.status === 'succeeded' ? 'ok' : tx.status === 'failed' ? 'danger' : 'warn'}>
                      {tx.status}
                    </Badge>
                  </div>
                </div>
              ))}
            </div>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full min-w-[520px] text-left text-xs">
                <thead className="text-[10px] uppercase tracking-wide text-faint">
                  <tr className="border-b border-line">
                    <th className="px-4 py-2.5">Date</th>
                    <th className="px-4 py-2.5">Item</th>
                    <th className="px-4 py-2.5 text-right">Amount</th>
                    <th className="px-4 py-2.5 text-right">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {transactions.map((tx) => (
                    <tr key={tx.id} className="border-b border-line/60 last:border-0">
                      <td className="px-4 py-2.5 text-dim">{fmtDate(tx.date)}</td>
                      <td className="px-4 py-2.5 text-white">{tx.description || 'Payment'}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-white">{naira(tx.amount)}</td>
                      <td className="px-4 py-2.5 text-right">
                        <Badge tone={tx.status === 'succeeded' ? 'ok' : tx.status === 'failed' ? 'danger' : 'warn'}>
                          {tx.status}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      <p className="flex items-center gap-1.5 pb-4 text-[11px] text-faint">
        <Receipt className="h-3 w-3" />
        Payments are handled by Bachs. Nothing is charged to you without an explicit purchase.
      </p>
    </div>
  );
};
