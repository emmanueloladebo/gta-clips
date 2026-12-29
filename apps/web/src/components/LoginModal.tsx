import React, { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Captions,
  Loader2,
  Lock,
  Radio,
  Scissors,
  ShieldCheck,
  UserPlus,
} from 'lucide-react';
import { inputCls, labelCls } from '../ui';
import { ThemeToggle, Theme } from './ThemeToggle';
import { api } from '../api';
import { Logo } from './Logo';

interface LoginModalProps {
  onLogin: (user: string, pass: string) => Promise<void>;
  theme: Theme;
  onToggleTheme: () => void;
  /** Optional link back to the public pricing page. */
  onBackToPricing?: () => void;
  /** Referral code captured from a pricing link, applied at signup. */
  initialReferral?: string;
  /** Optional message shown above the form, e.g. returning from a payment link. */
  notice?: string;
  /** Called after a successful signup so the app can refresh its auth state. */
  onSignedUp?: () => void;
}

const STEPS = [
  {
    icon: Radio,
    title: 'Always-on capture',
    desc: 'Monitored channels are recorded the moment they go live.',
  },
  {
    icon: Scissors,
    title: 'AI-ranked moments',
    desc: 'Highlights are scored for hook strength, clarity and pacing.',
  },
  {
    icon: Captions,
    title: 'Framed and captioned',
    desc: 'Nine ready layouts with burned-in headlines and captions.',
  },
];

const fieldCls = `${inputCls} h-11 bg-panel2/60`;

export const LoginModal: React.FC<LoginModalProps> = ({
  onLogin,
  theme,
  onToggleTheme,
  onBackToPricing,
  initialReferral = '',
  notice,
  onSignedUp,
}) => {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [email, setEmail] = useState('');
  const [referral, setReferral] = useState(initialReferral);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setIsLoading(true);
    setError(null);

    if (mode === 'signup') {
      if (!email.trim() || !email.includes('@')) {
        setError('Enter a valid email address.');
        setIsLoading(false);
        return;
      }
      if (password.length < 6) {
        setError('Password must be at least 6 characters.');
        setIsLoading(false);
        return;
      }
      try {
        await api.register({
          username: username.trim(),
          email: email.trim(),
          password,
          referral_code: referral.trim() || undefined,
        });
        // Sign straight in; new accounts start on a 24-hour trial.
        await onLogin(username.trim(), password);
        onSignedUp?.();
      } catch (err: any) {
        setError(err.message || 'Could not create your account');
      } finally {
        setIsLoading(false);
      }
      return;
    }

    try {
      await onLogin(username.trim(), password);
    } catch (err: any) {
      setError(err.message || 'Invalid username or password');
    } finally {
      setIsLoading(false);
    }
  };

  const switchMode = (next: 'signin' | 'signup') => {
    setMode(next);
    setError(null);
    setPassword('');
  };

  return (
    <div className="app-canvas min-h-screen w-full">
      <div className="grid min-h-screen lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
        {/* ── Brand panel (always dark, uses the supplied lockup) ── */}
        <aside className="media-contrast relative hidden flex-col justify-between overflow-hidden border-r border-line bg-[#0D081A] px-10 py-10 lg:flex xl:px-14 xl:py-12">
          <div className="flex items-center justify-between">
            <Logo tone="light" className="h-24 w-auto" />
          </div>

          <div className="max-w-[460px] py-10">
            <span className="klypa-rule block h-[3px] w-10 rounded-full" aria-hidden />
            <h1 className="mt-6 font-display text-[38px] font-bold leading-[1.08] tracking-[-0.035em] text-white xl:text-[44px]">
              Live streams in.
              <br />
              Clips worth posting out.
            </h1>
            <p className="mt-5 text-[15px] leading-relaxed text-white/60">
              Klypa records your streamers, finds the strongest moments and prepares them for review
              and download.
            </p>
          </div>

          <ul className="max-w-[430px] divide-y divide-white/10 border-y border-white/10">
            {STEPS.map((step, index) => {
              const Icon = step.icon;
              return (
                <li key={step.title} className="flex items-start gap-4 py-4">
                  <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-[#FF4D4D]">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="flex items-baseline gap-2 text-sm font-semibold text-white">
                      <span className="font-mono text-[10px] text-white/35">0{index + 1}</span>
                      {step.title}
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-white/50">{step.desc}</p>
                  </div>
                </li>
              );
            })}
          </ul>

          <div className="flex items-center gap-2 text-[11px] font-medium text-white/45">
            <ShieldCheck className="h-3.5 w-3.5" />
            Private workspace — your media stays yours.
          </div>
        </aside>

        {/* ── Form panel ──────────────────────────────────────── */}
        <main className="relative flex min-h-screen flex-col bg-ink">
          <header className="flex h-[72px] shrink-0 items-center justify-between px-5 sm:px-8">
            <div className="lg:hidden">
              <Logo className="h-12 w-auto" />
            </div>
            <div className="hidden lg:block">
              {onBackToPricing && (
                <button
                  type="button"
                  onClick={onBackToPricing}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-dim transition-colors hover:text-white"
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  Back to pricing
                </button>
              )}
            </div>
            <ThemeToggle theme={theme} onToggle={onToggleTheme} />
          </header>

          <div className="flex flex-1 items-center justify-center px-5 pb-16 pt-4 sm:px-8">
            <div className="w-full max-w-[400px]">
              <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-tally">
                Klypa account
              </p>
              <h2 className="mt-2 font-display text-[28px] font-bold leading-tight tracking-[-0.03em] text-white sm:text-[32px]">
                {mode === 'signup' ? 'Create your account' : 'Welcome back'}
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-dim">
                {mode === 'signup'
                  ? 'Create your login and get a 24-hour trial with one locked streamer and clips scored 75 to 87.9. Choose a paid plan when you are ready to unlock all clips and Segments.'
                  : 'Sign in to your clipping workspace.'}
              </p>

              {notice && (
                <div
                  role="status"
                  className="mt-5 rounded-xl border border-tally/30 bg-tally/10 px-3.5 py-2.5 text-xs leading-relaxed text-white"
                >
                  {notice}
                </div>
              )}

              {/* Mode switch */}
              <div
                role="tablist"
                aria-label="Account mode"
                className="mt-7 grid grid-cols-2 gap-1 rounded-xl border border-line bg-panel p-1"
              >
                {(
                  [
                    { key: 'signin', label: 'Sign in' },
                    { key: 'signup', label: 'Create account' },
                  ] as const
                ).map((tab) => {
                  const active = mode === tab.key;
                  return (
                    <button
                      key={tab.key}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => switchMode(tab.key)}
                      className={`rounded-lg px-3 py-2 text-xs font-semibold transition-colors ${
                        active
                          ? 'bg-raise text-white shadow-sm'
                          : 'text-dim hover:text-white'
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              {error && (
                <div
                  role="alert"
                  className="mt-5 rounded-xl border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs font-medium text-danger"
                >
                  {error}
                </div>
              )}

              <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate={false}>
                <div>
                  <label htmlFor="klypa-username" className={labelCls}>
                    Username
                  </label>
                  <input
                    id="klypa-username"
                    type="text"
                    required
                    autoComplete="username"
                    placeholder="yourname"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className={fieldCls}
                  />
                </div>

                {mode === 'signup' && (
                  <div>
                    <label htmlFor="klypa-email" className={labelCls}>
                      Email
                    </label>
                    <input
                      id="klypa-email"
                      type="email"
                      required
                      autoComplete="email"
                      inputMode="email"
                      placeholder="you@yourdomain.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className={fieldCls}
                    />
                  </div>
                )}

                <div>
                  <label htmlFor="klypa-password" className={labelCls}>
                    Password
                  </label>
                  <input
                    id="klypa-password"
                    type="password"
                    required
                    autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                    placeholder="Enter your password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className={fieldCls}
                  />
                </div>

                {mode === 'signup' && (
                  <div>
                    <label htmlFor="klypa-referral" className={labelCls}>
                      Referral code{' '}
                      <span className="font-normal normal-case text-faint">(optional)</span>
                    </label>
                    <input
                      id="klypa-referral"
                      type="text"
                      autoComplete="off"
                      placeholder="e.g. K3M9QXAB"
                      value={referral}
                      onChange={(e) => setReferral(e.target.value.toUpperCase())}
                      className={fieldCls}
                    />
                  </div>
                )}

                <button
                  type="submit"
                  disabled={isLoading || !username || !password}
                  className="mt-2 inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-tally px-4 text-sm font-bold text-[#150a12] shadow-glow transition-colors hover:bg-tally-dim disabled:cursor-not-allowed disabled:bg-raise disabled:text-faint disabled:opacity-100 disabled:shadow-none"
                >
                  {isLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : mode === 'signup' ? (
                    <UserPlus className="h-4 w-4" />
                  ) : (
                    <Lock className="h-4 w-4" />
                  )}
                  {isLoading
                    ? mode === 'signup'
                      ? 'Creating account…'
                      : 'Signing in…'
                    : mode === 'signup'
                      ? 'Create account'
                      : 'Sign in'}
                </button>
              </form>

              <p className="mt-6 text-center text-[11px] leading-relaxed text-faint">
                {mode === 'signup'
                  ? 'Your 24-hour trial starts right away with one locked streamer. No card needed — you only pay when you choose a plan.'
                  : 'Having trouble signing in? Ask your workspace administrator.'}
              </p>

              {onBackToPricing && (
                <button
                  type="button"
                  onClick={onBackToPricing}
                  className="mt-4 inline-flex w-full items-center justify-center gap-1.5 text-xs font-semibold text-accent transition-colors hover:text-white"
                >
                  View plans and pricing
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          <footer className="shrink-0 px-5 pb-6 text-center text-[10px] text-faint sm:px-8">
            © {new Date().getFullYear()} Klypa · Live &amp; VOD Clipping Platform
          </footer>
        </main>
      </div>
    </div>
  );
};
