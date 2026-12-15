import React, { useEffect, useState } from 'react';
import { Check, Sparkles, ArrowRight, Loader2, ShieldCheck } from 'lucide-react';
import { BillingPlan } from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { Badge } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Public pricing page.

   Reachable before sign-in so a new visitor can see the offer and start
   buying. Prices come from the server catalogue — never hardcoded here — and a
   plan the backend says is not purchasable shows no buy button at all.
   ───────────────────────────────────────────────────────────── */

const FEATURES: Record<string, string[]> = {
  single: [
    '1 streamer monitored and clipped automatically',
    'AI headlines and captions on every clip',
    'All 9 clip layouts, including straight 16:9',
    'Live battle score bar on TikTok battles',
    'Search recordings and cut your own clips',
    '2 streamer changes per month',
  ],
  clipper: [
    'Everything in Single',
    'Up to 3 streamers, each with its own collection',
    'Bulk download — save clips as one ZIP',
    '2 streamer changes per month',
  ],
  power: [
    'Everything in Clipper',
    'Up to 5 streamers',
    'Bulk approve a whole review queue',
    'Bulk layout re-render for up to 10 clips',
    'Keyboard shortcuts for fast review',
    '2 streamer changes per month',
  ],
};

const TAGLINE: Record<string, string> = {
  single: 'For one creator you want clipped.',
  clipper: 'For a small roster you are building.',
  power: 'For serious, high-volume clipping.',
};

const naira = (value: string): string => {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return `₦${value}`;
  return `₦${amount.toLocaleString('en-NG')}`;
};

interface PricingPageProps {
  isAuthenticated: boolean;
  onSignIn: () => void;
  onChoosePlan?: (planCode: string) => void;
}

export const PricingPage: React.FC<PricingPageProps> = ({
  isAuthenticated,
  onSignIn,
  onChoosePlan,
}) => {
  const feedback = useFeedback();
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [periodDays, setPeriodDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [busyPlan, setBusyPlan] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .getBillingPlans()
      .then((data) => {
        if (!alive) return;
        setPlans(data.plans);
        if (data.plans[0]?.period_days) setPeriodDays(data.plans[0].period_days);
      })
      .catch(() => {
        if (alive) setPlans([]);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const choose = async (plan: BillingPlan) => {
    if (!isAuthenticated) {
      onSignIn();
      return;
    }
    if (onChoosePlan) {
      onChoosePlan(plan.code);
      return;
    }
    setBusyPlan(plan.code);
    try {
      const { checkout_url } = await api.startCheckout(plan.code);
      if (checkout_url) window.location.href = checkout_url;
    } catch (err: any) {
      feedback.error(err?.message || 'Could not start checkout');
    } finally {
      setBusyPlan(null);
    }
  };

  return (
    <div className="app-canvas min-h-screen px-4 py-10 sm:px-6 sm:py-14">
      <div className="mx-auto w-full max-w-6xl">
        <header className="text-center">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-line bg-panel2 px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.16em] text-tally">
            <Sparkles className="h-3 w-3" />
            Clip Studio
          </div>
          <h1 className="font-display text-3xl font-extrabold leading-tight tracking-tight text-white sm:text-5xl">
            Live stream in.
            <br className="sm:hidden" /> Vertical clips out.
          </h1>
          <p className="mx-auto mt-3 max-w-2xl text-sm leading-relaxed text-dim sm:text-base">
            We watch your streamers, record every live, find the moments worth posting and cut them into
            ready-to-download clips. Pay for {periodDays} days at a time — nothing renews automatically.
          </p>
        </header>

        {loading ? (
          <div className="mt-12 flex items-center justify-center gap-2 text-sm text-dim">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading plans…
          </div>
        ) : plans.length === 0 ? (
          <div className="mx-auto mt-12 max-w-md rounded-2xl border border-line bg-panel px-6 py-10 text-center text-sm text-dim">
            Pricing is not available right now. Please try again shortly.
          </div>
        ) : (
          <div className="mt-10 grid grid-cols-1 gap-5 md:grid-cols-3">
            {plans.map((plan, index) => {
              const highlight = index === 1;
              const features = FEATURES[plan.code] || [];
              return (
                <div
                  key={plan.code}
                  className={`relative flex flex-col rounded-2xl border bg-panel p-5 shadow-card sm:p-6 ${
                    highlight ? 'border-tally/60 ring-1 ring-tally/30' : 'border-line'
                  }`}
                >
                  {highlight && (
                    <span className="absolute -top-2.5 left-5 rounded-full bg-tally px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white">
                      Most popular
                    </span>
                  )}

                  <h2 className="font-display text-lg font-bold text-white">{plan.name}</h2>
                  <p className="mt-1 text-xs leading-relaxed text-dim">{TAGLINE[plan.code] || ''}</p>

                  <div className="mt-4 flex items-end gap-1.5">
                    <span className="font-display text-3xl font-extrabold tracking-tight text-white">
                      {naira(plan.price)}
                    </span>
                    <span className="pb-1 text-xs font-semibold text-faint">
                      / {plan.period_days} days
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-faint">One payment. No auto-renewal.</p>

                  <div className="mt-5 flex-1 space-y-2">
                    {features.map((feature) => (
                      <div key={feature} className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        <span>{feature}</span>
                      </div>
                    ))}
                  </div>

                  <button
                    type="button"
                    onClick={() => choose(plan)}
                    disabled={!plan.purchasable || busyPlan === plan.code}
                    className={`mt-6 inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
                      highlight
                        ? 'bg-tally text-white hover:bg-tally-dim'
                        : 'border border-line bg-panel2 text-white hover:border-tally/50'
                    }`}
                  >
                    {busyPlan === plan.code ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <ArrowRight className="h-4 w-4" />
                    )}
                    {plan.purchasable
                      ? isAuthenticated
                        ? `Get ${plan.name}`
                        : 'Sign in to buy'
                      : 'Coming soon'}
                  </button>
                </div>
              );
            })}
          </div>
        )}

        <div className="mx-auto mt-8 max-w-2xl rounded-2xl border border-line bg-panel2/60 px-5 py-4">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            <div className="text-xs leading-relaxed text-dim">
              <span className="font-semibold text-white">Nothing charges you automatically.</span>{' '}
              You pay for {periodDays} days when you are ready. Need a streamer or two more? Add one for
              ₦5,500 for the same period. We email you before your access ends.
            </div>
          </div>
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          {!isAuthenticated ? (
            <button
              type="button"
              onClick={onSignIn}
              className="inline-flex items-center gap-2 rounded-xl border border-line bg-panel px-4 py-2.5 text-sm font-semibold text-dim hover:text-white"
            >
              Already have an account? Sign in
            </button>
          ) : (
            <Badge tone="ok">Signed in — pick a plan above</Badge>
          )}
        </div>

        <p className="mt-8 text-center text-[11px] text-faint">
          Clips are delivered for review and download. You post them yourself, in your own style.
        </p>
      </div>
    </div>
  );
};
