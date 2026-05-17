"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Square, terminal-style toggle. Two boxes side-by-side, current state
 * highlighted in amber. Keyboard-accessible via the underlying <button>.
 */
export function Toggle({
  checked,
  onCheckedChange,
  id,
  label,
}: {
  checked: boolean;
  onCheckedChange: (next: boolean) => void;
  id?: string;
  label?: string;
}) {
  return (
    <button
      type="button"
      id={id}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        "inline-flex items-center rounded-sm border border-fg p-0.5 font-mono text-[10px] uppercase tracking-[0.18em]",
        "transition-[border-color] duration-160 ease-out",
        "focus-visible:outline-none focus-visible:border-[rgb(var(--accent))]"
      )}
    >
      <span
        className={cn(
          "px-2 py-0.5 transition-colors duration-160 ease-out",
          !checked
            ? "bg-[rgb(var(--surface))] text-fg"
            : "text-fg-faint"
        )}
      >
        off
      </span>
      <span
        className={cn(
          "px-2 py-0.5 transition-colors duration-160 ease-out",
          checked
            ? "bg-[rgb(var(--accent))]/15 text-[rgb(var(--accent))]"
            : "text-fg-faint"
        )}
      >
        on
      </span>
    </button>
  );
}
