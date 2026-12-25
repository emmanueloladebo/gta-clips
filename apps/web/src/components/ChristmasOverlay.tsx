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
    </div>
  );
};
