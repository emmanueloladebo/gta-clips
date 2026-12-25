import React, { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';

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

const LIGHT_COLORS = ['#ef4444', '#f59e0b', '#22c55e', '#f8fafc', '#fb7185', '#fde68a'];
const RIBBON_COLORS = ['#f59e0b', '#fbbf24', '#ef4444', '#22c55e', '#38bdf8', '#fde68a'];

export const ChristmasOverlay: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [bannerOpen, setBannerOpen] = useState(true);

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

      // Soft snowfall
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

      // Boxing Day ribbon confetti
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

  const bulbs = Array.from({ length: 24 }, (_, i) => i);

  return (
    <div
      className="pointer-events-none fixed inset-0 z-40 overflow-hidden"
      aria-hidden="true"
    >
      {/* Subtle canvas snowfall + Boxing Day ribbon confetti */}
      <canvas ref={canvasRef} className="h-full w-full opacity-90" />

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
              · Unwrap your top clips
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

      {/* Bottom-left stacked Boxing Day gifts with warm glow */}
      <div className="fixed bottom-3 left-3 hidden items-end gap-2 sm:flex">
        <div className="relative flex items-end gap-1.5">
          <div className="absolute -inset-2 rounded-full bg-amber-500/15 blur-xl" />
          <svg width="64" height="64" viewBox="0 0 48 48" fill="none" className="relative drop-shadow-2xl">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#b91c1c" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#dc2626" />
            <rect x="21" y="13" width="6" height="29" fill="#fbbf24" />
            <rect x="6" y="27" width="36" height="4" fill="#fbbf24" opacity="0.9" />
            <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fde68a" />
            <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
          </svg>
          <svg width="46" height="46" viewBox="0 0 48 48" fill="none" className="relative drop-shadow-2xl -ml-3">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#15803d" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#16a34a" />
            <rect x="21" y="13" width="6" height="29" fill="#f8fafc" opacity="0.95" />
            <rect x="6" y="27" width="36" height="4" fill="#f8fafc" opacity="0.85" />
            <path d="M24 13C20 7 13 7 15 11.5C16 13 20 13 24 13Z" fill="#e2e8f0" />
            <path d="M24 13C28 7 35 7 33 11.5C32 13 28 13 24 13Z" fill="#cbd5e1" />
          </svg>
        </div>
      </div>

      {/* Bottom-right stacked Boxing Day gift with gold glow */}
      <div className="fixed bottom-3 right-3 hidden items-end gap-1.5 md:flex">
        <div className="relative flex items-end">
          <div className="absolute -inset-2 rounded-full bg-blue-500/15 blur-xl" />
          <svg width="58" height="58" viewBox="0 0 48 48" fill="none" className="relative drop-shadow-2xl">
            <rect x="6" y="18" width="36" height="24" rx="4" fill="#1d4ed8" />
            <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#2563eb" />
            <rect x="21" y="13" width="6" height="29" fill="#fde68a" />
            <rect x="6" y="27" width="36" height="4" fill="#fde68a" opacity="0.85" />
            <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fef08a" />
            <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
          </svg>
        </div>
      </div>
    </div>
  );
};
