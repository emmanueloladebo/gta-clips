import React, { useState } from 'react';
import { LogIn, Scissors, Radio, Sparkles, Wand2, ShieldCheck, Loader2 } from 'lucide-react';
import { inputCls, labelCls, btnPrimary } from '../ui';

interface LoginModalProps {
  onLogin: (user: string, pass: string) => Promise<void>;
}

const FEATURES = [
  { icon: Radio, title: 'Always-on capture', desc: 'Monitored channels are recorded the instant they go live.' },
  { icon: Sparkles, title: 'AI moment scoring', desc: 'Every highlight is ranked for hook strength and clarity.' },
  { icon: Wand2, title: 'Frame & caption', desc: 'Eight broadcast layouts with burned-in, on-brand headlines.' },
];

export const LoginModal: React.FC<LoginModalProps> = ({ onLogin }) => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setIsLoading(true);
    setError(null);
    try {
      await onLogin(username.trim(), password);
    } catch (err: any) {
      setError(err.message || 'Invalid username or password');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] grid overflow-y-auto bg-ink lg:grid-cols-[1.05fr_1fr]">
      {/* ── Brand / story panel ───────────────────────────────── */}
      <aside className="relative hidden flex-col justify-between overflow-hidden border-r border-line bg-panel p-10 lg:flex xl:p-14">
        <div className="absolute inset-0 bg-grid opacity-[0.55]" />
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-tally/20 blur-[120px]" />
        <div className="pointer-events-none absolute -bottom-32 -left-24 h-80 w-80 rounded-full bg-sky-500/10 blur-[130px]" />

        <div className="relative flex items-center gap-3">
          <div className="relative flex h-11 w-11 items-center justify-center rounded-2xl bg-tally text-white shadow-glow">
            <Scissors className="h-5 w-5" />
            <span className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-panel bg-tally animate-pulse-soft" />
          </div>
          <div>
            <div className="font-display text-base font-bold tracking-tight text-white">Clip Studio</div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.24em] text-faint">Live Pipeline</div>
          </div>
        </div>

        <div className="relative space-y-7">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-tally/30 bg-tally/10 px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-[#FF8A73]">
              <span className="h-1.5 w-1.5 rounded-full bg-tally animate-pulse-soft" />
              Highlight engine
            </span>
            <h1 className="mt-5 font-display text-4xl font-bold leading-[1.08] tracking-tight text-white xl:text-5xl">
              Turn live streams
              <br />
              into viral clips,
              <span className="text-tally"> automatically.</span>
            </h1>
            <p className="mt-5 max-w-md text-sm leading-relaxed text-dim text-balance">
              Clip Studio watches your channels, cuts the sharpest moments, frames them for vertical,
              and lines them up for review — so you only ship the best.
            </p>
          </div>

          <ul className="space-y-4">
            {FEATURES.map((f) => {
              const Icon = f.icon;
              return (
                <li key={f.title} className="flex items-start gap-3.5">
                  <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-line bg-ink text-tally">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="text-sm font-semibold text-white">{f.title}</p>
                    <p className="text-xs leading-relaxed text-dim">{f.desc}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="relative flex items-center gap-2 text-[11px] font-medium text-faint">
          <ShieldCheck className="h-3.5 w-3.5" />
          Private workspace · your media stays yours
        </div>
      </aside>

      {/* ── Sign-in form ──────────────────────────────────────── */}
      <main className="flex items-center justify-center px-5 py-12 sm:px-8">
        <div className="w-full max-w-sm">
          {/* Compact brand for mobile */}
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-tally text-white shadow-glow">
              <Scissors className="h-4 w-4" />
            </div>
            <div>
              <div className="font-display text-sm font-bold tracking-tight text-white">Clip Studio</div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.24em] text-faint">Live Pipeline</div>
            </div>
          </div>

          <h2 className="font-display text-2xl font-bold tracking-tight text-white">Welcome back</h2>
          <p className="mt-1.5 text-sm text-dim">Sign in to the highlight studio.</p>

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
                placeholder="you@studio"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className={inputCls}
              />
            </div>

            <div>
              <label className={labelCls}>Password</label>
              <input
                type="password"
                required
                autoComplete="current-password"
                placeholder="••••••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={inputCls}
              />
            </div>

            <button
              type="submit"
              disabled={isLoading || !username || !password}
              className={`${btnPrimary} mt-2 w-full py-3`}
            >
              {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <LogIn className="h-4 w-4" />}
              {isLoading ? 'Signing in…' : 'Sign in'}
            </button>
          </form>

          <p className="mt-8 text-center text-[11px] leading-relaxed text-faint">
            Access is provisioned by an administrator.
          </p>
        </div>
      </main>
    </div>
  );
};
