"use client";

import { motion } from "framer-motion";
import { StatusBadge } from "./status-badge";
import { formatDuration } from "@/lib/format";
import type { RunStep, StepName } from "@/lib/types";

/**
 * Per-step metadata. Names are short, terminal-style — visible as
 * mnemonic codes in the timeline.
 */
const STEP_META: Record<StepName, { code: string; label: string; blurb: string }> = {
  index: { code: "idx", label: "index", blurb: "walk repo · rank files" },
  debug: { code: "dbg", label: "debug", blurb: "diagnose · evidence" },
  patch: { code: "pat", label: "patch", blurb: "write & apply" },
  validate: { code: "val", label: "validate", blurb: "run test command" },
  audit: { code: "aud", label: "audit", blurb: "security pass" },
  doc: { code: "doc", label: "document", blurb: "draft PR" },
};

export function StepTimeline({ steps }: { steps: RunStep[] }) {
  if (steps.length === 0) {
    return (
      <div className="rounded-sm border border-dashed border-fg-soft bg-surface px-5 py-10 text-center text-[11px] uppercase tracking-[0.18em] text-fg-faint">
        no steps yet
      </div>
    );
  }

  return (
    <ol className="overflow-hidden rounded-sm border border-fg-soft bg-surface font-mono text-[12.5px]">
      {steps.map((step, idx) => {
        const meta = STEP_META[step.step_name];
        const validateOutput =
          step.step_name === "validate" && step.output_json
            ? step.output_json
            : null;
        return (
          <motion.li
            key={step.id}
            initial={{ opacity: 0, y: 2 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{
              delay: idx * 0.04,
              duration: 0.2,
              ease: [0.23, 1, 0.32, 1],
            }}
            className="group/row grid grid-cols-[40px_56px_1fr_auto_auto] items-center gap-4 border-b border-fg-soft px-4 py-3 last:border-b-0 hover:bg-[rgb(var(--surface))]/60"
          >
            {/* Sequence index — like a line number */}
            <span className="text-fg-faint tabular text-[11px]">
              {String(step.sequence).padStart(2, "0")}
            </span>

            {/* Step code + attempt number */}
            <span className="flex items-baseline gap-1">
              <span className="uppercase tracking-[0.12em] text-fg-dim">
                {meta?.code ?? step.step_name}
              </span>
              {step.attempt_number != null && (
                <span className="text-fg-faint text-[10px]">
                  ·{step.attempt_number}
                </span>
              )}
            </span>

            {/* Label + blurb */}
            <div className="min-w-0">
              <span className="text-fg">
                {meta?.label ?? step.step_name}
              </span>
              <span className="ml-2 text-fg-mute">{meta?.blurb}</span>
              {validateOutput && "exit_code" in validateOutput && (
                <span className="ml-3 text-[10.5px] text-fg-faint">
                  exit {String(validateOutput.exit_code)} ·{" "}
                  {String(validateOutput.duration_ms)}ms
                </span>
              )}
              {step.error && (
                <p className="mt-1.5 rounded-sm border border-[rgb(var(--fail))]/30 bg-[rgb(var(--fail))]/5 px-2 py-1 text-[11px] text-[rgb(var(--fail))]/85">
                  {step.error}
                </p>
              )}
            </div>

            {/* Duration column — right-aligned, tabular */}
            <span className="text-fg-faint tabular text-[11px]">
              {step.started_at
                ? formatDuration(step.started_at, step.completed_at)
                : "—"}
            </span>

            <StatusBadge status={step.status} size="sm" />
          </motion.li>
        );
      })}
    </ol>
  );
}
