import React, { useEffect, useRef, useState } from 'react';
import { X, Gift, Lock, RotateCw, MessageCircle } from 'lucide-react';
import { SUPPORT_WHATSAPP_URL } from '../support';

interface Flake {
  x: number;
  y: number;
  r: number;
  vy: number;
  vx: number;
  opacity: number;
  sway: number;
  swaySpeed: number;
}

interface RibbonPiece {
  x: number;
  y: number;
  w: number;
  h: number;
  vy: number;
  vx: number;
  rot: number;
  rotSpeed: number;
  color: string;
  opacity: number;
}

interface MysteryReward {
  id: string;
  label: string;
  detail: string;
  won: boolean;
  accent: string;
  weight: number;
}

const STORAGE_KEY = 'klypa_boxing_day_2026_v2';

const REWARDS: MysteryReward[] = [
  {
    id: 'empty_box',
    label: 'Empty Box',
    detail: 'Nothing inside this time — better luck next holiday!',
    won: false,
    accent: '#94a3b8',
    weight: 50,
  },
  {
    id: 'discount_20',
    label: '20% Off Next Renewal',
    detail: 'Screenshot this and send it to your admin to claim 20% off your next renewal.',
    won: true,
    accent: '#38bdf8',
    weight: 30,
  },
  {
    id: 'free_week',
    label: 'Free Extra 1 Week',
    detail: 'Rare pull! Screenshot this and send it to your admin to add 7 free days.',
    won: true,
    accent: '#34d399',
    weight: 14,
  },
  {
    id: 'free_streamer_slot',
    label: '1 Free Streamer Slot',
    detail: 'Jackpot! Screenshot this and send it to your admin to unlock 1 extra streamer slot.',
    won: true,
    accent: '#fbbf24',
    weight: 6,
  },
];

const pickWeightedReward = (): MysteryReward => {
  const total = REWARDS.reduce((sum, r) => sum + r.weight, 0);
  let roll = Math.random() * total;
  for (const r of REWARDS) {
    roll -= r.weight;
    if (roll <= 0) return r;
  }
  return REWARDS[0];
};

const LIGHT_COLORS = ['#ef4444', '#f59e0b', '#22c55e', '#f8fafc', '#fb7185', '#fde68a'];
const RIBBON_COLORS = ['#f59e0b', '#fbbf24', '#ef4444', '#22c55e', '#38bdf8', '#fde68a'];

export const ChristmasOverlay: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [bannerOpen, setBannerOpen] = useState(true);
  const [boxOpen, setBoxOpen] = useState(false);
  const [spinning, setSpinning] = useState(false);
  const [spinText, setSpinText] = useState('Ready to unwrap');
  const [result, setResult] = useState<MysteryReward | null>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (!saved) return null;
      return JSON.parse(saved) as MysteryReward;
    } catch {
      return null;
    }
  });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (prefersReduced) return;

    const count = Math.min(75, Math.max(28, Math.floor(width / 22)));
    const flakes: Flake[] = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      r: 0.9 + Math.random() * 2.6,
      vy: 0.35 + Math.random() * 0.95,
      vx: -0.18 + Math.random() * 0.36,
      opacity: 0.18 + Math.random() * 0.45,
      sway: Math.random() * Math.PI * 2,
      swaySpeed: 0.008 + Math.random() * 0.015,
    }));

    const ribbonCount = Math.min(26, Math.max(12, Math.floor(width / 60)));
    const ribbons: RibbonPiece[] = Array.from({ length: ribbonCount }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      w: 5 + Math.random() * 7,
      h: 2.5 + Math.random() * 3.5,
      vy: 0.45 + Math.random() * 0.85,
      vx: -0.35 + Math.random() * 0.7,
      rot: Math.random() * Math.PI * 2,
      rotSpeed: -0.04 + Math.random() * 0.08,
      color: RIBBON_COLORS[Math.floor(Math.random() * RIBBON_COLORS.length)],
      opacity: 0.25 + Math.random() * 0.4,
    }));

    let rafId = 0;
    const onResize = () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    };
    window.addEventListener('resize', onResize);

    const draw = () => {
      ctx.clearRect(0, 0, width, height);

      for (const f of flakes) {
        f.sway += f.swaySpeed;
        f.x += f.vx + Math.sin(f.sway) * 0.28;
        f.y += f.vy;

        if (f.y > height + 6) {
          f.y = -6;
          f.x = Math.random() * width;
        }
        if (f.x > width + 6) f.x = -6;
        if (f.x < -6) f.x = width + 6;

        const grad = ctx.createRadialGradient(f.x, f.y, 0, f.x, f.y, f.r * 2.1);
        grad.addColorStop(0, `rgba(255, 255, 255, ${f.opacity})`);
        grad.addColorStop(0.55, `rgba(226, 232, 240, ${f.opacity * 0.5})`);
        grad.addColorStop(1, 'rgba(255, 255, 255, 0)');

        ctx.beginPath();
        ctx.fillStyle = grad;
        ctx.arc(f.x, f.y, f.r * 2.1, 0, Math.PI * 2);
        ctx.fill();
      }

      for (const r of ribbons) {
        r.x += r.vx;
        r.y += r.vy;
        r.rot += r.rotSpeed;

        if (r.y > height + 10) {
          r.y = -10;
          r.x = Math.random() * width;
        }
        if (r.x > width + 10) r.x = -10;
        if (r.x < -10) r.x = width + 10;

        ctx.save();
        ctx.translate(r.x, r.y);
        ctx.rotate(r.rot);
        ctx.globalAlpha = r.opacity;
        ctx.fillStyle = r.color;
        ctx.fillRect(-r.w / 2, -r.h / 2, r.w, r.h);
        ctx.restore();
      }

      rafId = window.requestAnimationFrame(draw);
    };

    rafId = window.requestAnimationFrame(draw);
    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', onResize);
    };
  }, []);

  const handleSpin = () => {
    if (result || spinning) return;
    setSpinning(true);
    let ticks = 0;
    const totalTicks = 18;
    const timer = window.setInterval(() => {
      const preview = REWARDS[ticks % REWARDS.length];
      setSpinText(preview.label);
      ticks += 1;
      if (ticks >= totalTicks) {
        window.clearInterval(timer);
        const picked = pickWeightedReward();
        setResult(picked);
        setSpinText(picked.label);
        setSpinning(false);
        try {
          localStorage.setItem(STORAGE_KEY, JSON.stringify(picked));
        } catch {
          // ignore storage restrictions
        }
      }
    }, 110);
  };

  const bulbs = Array.from({ length: 24 }, (_, i) => i);

  return (
    <div
      className="pointer-events-none fixed inset-0 z-[60] overflow-hidden"
      aria-hidden="false"
    >
      {/* Subtle canvas snowfall + Boxing Day ribbon confetti */}
      <canvas ref={canvasRef} className="h-full w-full opacity-90" />

      {/* Thick snow frame around the dashboard edges */}
      <div
        className="pointer-events-none fixed inset-0 z-30"
        style={{
          boxShadow:
            'inset 0 18px 28px -8px rgba(241, 245, 249, 0.28), inset 0 -22px 32px -8px rgba(241, 245, 249, 0.32), inset 16px 0 26px -10px rgba(226, 232, 240, 0.22), inset -16px 0 26px -10px rgba(226, 232, 240, 0.22)',
        }}
      />
      {/* Top snowdrift ledge */}
      <svg
        viewBox="0 0 1440 44"
        preserveAspectRatio="none"
        className="pointer-events-none fixed inset-x-0 top-0 z-30 h-6 w-full opacity-80 sm:h-7"
      >
        <path
          d="M0,0 L1440,0 L1440,18 C1390,30 1330,10 1270,22 C1210,34 1150,12 1080,24 C1010,36 940,14 870,26 C800,38 730,12 660,24 C590,36 520,10 450,22 C380,34 310,14 240,26 C170,38 90,12 0,24 Z"
          fill="url(#snowTopGrad)"
        />
        <defs>
          <linearGradient id="snowTopGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#ffffff" stopOpacity="0.95" />
            <stop offset="70%" stopColor="#e2e8f0" stopOpacity="0.65" />
            <stop offset="100%" stopColor="#cbd5e1" stopOpacity="0" />
          </linearGradient>
        </defs>
      </svg>
      {/* Bottom snowbank ledge */}
      <svg
        viewBox="0 0 1440 52"
        preserveAspectRatio="none"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-30 h-7 w-full opacity-85 sm:h-9"
      >
        <path
          d="M0,52 L1440,52 L1440,22 C1360,8 1280,32 1190,18 C1100,6 1020,30 930,16 C840,4 760,28 670,18 C580,8 490,32 400,20 C310,8 220,30 130,18 C70,10 30,22 0,28 Z"
          fill="url(#snowBottomGrad)"
        />
        <defs>
          <linearGradient id="snowBottomGrad" x1="0" y1="1" x2="0" y2="0">
            <stop offset="0%" stopColor="#f8fafc" stopOpacity="0.95" />
            <stop offset="65%" stopColor="#e2e8f0" stopOpacity="0.6" />
            <stop offset="100%" stopColor="#cbd5e1" stopOpacity="0" />
          </linearGradient>
        </defs>
      </svg>

      {/* Delicate top fairy-light strand */}
      <div className="fixed inset-x-0 top-0 h-5 flex items-start justify-around overflow-hidden opacity-80">
        {bulbs.map((i) => {
          const color = LIGHT_COLORS[i % LIGHT_COLORS.length];
          const delay = `${(i % 6) * 0.45}s`;
          const drop = i % 2 === 0 ? 'mt-0.5' : 'mt-1.5';
          return (
            <div key={i} className={`flex flex-col items-center ${drop}`}>
              <span className="h-1 w-1 rounded-full bg-zinc-700" />
              <span
                className="h-1.5 w-1.5 rounded-full animate-pulse"
                style={{
                  backgroundColor: color,
                  boxShadow: `0 0 8px 2px ${color}88`,
                  animationDelay: delay,
                  animationDuration: '2.8s',
                }}
              />
            </div>
          );
        })}
      </div>

      {/* Dismissible Boxing Day floating banner */}
      {bannerOpen && (
        <div className="pointer-events-auto fixed left-1/2 top-5 -translate-x-1/2 z-50">
          <div className="flex items-center gap-2.5 rounded-full border border-amber-400/45 bg-zinc-950/90 px-4 py-1.5 shadow-[0_8px_30px_rgba(245,158,11,0.22)] backdrop-blur-md">
            <svg width="16" height="16" viewBox="0 0 48 48" fill="none" className="shrink-0">
              <rect x="6" y="18" width="36" height="24" rx="4" fill="#dc2626" />
              <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#ef4444" />
              <rect x="21" y="13" width="6" height="29" fill="#fbbf24" />
              <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fde68a" />
              <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
            </svg>
            <span className="whitespace-nowrap text-[11px] font-bold tracking-wide text-amber-200">
              Happy Boxing Day
            </span>
            <span className="hidden text-[11px] text-zinc-400 sm:inline">
              · Tap a gift box below
            </span>
            <button
              type="button"
              onClick={() => setBannerOpen(false)}
              className="ml-1 inline-flex h-4 w-4 items-center justify-center rounded-full text-zinc-400 hover:bg-zinc-800 hover:text-white"
              aria-label="Close Boxing Day banner"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        </div>
      )}

      {/* Bottom-left clickable Boxing Day gift stack (sits above mobile bottom nav) */}
      <button
        type="button"
        onClick={() => setBoxOpen(true)}
        className="pointer-events-auto fixed bottom-20 left-3 flex items-end gap-2 transition-transform hover:scale-105 focus:outline-none sm:bottom-3"
        title={result ? 'View your Boxing Day result (locked)' : 'Open the hidden Boxing Day gift box'}
      >
        <div className="relative flex items-end gap-1.5">
          <div className="absolute -inset-2 rounded-full bg-amber-500/20 blur-xl" />
          <svg viewBox="0 0 48 48" fill="none" className="relative h-12 w-12 drop-shadow-2xl sm:h-16 sm:w-16">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#b91c1c" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#dc2626" />
            <rect x="21" y="13" width="6" height="29" fill="#fbbf24" />
            <rect x="6" y="27" width="36" height="4" fill="#fbbf24" opacity="0.9" />
            <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fde68a" />
            <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
          </svg>
          <svg viewBox="0 0 48 48" fill="none" className="relative -ml-3 h-9 w-9 drop-shadow-2xl sm:h-[46px] sm:w-[46px]">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#15803d" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#16a34a" />
            <rect x="21" y="13" width="6" height="29" fill="#f8fafc" opacity="0.95" />
            <rect x="6" y="27" width="36" height="4" fill="#f8fafc" opacity="0.85" />
            <path d="M24 13C20 7 13 7 15 11.5C16 13 20 13 24 13Z" fill="#e2e8f0" />
            <path d="M24 13C28 7 35 7 33 11.5C32 13 28 13 24 13Z" fill="#cbd5e1" />
          </svg>
        </div>
      </button>

      {/* Bottom-right clickable Boxing Day gift */}
      <button
        type="button"
        onClick={() => setBoxOpen(true)}
        className="pointer-events-auto fixed bottom-3 right-3 hidden items-end transition-transform hover:scale-105 md:flex focus:outline-none"
        title={result ? 'View your Boxing Day result (locked)' : 'Open the hidden Boxing Day gift box'}
      >
        <div className="relative flex items-end">
          <div className="absolute -inset-2 rounded-full bg-blue-500/20 blur-xl" />
          <svg width="58" height="58" viewBox="0 0 48 48" fill="none" className="relative drop-shadow-2xl">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#1d4ed8" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#2563eb" />
            <rect x="21" y="13" width="6" height="29" fill="#fde68a" />
            <rect x="6" y="27" width="36" height="4" fill="#fde68a" opacity="0.85" />
            <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fef08a" />
            <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
          </svg>
        </div>
      </button>

      {/* Mystery Box Spinner Modal (locked after one attempt) */}
      {boxOpen && (
        <div className="pointer-events-auto fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-sm rounded-2xl border border-amber-400/30 bg-zinc-950 p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300 border border-amber-400/30">
                  <Gift className="h-4 w-4" />
                </span>
                <div>
                  <h3 className="text-sm font-bold text-white">Boxing Day Mystery Box</h3>
                  <p className="text-[11px] text-zinc-400">One unwrap per browser · locked after spin</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setBoxOpen(false)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-900 hover:text-white"
                aria-label="Close mystery box"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-5 rounded-xl border border-zinc-800 bg-zinc-900/80 p-5 text-center">
              {result ? (
                <div className="space-y-3">
                  <div className="inline-flex items-center gap-1.5 rounded-full border border-zinc-700 bg-zinc-950 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-zinc-400">
                    <Lock className="h-3 w-3" /> Locked
                  </div>
                  <p className="text-base font-extrabold" style={{ color: result.accent }}>
                    {result.label}
                  </p>
                  <p className="text-xs leading-relaxed text-zinc-400">{result.detail}</p>
                  {result.won && (
                    <a
                      href={`${SUPPORT_WHATSAPP_URL}?text=${encodeURIComponent(
                        `Hi! I unwrapped the Boxing Day Mystery Box on Klypa and won: ${result.label}. Here is my screenshot to claim it!`
                      )}`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-bold text-white transition-colors hover:bg-emerald-500"
                    >
                      <MessageCircle className="h-4 w-4" />
                      Claim on WhatsApp
                    </a>
                  )}
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex h-12 items-center justify-center rounded-lg border border-dashed border-amber-400/35 bg-zinc-950/70 px-3">
                    <span className={`text-sm font-bold ${spinning ? 'text-amber-300 animate-pulse' : 'text-zinc-200'}`}>
                      {spinText}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={handleSpin}
                    disabled={spinning}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-500 px-4 py-2.5 text-xs font-extrabold text-zinc-950 transition-colors hover:bg-amber-400 disabled:opacity-60"
                  >
                    <RotateCw className={`h-3.5 w-3.5 ${spinning ? 'animate-spin' : ''}`} />
                    {spinning ? 'Unwrapping…' : 'Spin & Unwrap Box'}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
