"use client";

import { motion } from "framer-motion";
import type { ReactNode } from "react";

/**
 * Page enter: opacity-only, 150ms, strong ease-out. No transform.
 *
 * Per emil-design-eng's frequency framework: in-app navigation happens
 * many times per session, so an enter animation must be near-invisible.
 * We keep a soft fade just to mask the React mount flash; the curve and
 * duration are the same Emil recommends for buttons.
 */
export function MotionPage({ children }: { children: ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.15, ease: [0.23, 1, 0.32, 1] }}
    >
      {children}
    </motion.div>
  );
}
