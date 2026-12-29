import React, { useEffect, useState } from 'react';
import {
  Check,
  ArrowRight,
  Loader2,
  ShieldCheck,
  Radio,
  Scissors,
  Captions,
  LayoutGrid,
  Zap,
  Search,
  Download,
  ChevronDown,
} from 'lucide-react';
import { BillingPlan } from '../types';
import { api } from '../api';
import { useFeedback } from '../feedback';
import { Badge } from '../ui';
import { Logo } from './Logo';
import { ThemeToggle, Theme } from './ThemeToggle';
import {
  SUPPORT_RESPONSE_COPY,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../support';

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
  theme?: Theme;
  onToggleTheme?: () => void;
}

export const PricingPage: React.FC<PricingPageProps> = ({
  isAuthenticated,
  onSignIn,
  theme,
  onToggleTheme,
}) => {
  const feedback = useFeedback();
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [periodDays, setPeriodDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [faqOpen, setFaqOpen] = useState<string | null>('retention');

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

  const choose = (plan: BillingPlan) => {
    if (!plan.payment_link) {
      feedback.error(`${plan.name} is not available for purchase yet.`);
      return;
    }
    window.location.href = plan.payment_link;
  };

  const scrollTo = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="app-canvas min-h-screen">
      {/* Top nav */}
      <header className="sticky top-0 z-30 border-b border-line bg-panel/90 backdrop-blur supports-[backdrop-filter]:bg-panel/80">
        <div className="mx-auto flex h-[68px] max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <a href="#/" className="flex items-center shrink-0" aria-label="Klypa home">
            <Logo className="h-16 w-auto" />
          </a>
          <nav className="hidden items-center gap-5 text-xs font-semibold text-dim md:flex">
            <button type="button" onClick={() => scrollTo('how-it-works')} className="transition-colors hover:text-white">
              How it works
            </button>
            <button type="button" onClick={() => scrollTo('features')} className="transition-colors hover:text-white">
              Features
            </button>
            <button type="button" onClick={() => scrollTo('pricing')} className="transition-colors hover:text-white">
              Pricing
            </button>
            <button type="button" onClick={() => scrollTo('faq')} className="transition-colors hover:text-white">
              FAQ
            </button>
            <a href="#/status" className="transition-colors hover:text-white">
              Status
            </a>
            <a href="#/support" className="transition-colors hover:text-white">
              Support
            </a>
          </nav>
          <div className="flex items-center gap-2">
            {theme && onToggleTheme && <ThemeToggle theme={theme} onToggle={onToggleTheme} />}
            <button
              type="button"
              onClick={onSignIn}
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-dim transition-colors hover:border-lineS hover:text-white sm:px-3.5"
            >
              Sign in
            </button>
            {!isAuthenticated && (
              <button
                type="button"
                onClick={onSignIn}
                className="hidden items-center gap-1.5 rounded-xl bg-tally px-3.5 py-2 text-xs font-bold text-[#150a12] shadow-glow transition-colors hover:bg-tally-dim sm:inline-flex"
              >
                Start free trial
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="relative overflow-hidden">
        <div
          className="pointer-events-none absolute -top-28 left-1/2 h-[420px] w-[780px] -translate-x-1/2 rounded-full opacity-25 blur-[110px]"
          style={{
            background: 'radial-gradient(circle, rgba(255,74,45,0.55) 0%, rgba(168,85,247,0.35) 55%, rgba(0,0,0,0) 80%)',
          }}
          aria-hidden="true"
        />
        <div className="relative mx-auto max-w-6xl px-4 pb-12 pt-10 sm:px-6 sm:pt-16">
          <div className="grid gap-10 lg:grid-cols-[1.08fr_0.92fr] lg:items-center">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-accent/25 bg-accent/10 px-3 py-1 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
              <span className="h-1.5 w-1.5 rounded-full bg-tally animate-pulse-soft" />
              Live &amp; VOD clipping platform
            </span>
            <h1 className="mt-5 font-display text-[34px] font-bold leading-[1.03] tracking-[-0.035em] text-white sm:text-[46px] lg:text-[54px]">
              Live streams in.
              <br />
              <span className="text-tally">Clips worth posting</span> out.
            </h1>
            <p className="mt-4 max-w-xl text-sm leading-relaxed text-dim sm:text-[15px]">
              Klypa watches your streamers, records every live, finds the moments worth posting and cuts
              them into ready-to-download clips. Create an account and get a free 24-hour trial with one
              locked streamer and clips scored 75 to 87.9, then pay for {periodDays} days at a time —
              nothing renews automatically.
            </p>
            <div className="mt-7 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
              <button
                type="button"
                onClick={onSignIn}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-tally px-6 py-3.5 text-sm font-bold text-[#150a12] shadow-glow transition-colors hover:bg-tally-dim sm:w-auto"
              >
                Start 24-hour trial
                <ArrowRight className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => scrollTo('pricing')}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-line bg-panel px-6 py-3.5 text-sm font-semibold text-white transition-colors hover:border-lineS sm:w-auto"
              >
                View plans
              </button>
            </div>
            <p className="mt-3 text-[11px] text-faint">
              Free 24-hour trial · one admin-added streamer, locked for the trial · clips scored 75 to
              87.9 · no card needed. Clips scored 88+, raw Segments and streamer changes are on paid
              plans. Clips are delivered for review and download — you post them yourself, in your own
              style.
            </p>
          </div>

          {/* Preview panel — branded, no fake data */}
          <div className="relative overflow-hidden rounded-[20px] border border-line bg-panel shadow-card">
            <div className="flex items-center justify-between border-b border-line bg-panel2 px-4 py-3">
              <span className="inline-flex items-center gap-2 text-[11px] font-bold uppercase tracking-wider text-faint">
                <span className="h-2 w-2 rounded-full bg-tally animate-pulse-soft" />
                Capture preview
              </span>
              <span className="rounded-full border border-line bg-ink px-2 py-0.5 text-[10px] font-semibold text-dim">
                9 layouts · headlines · captions
              </span>
            </div>
            <div className="grid gap-3 p-4 sm:p-5">
              <div className="grid grid-cols-3 gap-2 text-[11px]">
                {[
                  { k: 'Layouts', v: '9', sub: 'incl. 16:9' },
                  { k: 'Retention', v: '24h', sub: 'clips + segments' },
                  { k: 'Changes', v: '2 / mo', sub: 'per plan' },
                ].map((s) => (
                  <div key={s.k} className="rounded-xl border border-line bg-ink px-3 py-2.5 text-center">
                    <div className="font-display text-sm font-bold text-white">{s.v}</div>
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-faint">{s.k}</div>
                    <div className="text-[10px] text-dim">{s.sub}</div>
                  </div>
                ))}
              </div>
              <div className="rounded-xl border border-line bg-ink p-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-white">
                  <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-tally/15 text-tally">
                    <LayoutGrid className="h-3.5 w-3.5" />
                  </span>
                  Every clip comes framed
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-dim">
                  Default Switch keeps the live frame exactly as it aired. Eight portrait layouts reframe
                  it for vertical — TikTok battles get a live score bar. Works with TikTok, Twitch and YouTube live streams.
                </p>
              </div>
              <div className="flex items-center gap-2 rounded-xl border border-line bg-ink px-3 py-2.5 text-xs text-dim">
                <ShieldCheck className="h-4 w-4 shrink-0 text-ok" />
                <span>
                  <span className="font-semibold text-white">Nothing charges automatically.</span> We email
                  you before access ends.
                </span>
              </div>
            </div>
          </div>
        </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="mx-auto max-w-6xl scroll-mt-20 px-4 sm:px-6">
        <div className="rounded-[20px] border border-line bg-panel p-5 shadow-card sm:p-7">
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-tally">How it works</p>
          <h2 className="mt-2 font-display text-xl font-bold tracking-tight text-white sm:text-2xl">
            From live to ready in three honest steps.
          </h2>
          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            {[
              {
                n: '01',
                icon: Radio,
                title: 'We record',
                desc: 'Monitored streamers are recorded the moment they go live — TikTok, Twitch and YouTube.',
              },
              {
                n: '02',
                icon: Scissors,
                title: 'We find the moment',
                desc: 'AI scores every segment for hook, clarity and pacing and surfaces the best ones.',
              },
              {
                n: '03',
                icon: Captions,
                title: 'You take the clip',
                desc: 'Preview, pick a layout, download or send to Review. Search the raw recording when you need more.',
              },
            ].map((step) => {
              const Icon = step.icon;
              return (
                <div key={step.n} className="rounded-2xl border border-line bg-ink p-4">
                  <div className="flex items-center justify-between">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-line bg-panel text-tally">
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className="font-mono text-[11px] font-bold text-faint">{step.n}</span>
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-white">{step.title}</h3>
                  <p className="mt-1 text-xs leading-relaxed text-dim">{step.desc}</p>
                </div>
              );
            })}
          </div>
          <div id="features" className="mt-6 grid scroll-mt-24 gap-3 sm:grid-cols-3">
            {[
              { icon: Zap, title: 'Live battle bar', desc: 'TikTok battles show a live score overlay.' },
              { icon: Search, title: 'Search segments', desc: 'Find a line and cut your own clip on paid plans.' },
              { icon: Download, title: 'Bulk tools', desc: 'Download as ZIP, approve and re-render in bulk.' },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div key={item.title} className="flex items-start gap-3 rounded-xl border border-line bg-panel2 px-3 py-3">
                  <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent/15 text-accent">
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  <div>
                    <p className="text-xs font-semibold text-white">{item.title}</p>
                    <p className="text-[11px] leading-relaxed text-dim">{item.desc}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Pricing */}
      <section id="pricing" className="mx-auto max-w-6xl scroll-mt-20 px-4 pb-6 pt-10 sm:px-6">
        <div className="text-center">
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-tally">Pricing</p>
          <h2 className="mt-2 font-display text-2xl font-bold tracking-tight text-white sm:text-3xl">
            Pay for {periodDays} days when you are ready.
          </h2>
          <p className="mx-auto mt-2 max-w-2xl text-sm leading-relaxed text-dim">
            One payment, no auto-renewal. Need more streamers? Add one for ₦5,500 for the same period.
            Prices below come live from the server. After paying on Bachs, submit your transaction
            reference and receipt so we can activate your plan.
          </p>
        </div>

        {loading ? (
          <div className="mt-8 flex items-center justify-center gap-2 text-sm text-dim">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading plans…
          </div>
        ) : plans.length === 0 ? (
          <div className="mx-auto mt-8 max-w-md rounded-2xl border border-line bg-panel px-6 py-10 text-center text-sm text-dim">
            Pricing is not available right now. Please try again shortly.
          </div>
        ) : (
          <div className="mt-8 grid grid-cols-1 gap-5 md:grid-cols-3">
            {plans.map((plan, index) => {
              const highlight = index === 1;
              const features = FEATURES[plan.code] || [];
              return (
                <div
                  key={plan.code}
                  className={`relative flex flex-col rounded-[20px] border bg-panel p-5 shadow-card sm:p-6 ${
                    highlight ? 'border-tally/50 ring-1 ring-tally/20' : 'border-line'
                  }`}
                >
                  {highlight && (
                    <span className="absolute -top-2.5 left-5 rounded-full bg-tally px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#150a12]">
                      Most popular
                    </span>
                  )}
                  <h3 className="font-display text-lg font-bold text-white">{plan.name}</h3>
                  <p className="mt-1 text-xs leading-relaxed text-dim">{TAGLINE[plan.code] || ''}</p>

                  <div className="mt-4 flex items-end gap-1.5">
                    <span className="font-display text-3xl font-extrabold tracking-tight text-white">
                      {naira(plan.price)}
                    </span>
                    <span className="pb-1 text-xs font-semibold text-faint">/ {plan.period_days} days</span>
                  </div>
                  <p className="mt-1 text-[11px] text-faint">One payment. No auto-renewal.</p>

                  <div className="mt-5 flex-1 space-y-2.5">
                    {features.map((feature) => (
                      <div key={feature} className="flex items-start gap-2 text-xs leading-relaxed text-dim">
                        <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-ok/10 text-ok">
                          <Check className="h-2.5 w-2.5" />
                        </span>
                        <span>{feature}</span>
                      </div>
                    ))}
                  </div>

                  <button
                    type="button"
                    onClick={() => choose(plan)}
                    disabled={!plan.purchasable}
                    className={`mt-6 inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
                      highlight
                        ? 'bg-tally text-[#150a12] shadow-glow hover:bg-tally-dim'
                        : 'border border-line bg-panel2 text-white hover:border-tally/40 hover:text-white'
                    }`}
                  >
                    <ArrowRight className="h-4 w-4" />
                    {plan.purchasable ? `Get ${plan.name}` : 'Coming soon'}
                  </button>
                </div>
              );
            })}
          </div>
        )}

        <div className="mx-auto mt-6 max-w-3xl rounded-2xl border border-line bg-panel2/60 px-5 py-4">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-ok" />
            <div className="text-xs leading-relaxed text-dim">
              <span className="font-semibold text-white">Nothing charges you automatically.</span> You pay
              for {periodDays} days when you are ready. Need a streamer or two more? Add one for ₦5,500
              for the same period. We email you before your access ends.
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
      </section>

      {/* FAQ */}
      <section id="faq" className="mx-auto max-w-6xl scroll-mt-20 px-4 pb-10 sm:px-6">
        <div className="rounded-[20px] border border-line bg-panel p-5 shadow-card sm:p-7">
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-tally">FAQ</p>
          <h2 className="mt-2 font-display text-xl font-bold tracking-tight text-white">Good to know before you buy.</h2>
          <div className="mt-6 divide-y divide-line rounded-2xl border border-line bg-ink">
            {[
              {
                id: 'retention',
                q: 'How long do clips and recordings stay?',
                a: 'Clips and raw recordings are each kept for 24 hours. Download what you want to keep before the window closes — expired media is not recoverable.',
              },
              {
                id: 'layouts',
                q: 'What layouts can a clip be delivered in?',
                a: 'Default Switch is a straight 16:9 cut of the live frame. The other eight layouts reframe for 9:16 vertical, including Follow Speaker, Letterbox + Blur, Punch-In, Split Screen, Auto Speaker Switch and the Twitch Desktop gameplay layout.',
              },
              {
                id: 'changes',
                q: 'Can I change my streamers mid-period?',
                a: 'Yes — 2 replacements per month are included with every plan, and the same creator on TikTok and Twitch counts as one streamer. Need more than your plan includes? Add a slot for ₦5,500 for the same period.',
              },
              {
                id: 'trial',
                q: 'How does the 24-hour trial work?',
                a: 'Create an account and the trial starts immediately. You pick one streamer added by the admin and that choice is locked for the trial. During the trial you can see and download clips scored 75 to 87.9 from that streamer. Clips scored 88 and above, raw Segments and streamer changes are available on paid plans. When the trial ends your workspace is locked, but you can still sign in and choose a plan.',
              },
              {
                id: 'catalogue',
                q: 'Why can’t I find a streamer in the catalogue?',
                a: 'Clippers can only select streamers the admin has added. Send a request from the Streamers page and the admin will add them. Once added, search the catalogue again and select them.',
              },
              {
                id: 'posting',
                q: 'Do you auto-post to my accounts?',
                a: 'No. Clips are delivered for you to review and download. You post them yourself, in your own style and on your own schedule.',
              },
              {
                id: 'refund',
                q: 'Can I get a refund?',
                a: 'If you never downloaded any clip within 24 hours of payment, you can ask for a full refund. Read the Refund policy for the full terms.',
              },
              {
                id: 'support',
                q: 'How do I reach support?',
                a: `Message us on WhatsApp at ${SUPPORT_WHATSAPP_DISPLAY}. ${SUPPORT_RESPONSE_COPY}`,
              },
            ].map((item) => {
              const open = faqOpen === item.id;
              return (
                <div key={item.id}>
                  <button
                    type="button"
                    onClick={() => setFaqOpen(open ? null : item.id)}
                    className="flex w-full items-center justify-between gap-4 px-4 py-4 text-left"
                  >
                    <span className="text-sm font-semibold text-white">{item.q}</span>
                    <ChevronDown
                      className={`h-4 w-4 shrink-0 text-faint transition-transform ${open ? 'rotate-180 text-white' : ''}`}
                    />
                  </button>
                  {open && <p className="px-4 pb-4 text-xs leading-relaxed text-dim">{item.a}</p>}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      <footer className="border-t border-line bg-panel">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-6 text-xs text-faint sm:px-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-3">
              <Logo className="h-12 w-auto" />
              <span>© {new Date().getFullYear()} Klypa · Live &amp; VOD Clipping Platform</span>
            </div>
            <nav aria-label="Trust pages" className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px]">
              <a href="#/about" className="hover:text-white">About</a>
              <a href="#/retention" className="hover:text-white">24-hour retention</a>
              <a href="#/terms" className="hover:text-white">Terms</a>
              <a href="#/refunds" className="hover:text-white">Refunds</a>
              <a href="#/support" className="hover:text-white">Support</a>
              <a href="#/status" className="hover:text-white">Status</a>
            </nav>
          </div>
          <p className="text-[11px] leading-relaxed">
            Questions before you pay?{' '}
            <a
              href={SUPPORT_WHATSAPP_URL}
              target="_blank"
              rel="noreferrer"
              className="font-semibold text-tally hover:underline"
            >
              WhatsApp support · {SUPPORT_WHATSAPP_DISPLAY}
            </a>
            . {SUPPORT_RESPONSE_COPY}
          </p>
        </div>
      </footer>
    </div>
  );
};
