/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  safelist: [
    'bg-accent/15', 'text-accent', 'bg-danger/15', 'text-danger',
    'bg-ok/15', 'text-ok', 'bg-warn/15', 'text-warn',
    'bg-muted', 'text-muted-foreground',
    'bg-danger', 'bg-warn', 'bg-ok', 'bg-muted-foreground',
    'border-danger/30', 'border-warn/30', 'border-ok/30',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'monospace'],
      },
      colors: {
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        ring: 'hsl(var(--ring))',
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        muted: { DEFAULT: 'hsl(var(--muted))', foreground: 'hsl(var(--muted-foreground))' },
        card: { DEFAULT: 'hsl(var(--card))', foreground: 'hsl(var(--card-foreground))' },
        accent: { DEFAULT: 'hsl(var(--accent))', foreground: 'hsl(var(--accent-foreground))' },
        danger: 'hsl(var(--danger))',
        warn: 'hsl(var(--warn))',
        ok: 'hsl(var(--ok))',
      },
      borderRadius: { lg: '0.75rem', md: '0.5rem', sm: '0.375rem' },
      boxShadow: {
        glow: '0 0 0 1px hsl(var(--accent) / 0.3), 0 8px 30px -8px hsl(var(--accent) / 0.35)',
        soft: '0 1px 2px hsl(0 0% 0% / 0.06), 0 8px 24px -12px hsl(0 0% 0% / 0.25)',
      },
    },
  },
  plugins: [],
}
