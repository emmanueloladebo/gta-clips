import React, { useState } from 'react';
import { LogIn, Scissors, Radio, Sparkles, Wand2, ShieldCheck, Loader2 } from 'lucide-react';
import { inputCls, labelCls, btnPrimary } from '../ui';
import { ThemeToggle, Theme } from './ThemeToggle';
import { api } from '../api';

interface LoginModalProps {
  onLogin: (user: string, pass: string) => Promise<void>;
  theme: Theme;
  onToggleTheme: () => void;
  /** Optional link back to the public pricing page. */
  onBackToPricing?: () => void;
  /** Referral code captured from a pricing link, applied at signup. */
  initialReferral?: string;
  /** Called after a successful signup so the app can refresh its auth state. */
  onSignedUp?: () => void;
}

const FEATURES = [
  { icon: Radio, title: 'Always-on capture', desc: 'Monitored channels are recorded the instant they go live.' },
  { icon: Sparkles, title: 'AI moment scoring', desc: 'Every highlight is ranked for hook strength and clarity.' },
  { icon: Wand2, title: 'Frame & caption', desc: 'Eight broadcast layouts with burned-in, on-brand headlines.' },
];

export const LoginModal: React.FC<LoginModalProps> = ({
  onLogin,
  theme,
  onToggleTheme,
  onBackToPricing,
  initialReferral = '',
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
        // Sign straight in; a new account has no plan until it buys one.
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
    <div className="app-canvas isolate grid min-h-screen w-full overflow-y-auto lg:grid-cols-[1.05fr_1fr]">
      {/* ── Brand / story panel ───────────────────────────────── */}
      <aside className="brand-story relative hidden flex-col justify-between gap-12 overflow-hidden bg-accent p-10 lg:flex xl:p-14">

        <div className="relative flex shrink-0 items-center gap-3">
          <div className="brand-mark relative flex h-11 w-11 items-center justify-center rounded-2xl bg-tally">
            <Scissors className="h-5 w-5" />
            <span className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-accent bg-tally" />
          </div>
          <div>
            <div className="font-display text-base font-bold tracking-tight text-white">Clip Studio</div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.24em] text-white/70">Live Pipeline</div>
          </div>
        </div>

        <div className="relative flex flex-col gap-10">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-white/25 bg-white/10 px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-white">
              <span className="h-1.5 w-1.5 rounded-full bg-[#F0B56B]" />
              Highlight engine
            </span>
            <h1 className="mt-6 font-display text-4xl font-bold leading-[1.12] tracking-tight text-white xl:text-5xl">
              Turn live streams
              <br />
              into viral clips,
              <br />
              <span className="text-tally">automatically.</span>
            </h1>
            <p className="mt-4 max-w-md text-sm leading-relaxed text-white/75 text-balance">
              Clip Studio watches your channels, cuts the sharpest moments, frames them for vertical,
              and lines them up for review — so you only ship the best.
            </p>
          </div>

          <ul className="space-y-5">
            {FEATURES.map((f) => {
              const Icon = f.icon;
              return (
                <li key={f.title} className="flex items-start gap-3.5">
                  <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/20 bg-white/10 text-white">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="text-sm font-semibold text-white">{f.title}</p>
                    <p className="mt-1 text-xs leading-relaxed text-white/70">{f.desc}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="relative flex shrink-0 items-center gap-2 border-t border-white/10 pt-5 text-[11px] font-medium text-white/60">
          <ShieldCheck className="h-3.5 w-3.5" />
          Private workspace · your media stays yours
        </div>
      </aside>

      {/* ── Sign-in form ──────────────────────────────────────── */}
      <main className="relative flex items-center justify-center px-5 py-12 sm:px-8">
        <div className="absolute right-5 top-5 sm:right-8 sm:top-8">
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </div>
        <div className="w-full max-w-sm">
          {/* Compact brand for mobile */}
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="brand-mark relative flex h-10 w-10 items-center justify-center rounded-xl bg-tally">
              <Scissors className="h-4 w-4" />
            </div>
            <div>
              <div className="font-display text-sm font-bold tracking-tight text-white">Clip Studio</div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.24em] text-faint">Live Pipeline</div>
            </div>
          </div>

          <h2 className="font-display text-2xl font-bold tracking-tight text-white">
            {mode === 'signup' ? 'Create your account' : 'Welcome back'}
          </h2>
          <p className="mt-1.5 text-sm text-dim">
            {mode === 'signup'
              ? 'Sign up, then choose a plan to start clipping.'
              : 'Sign in to the highlight studio.'}
          </p>

          {error && (
            <div className="mt-5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs font-medium text-rose-300">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label className={labelCls}>Username</label>
              <input
                type="text"
                required
                autoComplete="username"
                placeholder="yourname"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className={inputCls}
              />
            </div>

            {mode === 'signup' && (
              <div>
                <label className={labelCls}>Email</label>
                <input
                  type="email"
                  required
                  autoComplete="email"
                  inputMode="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={inputCls}
                />
              </div>
            )}

            <div>
              <label className={labelCls}>Password</label>
              <input
                type="password"
                required
                autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                placeholder="••••••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={inputCls}
              />
            </div>

            {mode === 'signup' && (
              <div>
                <label className={labelCls}>
                  Referral code <span className="font-normal normal-case text-faint">— optional</span>
                </label>
                <input
                  type="text"
                  autoComplete="off"
                  placeholder="e.g. K3M9QXAB"
                  value={referral}
                  onChange={(e) => setReferral(e.target.value.toUpperCase())}
                  className={inputCls}
                />
              </div>
            )}

            <button
              type="submit"
              disabled={isLoading || !username || !password}
              className={`${btnPrimary} mt-2 w-full py-3`}
            >
              {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <LogIn className="h-4 w-4" />}
              {isLoading
                ? mode === 'signup' ? 'Creating account…' : 'Signing in…'
                : mode === 'signup' ? 'Create account' : 'Sign in'}
            </button>
          </form>

          <button
            type="button"
            onClick={() => switchMode(mode === 'signup' ? 'signin' : 'signup')}
            className="mt-4 w-full text-center text-xs font-semibold text-tally hover:underline"
          >
            {mode === 'signup'
              ? 'Already have an account? Sign in'
              : 'New here? Create an account'}
          </button>

          <p className="mt-6 text-center text-[11px] leading-relaxed text-faint">
            {mode === 'signup'
              ? 'Creating an account is free. You only pay when you choose a plan.'
              : 'Having trouble signing in? Ask your administrator.'}
          </p>
          {onBackToPricing && (
            <button
              type="button"
              onClick={onBackToPricing}
              className="mt-3 block w-full text-center text-[11px] font-semibold text-tally hover:underline"
            >
              View plans and pricing
            </button>
          )}
        </div>
      </main>
    </div>
  );
};
