import type { Config } from "tailwindcss";

export default {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        // Loaded by next/font/google in app/layout.tsx as CSS variables.
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui"],
      },
      transitionTimingFunction: {
        // Emil's recommended curves (built-in CSS easings lack punch)
        out: "cubic-bezier(0.23, 1, 0.32, 1)",
        "in-out": "cubic-bezier(0.77, 0, 0.175, 1)",
        drawer: "cubic-bezier(0.32, 0.72, 0, 1)",
      },
      transitionDuration: {
        // Standardized values mapped to emil's frequency-based rules
        100: "100ms",
        125: "125ms",
        160: "160ms",
        200: "200ms",
      },
      letterSpacing: {
        // Caps tracking for the section-mark / tag system
        widest2: "0.2em",
      },
    },
  },
} satisfies Config;
