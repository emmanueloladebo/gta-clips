import React, { useEffect, useState } from 'react';
import { CreditCard, Loader2, Users, TrendingUp, Plus, Save } from 'lucide-react';
import { api } from '../api';
import { useFeedback } from '../feedback';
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

  // Price editor
  const [plans, setPlans] = useState<{ code: string; name: string; price: string }[]>([]);
  const [newPrice, setNewPrice] = useState('');
  const [pricePlan, setPricePlan] = useState('');
  const [publishing, setPublishing] = useState(false);

  const load = async () => {
    const [ov, userList, planData] = await Promise.allSettled([
      api.adminBillingOverview(),
      api.getUsers(),
      api.getBillingPlans(),
    ]);
    if (ov.status === 'fulfilled') setOverview(ov.value);
    if (planData.status === 'fulfilled') {
      setPlans(planData.value.plans.map((p) => ({ code: p.code, name: p.name, price: p.price })));
      if (!pricePlan && planData.value.plans[0]) setPricePlan(planData.value.plans[0].code);
    }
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

  const publishPrice = async () => {
    if (!pricePlan || !newPrice) return;
    setPublishing(true);
    try {
      const res = await api.adminCreatePlanVersion({
        plan_code: pricePlan,
        amount: newPrice,
        included_streamers: plans.find((p) => p.code === pricePlan) ? 0 : 1,
        streamer_changes_per_month: 2,
      });
      feedback.success('New price published. Existing customers keep their current price.');
      setNewPrice('');
      await load();
    } catch (err: any) {
      feedback.error(err?.message || 'Could not publish the new price');
    } finally {
      setPublishing(false);
    }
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
        subtitle="Revenue, customer access and prices. Every manual change is audit-logged."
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
          return (
            <div key={u.id} className={`${cardCls} p-4`}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-white">{u.username}</p>
                  <p className="truncate text-[11px] text-faint">{u.email}</p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={billing?.subscription?.status === 'active' ? 'ok' : 'neutral'}>
                    {billing?.subscription?.status || 'no plan'}
                  </Badge>
                  {billing?.subscription?.is_grandfathered && <Badge tone="info">grandfathered</Badge>}
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[
                  ['Plan slots', allowance?.included_plan ?? 0],
                  ['Paid extra', allowance?.paid_addon ?? 0],
                  ['Rewards', allowance?.referral ?? 0],
                  ['Assigned', billing?.assigned_streamers ?? 0],
                ].map(([label, value]) => (
                  <div key={String(label)} className={`${insetCls} px-3 py-1.5 text-center`}>
                    <div className="text-[9px] uppercase tracking-wide text-faint">{label}</div>
                    <div className="text-sm font-bold tabular-nums text-white">{value}</div>
                  </div>
                ))}
              </div>

              {billing?.subscription?.period_end && (
                <p className="mt-2 text-[11px] text-faint">
                  Access until {new Date(billing.subscription.period_end).toLocaleDateString()}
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
