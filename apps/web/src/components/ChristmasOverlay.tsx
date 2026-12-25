import React, { useEffect, useRef } from 'react';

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

const LIGHT_COLORS = ['#ef4444', '#f59e0b', '#22c55e', '#f8fafc', '#fb7185', '#fde68a'];

export const ChristmasOverlay: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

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
      {/* Subtle canvas snowfall */}
      <canvas ref={canvasRef} className="h-full w-full opacity-90" />

      {/* Delicate top fairy-light strand */}
      <div className="fixed inset-x-0 top-0 h-5 flex items-start justify-around overflow-hidden opacity-70">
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

      {/* Boxing Day gift boxes (real SVG artwork, no emojis) */}
      <div className="fixed bottom-3 left-3 hidden items-end gap-2 opacity-80 sm:flex">
        <svg width="46" height="46" viewBox="0 0 48 48" fill="none" className="drop-shadow-lg">
          <rect x="6" y="18" width="36" height="24" rx="4" fill="#b91c1c" />
          <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#dc2626" />
          <rect x="21" y="13" width="6" height="29" fill="#fbbf24" />
          <rect x="6" y="27" width="36" height="4" fill="#fbbf24" opacity="0.85" />
          <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fde68a" />
          <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
        </svg>
        <svg width="32" height="32" viewBox="0 0 48 48" fill="none" className="drop-shadow-lg">
          <rect x="6" y="18" width="36" height="24" rx="4" fill="#15803d" />
          <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#16a34a" />
          <rect x="21" y="13" width="6" height="29" fill="#f8fafc" opacity="0.9" />
          <path d="M24 13C20 7 13 7 15 11.5C16 13 20 13 24 13Z" fill="#e2e8f0" />
          <path d="M24 13C28 7 35 7 33 11.5C32 13 28 13 24 13Z" fill="#cbd5e1" />
        </svg>
        <span className="mb-1 rounded-full border border-amber-400/35 bg-zinc-950/75 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-amber-200 backdrop-blur-sm">
          Boxing Day
        </span>
      </div>

      <div className="fixed bottom-3 right-3 hidden opacity-75 md:block">
        <svg width="40" height="40" viewBox="0 0 48 48" fill="none" className="drop-shadow-lg">
          <rect x="6" y="18" width="36" height="24" rx="4" fill="#1d4ed8" />
          <rect x="4" y="13" width="40" height="8" rx="2.5" fill="#2563eb" />
          <rect x="21" y="13" width="6" height="29" fill="#fde68a" />
          <path d="M24 13C20 6 12 6 14 11C15 13 20 13 24 13Z" fill="#fef08a" />
          <path d="M24 13C28 6 36 6 34 11C33 13 28 13 24 13Z" fill="#f59e0b" />
        </svg>
      </div>
    </div>
  );
};
