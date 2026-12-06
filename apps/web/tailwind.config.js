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
        // Surfaces — a warm graphite stack, layered from page to raised.
        ink: '#0A0A0B',
        panel: '#121214',
        panel2: '#17171A',
        raise: '#1F1F24',
        // Hairlines
        line: 'rgba(255,255,255,0.07)',
        lineS: 'rgba(255,255,255,0.13)',
        // Signature broadcast "tally" red
        tally: {
          DEFAULT: '#FF4A2D',
          dim: '#E23A1E',
        },
        // Text ramp
        dim: '#9A9AA3',
        faint: '#66666E',
      },
      borderRadius: {
        '4xl': '1.75rem',
      },
      boxShadow: {
        card: '0 1px 0 0 rgba(255,255,255,0.03) inset, 0 18px 40px -24px rgba(0,0,0,0.9)',
        pop: '0 24px 60px -24px rgba(0,0,0,0.9)',
        glow: '0 10px 34px -14px rgba(255,74,45,0.55)',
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
