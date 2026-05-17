"use client";

import { motion, AnimatePresence } from "framer-motion";
import { cn } from "@/lib/utils";
import type { RunStatus, StepStatus } from "@/lib/types";

type AllStatus = RunStatus | StepStatus;

const STATUS: Record<
  AllStatus,
  { label: string; tone: string; running?: boolean }
> = {
  queued: {
    label: "queued",
    tone: "text-fg-mute border-fg-soft bg-transparent",
  },
  pending: {
    label: "pending",
    tone: "text-fg-mute border-fg-soft bg-transparent",
  },
  running: {
    label: "running",
    tone: "text-[rgb(var(--accent))] border-[rgb(var(--accent))]/40 bg-[rgb(var(--accent))]/10",
    running: true,
  },
  success: {
    label: "ok",
    tone: "text-[rgb(var(--ok))] border-[rgb(var(--ok))]/40 bg-[rgb(var(--ok))]/8",
  },
  failed: {
    label: "fail",
    tone: "text-[rgb(var(--fail))] border-[rgb(var(--fail))]/40 bg-[rgb(var(--fail))]/8",
  },
  error: {
    label: "error",
    tone: "text-[rgb(var(--fail))] border-[rgb(var(--fail))]/40 bg-[rgb(var(--fail))]/8",
  },
  skipped: {
    label: "skipped",
    tone: "text-fg-faint border-fg-soft bg-transparent",
  },
  max_iterations_reached: {
    label: "max iters",
    tone: "text-[rgb(var(--warn))] border-[rgb(var(--warn))]/40 bg-[rgb(var(--warn))]/8",
  },
};

/**
 * Terminal-style status marker: [LABEL_]
 *
 * The blinking caret only appears for the "running" state — Emil's rule:
 * an animation must have a clear purpose. Here the blink communicates
 * "still working".
 *
 * The whole pill crossfades when the status changes, using a 200ms
 * opacity+blur transition that bridges the visual gap between two states.
 */
export function StatusBadge({
  status,
  size = "default",
  className,
}: {
  status: AllStatus;
  size?: "sm" | "default";
  className?: string;
}) {
  const cfg = STATUS[status];
  const sizeClass =
    size === "sm" ? "text-[9.5px] px-1.5 h-5" : "text-[10.5px] px-2 h-6";

  return (
    <span
      className={cn(
        "inline-flex items-center gap-px overflow-hidden rounded-sm border font-mono uppercase tracking-[0.16em] tabular",
        sizeClass,
        cfg.tone,
        className
      )}
    >
      <span className="opacity-60">[</span>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={status}
          initial={{ opacity: 0, filter: "blur(2px)" }}
          animate={{ opacity: 1, filter: "blur(0px)" }}
          exit={{ opacity: 0, filter: "blur(2px)" }}
          transition={{
            duration: 0.2,
            ease: [0.23, 1, 0.32, 1],
          }}
          className="inline-flex items-center gap-0.5"
        >
          {cfg.label}
          {cfg.running && (
            <span aria-hidden className="caret-blink ml-0.5">
              _
            </span>
          )}
        </motion.span>
      </AnimatePresence>
      <span className="opacity-60">]</span>
    </span>
  );
}
