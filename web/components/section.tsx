import { type ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * A section header in the editorial rhythm: §NN  LABEL  ────────
 *
 * The horizontal rule extending to the right of the label is a signature
 * detail — it makes each section feel like a numbered entry in a printed
 * report.
 */
export function Section({
  index,
  label,
  trailing,
  children,
  className,
}: {
  index: number;
  label: string;
  trailing?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("mt-12 first:mt-0", className)}>
      <div className="mb-5 flex items-center gap-4">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.22em] text-fg-mute">
          <span className="text-accent">§</span>
          {String(index).padStart(2, "0")}
          <span className="mx-2 text-fg-faint">·</span>
          {label}
        </span>
        <span aria-hidden className="h-px flex-1 bg-fg-soft" />
        {trailing && (
          <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-fg-mute">
            {trailing}
          </span>
        )}
      </div>
      {children}
    </section>
  );
}
