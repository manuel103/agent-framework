import { compactNumber } from "@/lib/format";
import type { TokenUsage } from "@/lib/types";

/**
 * Token telemetry rendered as an inline data row — column dividers, mono
 * numbers, no card framing. Reads like a status line in a build log.
 */
export function TokenUsageRow({ tokens }: { tokens: TokenUsage | null }) {
  if (!tokens) return null;
  const items = [
    { label: "in", value: tokens.input, tone: "text-fg" },
    { label: "out", value: tokens.output, tone: "text-fg" },
    { label: "cache·r", value: tokens.cache_read, tone: "text-[rgb(var(--ok))]" },
    { label: "cache·w", value: tokens.cache_write, tone: "text-[rgb(var(--warn))]" },
  ];
  return (
    <dl className="flex items-stretch rounded-sm border border-fg-soft bg-surface font-mono text-[11px]">
      {items.map((item, idx) => (
        <div
          key={item.label}
          className="flex flex-1 items-baseline gap-2 px-4 py-2.5"
          style={
            idx < items.length - 1
              ? { borderRight: "1px solid rgb(var(--border-soft))" }
              : undefined
          }
        >
          <dt className="text-fg-mute uppercase tracking-[0.18em] text-[9.5px]">
            {item.label}
          </dt>
          <dd className={`tabular ${item.tone}`}>{compactNumber(item.value)}</dd>
        </div>
      ))}
    </dl>
  );
}
