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
        // Warm editorial surfaces: paper canvas, porcelain panels, soft stone controls.
        ink: '#F2F0EA',
        panel: '#FFFDF9',
        panel2: '#F7F4EE',
        raise: '#EEEAE2',
        line: 'rgba(35,46,49,0.10)',
        lineS: 'rgba(35,46,49,0.18)',
        tally: {
          DEFAULT: '#D9573D',
          dim: '#B94431',
        },
        accent: {
          DEFAULT: '#197C78',
          dim: '#126864',
        },
        tiktok: '#25F4EE',
        tiktokpink: '#FE2C55',
        twitch: '#9146FF',
        dim: '#596367',
        faint: '#858C8E',
        foreground: '#202A2D',
      },
      borderRadius: {
        '4xl': '1.75rem',
      },
      boxShadow: {
        card: '0 1px 2px rgba(31,42,45,0.04), 0 8px 24px -18px rgba(31,42,45,0.18)',
        pop: '0 18px 48px -28px rgba(31,42,45,0.28)',
        glow: '0 4px 12px rgba(217,87,61,0.15)',
        'glow-violet': '0 4px 12px rgba(25,124,120,0.15)',
        'glow-cyan': '0 4px 12px rgba(25,124,120,0.15)',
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
