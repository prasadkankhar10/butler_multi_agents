/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        dark: {
          900: '#070709',
          800: '#0f0f13',
          700: '#1a1a24',
          600: '#2b2b3b'
        },
        cyan: {
          accent: '#00f0ff'
        }
      },
      fontFamily: {
        orbit: ['Outfit', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace']
      }
    },
  },
  plugins: [],
}
