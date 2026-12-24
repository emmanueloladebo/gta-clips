import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, XCircle, Loader2, ArrowRight, Upload, ReceiptText } from 'lucide-react';
import { api } from '../api';
import { PaymentProof } from '../types';
import {
  btnPrimary,
  btnGhost,
  cardCls,
  inputCls,
  labelCls,
  textareaCls,
  insetCls,
  Badge,
} from '../ui';

/* ─────────────────────────────────────────────────────────────
   Return from a Bachs payment link.

   A success callback grants nothing by itself: it opens the proof form so the
   customer can submit their transaction reference and optional screenshot.
   An admin approves the proof before a plan or add-on is attached.
   ───────────────────────────────────────────────────────────── */

interface CheckoutResultProps {
  outcome: 'success' | 'failed';
  itemType?: 'plan' | 'addon' | null;
  itemCode?: string | null;
  onDone: () => void;
  onBuyPlan: () => void;
}

interface ProofItemOption {
  key: string;
  itemType: 'plan' | 'addon';
  code: string;
  name: string;
  price: string;
  currency: string;
  periodDays: number | null;
}

const naira = (value: string): string => {
  const amount = Number(value);
  return Number.isFinite(amount) ? `₦${amount.toLocaleString('en-NG')}` : `₦${value}`;
};

const MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024;

export const CheckoutResult: React.FC<CheckoutResultProps> = ({
  outcome,
  itemType,
  itemCode,
  onDone,
  onBuyPlan,
}) => {
  const [options, setOptions] = useState<ProofItemOption[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(outcome === 'success');
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState('');
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const [screenshot, setScreenshot] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState<PaymentProof | null>(null);

  useEffect(() => {
    if (outcome !== 'success') return;
    let alive = true;
    setCatalogLoading(true);
    Promise.all([api.getBillingPlans(), api.getAddons()])
      .then(([planData, addons]) => {
        if (!alive) return;
        const next: ProofItemOption[] = [
          ...planData.plans.map((plan) => ({
            key: `plan:${plan.code}`,
            itemType: 'plan' as const,
            code: plan.code,
            name: plan.name,
            price: plan.price,
            currency: plan.currency,
            periodDays: plan.period_days,
          })),
          ...addons.map((addon) => ({
            key: `addon:${addon.code}`,
            itemType: 'addon' as const,
            code: addon.code,
            name: addon.name,
            price: addon.price,
            currency: addon.currency,
            periodDays: addon.period_days,
          })),
        ];
        setOptions(next);
        const requested = itemType && itemCode ? `${itemType}:${itemCode}` : '';
        setSelectedKey(requested && next.some((option) => option.key === requested) ? requested : '');
      })
      .catch(() => {
        if (alive) setCatalogError('Could not load the plan list. Please try again.');
      })
      .finally(() => {
        if (alive) setCatalogLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [outcome, itemType, itemCode]);

  const selected = useMemo(
    () => options.find((option) => option.key === selectedKey) || null,
    [options, selectedKey],
  );

  const onScreenshotChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    setError(null);
    if (file && file.size > MAX_SCREENSHOT_BYTES) {
      setError('Screenshot must be 5 MB or smaller.');
      setScreenshot(null);
      event.target.value = '';
      return;
    }
    setScreenshot(file);
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!selected) {
      setError('Choose what you paid for.');
      return;
    }
    if (!reference.trim()) {
      setError('Enter the transaction reference from your payment receipt.');
      return;
    }
    const form = new FormData();
    form.append('item_type', selected.itemType);
    form.append('item_code', selected.code);
    form.append('transaction_ref', reference.trim());
    if (note.trim()) form.append('note', note.trim());
    if (screenshot) form.append('screenshot', screenshot, screenshot.name);
    setSubmitting(true);
    try {
      const proof = await api.submitPaymentProof(form);
      setSubmitted(proof);
    } catch (err: any) {
      setError(err?.message || 'Could not submit your payment proof. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  if (outcome === 'failed') {
    return (
      <div className="app-canvas flex min-h-screen items-center justify-center px-4 py-12">
        <div className={`${cardCls} w-full max-w-md p-6 text-center sm:p-8`}>
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/15 text-amber-400">
            <XCircle className="h-6 w-6" />
          </div>
          <h1 className="mt-4 font-display text-xl font-bold text-white">Payment not completed</h1>
          <p className="mt-2 text-sm leading-relaxed text-dim">
            Bachs did not complete this payment, so no access was added. If money left your account,
            contact the admin with your transaction reference.
          </p>
          <div className="mt-6 flex flex-col gap-2 sm:flex-row">
            <button type="button" onClick={onBuyPlan} className={`${btnPrimary} flex-1`}>
              <ArrowRight className="h-4 w-4" /> Choose a plan
            </button>
            <button type="button" onClick={onDone} className={`${btnGhost} flex-1`}>
              Back to the app
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (submitted) {
    return (
      <div className="app-canvas flex min-h-screen items-center justify-center px-4 py-12">
        <div className={`${cardCls} w-full max-w-lg p-6 text-center sm:p-8`}>
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-400">
            <CheckCircle2 className="h-6 w-6" />
          </div>
          <h1 className="mt-4 font-display text-xl font-bold text-white">Payment proof submitted</h1>
          <p className="mt-2 text-sm leading-relaxed text-dim">
            We received your reference for{' '}
            <span className="font-semibold text-white">{submitted.item_name}</span>. Access is added
            after an admin confirms the payment. You can follow the status on your billing page.
          </p>
          <div className={`${insetCls} mt-4 flex items-center justify-between gap-3 px-3 py-2 text-left`}>
            <div className="min-w-0">
              <p className="text-[10px] uppercase tracking-wide text-faint">Reference</p>
              <p className="truncate font-mono text-xs text-white">{submitted.transaction_ref}</p>
            </div>
            <Badge tone="warn">{submitted.status}</Badge>
          </div>
          <button type="button" onClick={onDone} className={`${btnPrimary} mt-6 w-full`}>
            <ArrowRight className="h-4 w-4" /> Back to billing
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="app-canvas flex min-h-screen items-center justify-center px-4 py-12">
      <div className={`${cardCls} w-full max-w-lg p-6 sm:p-8`}>
        <div className="flex items-start gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-tally/15 text-tally">
            <ReceiptText className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h1 className="font-display text-xl font-bold text-white">Submit your payment proof</h1>
            <p className="mt-1 text-sm leading-relaxed text-dim">
              Payment received? Send us the transaction reference so an admin can confirm it and
              activate your plan.
            </p>
          </div>
        </div>

        {catalogLoading ? (
          <div className="mt-6 flex items-center gap-2 text-sm text-dim">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading your selection…
          </div>
        ) : catalogError ? (
          <div className="mt-6 rounded-xl border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs text-danger">
            {catalogError}
          </div>
        ) : (
          <form onSubmit={submit} className="mt-6 space-y-4">
            {selected ? (
              <div className={`${insetCls} flex items-center justify-between gap-3 px-3.5 py-3`}>
                <div className="min-w-0">
                  <p className="text-[10px] uppercase tracking-wide text-faint">
                    {selected.itemType === 'plan' ? 'Plan' : 'Add-on'}
                  </p>
                  <p className="truncate text-sm font-semibold text-white">{selected.name}</p>
                  {selected.periodDays ? (
                    <p className="text-[11px] text-faint">{selected.periodDays} days</p>
                  ) : null}
                </div>
                <p className="shrink-0 font-display text-base font-bold text-white">
                  {naira(selected.price)}
                </p>
              </div>
            ) : (
              <div>
                <label htmlFor="proof-item" className={labelCls}>
                  What did you pay for?
                </label>
                <select
                  id="proof-item"
                  value={selectedKey}
                  onChange={(e) => setSelectedKey(e.target.value)}
                  className={inputCls}
                >
                  <option value="">Choose a plan or add-on</option>
                  {options.map((option) => (
                    <option key={option.key} value={option.key}>
                      {option.name} — {naira(option.price)}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label htmlFor="proof-reference" className={labelCls}>
                Transaction reference
              </label>
              <input
                id="proof-reference"
                type="text"
                required
                maxLength={128}
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                placeholder="e.g. Bachs receipt or transaction ID"
                className={inputCls}
              />
            </div>

            <div>
              <label htmlFor="proof-note" className={labelCls}>
                Note <span className="font-normal normal-case text-faint">(optional)</span>
              </label>
              <textarea
                id="proof-note"
                rows={3}
                maxLength={1000}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Anything the admin should know about this payment"
                className={textareaCls}
              />
            </div>

            <div>
              <label htmlFor="proof-screenshot" className={labelCls}>
                Screenshot <span className="font-normal normal-case text-faint">(optional, up to 5 MB)</span>
              </label>
              <label
                htmlFor="proof-screenshot"
                className={`${insetCls} flex cursor-pointer items-center gap-3 px-3.5 py-3 text-xs text-dim transition-colors hover:border-lineS hover:text-white`}
              >
                <Upload className="h-4 w-4 shrink-0 text-tally" />
                <span className="min-w-0 truncate">
                  {screenshot ? screenshot.name : 'Choose a PNG, JPG, WebP or GIF receipt'}
                </span>
              </label>
              <input
                id="proof-screenshot"
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                onChange={onScreenshotChange}
                className="sr-only"
              />
            </div>

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs font-medium text-danger"
              >
                {error}
              </div>
            )}

            <div className="flex flex-col gap-2 pt-1 sm:flex-row">
              <button type="submit" disabled={submitting || !selected} className={`${btnPrimary} flex-1`}>
                {submitting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="h-4 w-4" />
                )}
                Submit payment proof
              </button>
              <button type="button" onClick={onDone} className={`${btnGhost} sm:w-auto`}>
                Back to app
              </button>
            </div>

            <p className="text-center text-[11px] leading-relaxed text-faint">
              Returning from payment does not unlock anything by itself. Access is added only after an
              admin approves your proof.
            </p>
          </form>
        )}
      </div>
    </div>
  );
};
