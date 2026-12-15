import React, { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, Loader2, ArrowRight, RefreshCw } from 'lucide-react';
import { api } from '../api';
import { MySubscription } from '../types';
import { btnPrimary, btnGhost, cardCls } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Return-from-checkout screen.

   The payment provider redirects here after a purchase. IMPORTANT: this page
   never grants access — it only reports what the server says. Access is written
   by the verified webhook, so a customer who lands here without paying sees
   "still confirming" rather than a fake success.
   ───────────────────────────────────────────────────────────── */

interface CheckoutResultProps {
  outcome: 'success' | 'cancelled';
  onDone: () => void;
  onBuyPlan: () => void;
}

export const CheckoutResult: React.FC<CheckoutResultProps> = ({ outcome, onDone, onBuyPlan }) => {
  const [subscription, setSubscription] = useState<MySubscription | null>(null);
  const [checking, setChecking] = useState(outcome === 'success');
  const [attempts, setAttempts] = useState(0);

  // Poll a few times: the webhook can arrive a moment after the redirect.
  useEffect(() => {
    if (outcome !== 'success') return;
    let cancelled = false;
    let tries = 0;

    const poll = async () => {
      tries += 1;
      try {
        const sub = await api.getMySubscription();
        if (cancelled) return;
        setSubscription(sub);
        setAttempts(tries);
        if (sub.status === 'active') {
          setChecking(false);
          return;
        }
      } catch {
        /* keep trying quietly */
      }
      if (tries >= 5) {
        setChecking(false);
        return;
      }
      window.setTimeout(poll, 3000);
    };

    poll();
    return () => {
      cancelled = true;
    };
  }, [outcome]);

  const active = subscription?.status === 'active';

  return (
    <div className="app-canvas flex min-h-screen items-center justify-center px-4 py-12">
      <div className={`${cardCls} w-full max-w-md p-6 text-center sm:p-8`}>
        {outcome === 'cancelled' ? (
          <>
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/15 text-amber-400">
              <XCircle className="h-6 w-6" />
            </div>
            <h1 className="mt-4 font-display text-xl font-bold text-white">Checkout cancelled</h1>
            <p className="mt-2 text-sm leading-relaxed text-dim">
              Nothing was charged. Your account is unchanged — you can pick a plan whenever you are ready.
            </p>
            <div className="mt-6 flex flex-col gap-2 sm:flex-row">
              <button type="button" onClick={onBuyPlan} className={`${btnPrimary} flex-1`}>
                <ArrowRight className="h-4 w-4" /> Choose a plan
              </button>
              <button type="button" onClick={onDone} className={`${btnGhost} flex-1`}>
                Back to the app
              </button>
            </div>
          </>
        ) : checking ? (
          <>
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-tally/15 text-tally">
              <Loader2 className="h-6 w-6 animate-spin" />
            </div>
            <h1 className="mt-4 font-display text-xl font-bold text-white">Confirming your payment…</h1>
            <p className="mt-2 text-sm leading-relaxed text-dim">
              We are waiting for the payment provider to confirm. This usually takes a few seconds.
            </p>
            <p className="mt-3 text-[11px] text-faint">Checking… ({attempts}/5)</p>
          </>
        ) : active ? (
          <>
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-400">
              <CheckCircle2 className="h-6 w-6" />
            </div>
            <h1 className="mt-4 font-display text-xl font-bold text-white">You're all set</h1>
            <p className="mt-2 text-sm leading-relaxed text-dim">
              {subscription?.plan ? <><span className="font-semibold text-white">{subscription.plan}</span> is active. </> : 'Your plan is active. '}
              {subscription?.allowance?.total
                ? `You have ${subscription.allowance.total} streamer slot${subscription.allowance.total === 1 ? '' : 's'}.`
                : ''}
            </p>
            <button type="button" onClick={onDone} className={`${btnPrimary} mt-6 w-full`}>
              <ArrowRight className="h-4 w-4" /> Start clipping
            </button>
          </>
        ) : (
          <>
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/15 text-amber-400">
              <RefreshCw className="h-6 w-6" />
            </div>
            <h1 className="mt-4 font-display text-xl font-bold text-white">Payment not confirmed yet</h1>
            <p className="mt-2 text-sm leading-relaxed text-dim">
              We have not received confirmation from the payment provider, so no access has been added.
              If money left your account, it will activate automatically within a few minutes — you can
              also check again.
            </p>
            <div className="mt-6 flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                onClick={() => { setChecking(true); setAttempts(0); }}
                className={`${btnGhost} flex-1`}
              >
                <RefreshCw className="h-4 w-4" /> Check again
              </button>
              <button type="button" onClick={onDone} className={`${btnPrimary} flex-1`}>
                Back to the app
              </button>
            </div>
            <p className="mt-4 text-[11px] leading-relaxed text-faint">
              Returning from checkout does not unlock anything by itself — access is only added by a
              verified payment.
            </p>
          </>
        )}
      </div>
    </div>
  );
};
