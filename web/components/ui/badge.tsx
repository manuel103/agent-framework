import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-[0.18em] tabular",
  {
    variants: {
      variant: {
        default: "border-fg bg-surface-solid text-fg-dim",
        outline: "border-fg-soft text-fg-mute",
        accent:
          "border-[rgb(var(--accent))]/40 bg-[rgb(var(--accent))]/10 text-[rgb(var(--accent))]",
        ok: "border-[rgb(var(--ok))]/40 bg-[rgb(var(--ok))]/10 text-[rgb(var(--ok))]",
        warn: "border-[rgb(var(--warn))]/40 bg-[rgb(var(--warn))]/10 text-[rgb(var(--warn))]",
        fail: "border-[rgb(var(--fail))]/40 bg-[rgb(var(--fail))]/10 text-[rgb(var(--fail))]",
        muted: "border-fg-soft text-fg-mute",
      },
    },
    defaultVariants: { variant: "default" },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
