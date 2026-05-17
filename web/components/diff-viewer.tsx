"use client";

import { cn } from "@/lib/utils";

type Line = {
  kind: "add" | "del" | "hunk" | "meta" | "context";
  text: string;
};

function parseUnifiedDiff(diff: string): Line[] {
  return diff.split("\n").map((raw): Line => {
    if (
      raw.startsWith("+++") ||
      raw.startsWith("---") ||
      raw.startsWith("diff ") ||
      raw.startsWith("index ")
    )
      return { kind: "meta", text: raw };
    if (raw.startsWith("@@")) return { kind: "hunk", text: raw };
    if (raw.startsWith("+")) return { kind: "add", text: raw };
    if (raw.startsWith("-")) return { kind: "del", text: raw };
    return { kind: "context", text: raw };
  });
}

export function DiffViewer({ diff }: { diff: string }) {
  if (!diff.trim()) {
    return (
      <div className="rounded-sm border border-dashed border-fg-soft bg-surface px-5 py-10 text-center text-[11px] uppercase tracking-[0.18em] text-fg-faint">
        no diff
      </div>
    );
  }
  const lines = parseUnifiedDiff(diff);

  return (
    <div className="overflow-hidden rounded-sm border border-fg-soft bg-[rgb(var(--bg))]">
      <div className="overflow-x-auto">
        <pre className="m-0 py-2 text-[12px] leading-[1.55]">
          <code className="block font-mono">
            {lines.map((line, i) => (
              <span
                key={i}
                className={cn(
                  "grid grid-cols-[44px_18px_1fr]",
                  line.kind === "add" && "bg-[rgb(var(--ok))]/8",
                  line.kind === "del" && "bg-[rgb(var(--fail))]/8",
                  line.kind === "hunk" &&
                    "bg-[rgb(var(--accent))]/8 text-[rgb(var(--accent))]"
                )}
              >
                {/* Line number column */}
                <span className="select-none border-r border-fg-soft pr-2 text-right text-fg-faint">
                  {i + 1}
                </span>
                {/* Sigil column: +, -, or space */}
                <span
                  className={cn(
                    "select-none px-1",
                    line.kind === "add" && "text-[rgb(var(--ok))]",
                    line.kind === "del" && "text-[rgb(var(--fail))]",
                    line.kind === "meta" && "text-fg-faint",
                    line.kind === "context" && "text-fg-faint",
                    line.kind === "hunk" && "text-[rgb(var(--accent))]"
                  )}
                >
                  {line.kind === "add"
                    ? "+"
                    : line.kind === "del"
                      ? "-"
                      : line.kind === "hunk"
                        ? "@"
                        : " "}
                </span>
                <span
                  className={cn(
                    "pr-4",
                    line.kind === "add" && "text-[rgb(var(--ok))]",
                    line.kind === "del" && "text-[rgb(var(--fail))]",
                    line.kind === "meta" && "text-fg-faint",
                    line.kind === "context" && "text-fg-dim",
                    line.kind === "hunk" && "text-[rgb(var(--accent))]"
                  )}
                >
                  {/* Strip the leading +/- since we render it in the sigil column */}
                  {line.kind === "add" || line.kind === "del"
                    ? line.text.slice(1)
                    : line.text || " "}
                </span>
              </span>
            ))}
          </code>
        </pre>
      </div>
    </div>
  );
}
