"use client";

import { useEffect, useState } from "react";
import { formatTimestamp, relativeTime } from "@/lib/format";

/**
 * Client-only relative timestamp ("3m ago"). Renders an em-dash on SSR
 * and the live value after hydration — avoids `Date.now()` drift between
 * server-render and client-hydrate, which produces a fatal hydration
 * mismatch in React 19.
 *
 * Refreshes every 30s so timestamps stay current without a manual reload.
 */
export function RelativeTime({
  iso,
  className,
}: {
  iso: string | null | undefined;
  className?: string;
}) {
  const [text, setText] = useState<string>("—");

  useEffect(() => {
    setText(relativeTime(iso));
    const id = setInterval(() => setText(relativeTime(iso)), 30_000);
    return () => clearInterval(id);
  }, [iso]);

  return (
    <span
      className={className}
      title={iso ? formatTimestamp(iso) : undefined}
      suppressHydrationWarning
    >
      {text}
    </span>
  );
}
