/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'system-ui', 'sans-serif'],
        display: ['Sora', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        // Surfaces and text are driven by CSS variables so the same utility
        // classes render the light paper theme and the dark studio theme.
        // Values live in src/index.css (:root = light, .dark = dark).
        ink: 'rgb(var(--c-ink) / <alpha-value>)',
        rail: 'rgb(var(--c-rail) / <alpha-value>)',
        panel: 'rgb(var(--c-panel) / <alpha-value>)',
        panel2: 'rgb(var(--c-panel2) / <alpha-value>)',
        raise: 'rgb(var(--c-raise) / <alpha-value>)',
        line: 'var(--c-line)',
        lineS: 'var(--c-lineS)',
        tally: {
          DEFAULT: 'rgb(var(--c-tally) / <alpha-value>)',
          dim: 'rgb(var(--c-tally-dim) / <alpha-value>)',
        },
        accent: {
          DEFAULT: 'rgb(var(--c-accent) / <alpha-value>)',
          dim: 'rgb(var(--c-accent-dim) / <alpha-value>)',
        },
        tiktok: '#25F4EE',
        tiktokpink: '#FE2C55',
        twitch: '#9146FF',
        dim: 'rgb(var(--c-dim) / <alpha-value>)',
        faint: 'rgb(var(--c-faint) / <alpha-value>)',
        foreground: 'rgb(var(--c-fg) / <alpha-value>)',
        ok: 'rgb(var(--c-ok) / <alpha-value>)',
        warn: 'rgb(var(--c-warn) / <alpha-value>)',
        danger: 'rgb(var(--c-danger) / <alpha-value>)',
        info: 'rgb(var(--c-info) / <alpha-value>)',
      },
      borderRadius: {
        '4xl': '1.75rem',
      },
      boxShadow: {
        card: '0 1px 2px rgba(0,0,0,0.16), 0 14px 34px -26px rgba(0,0,0,0.6)',
        pop: '0 24px 64px -32px rgba(0,0,0,0.7)',
        glow: '0 4px 16px rgba(255,77,77,0.18)',
        'glow-violet': '0 4px 18px rgba(123,44,191,0.22)',
        'glow-cyan': '0 4px 12px rgba(123,44,191,0.18)',
      },
      keyframes: {
        'fade-up': {
          '0%': { opacity: '0', transform: 'translateY(6px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        'pulse-soft': {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.45' },
        },
        shimmer: {
          '100%': { transform: 'translateX(100%)' },
        },
      },
      animation: {
        'fade-up': 'fade-up 0.28s cubic-bezier(0.22,1,0.36,1) both',
        'pulse-soft': 'pulse-soft 1.8s ease-in-out infinite',
        shimmer: 'shimmer 1.6s infinite',
      },
    },
  },
  plugins: [],
}
