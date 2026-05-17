import { cn } from "@/lib/utils";

/**
 * A 1px line that pulses opacity — reads as "waiting for data" without
 * the heavy shimmer-block feeling. Sized via className.
 */
export function Skeleton({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-sm border border-fg-soft bg-surface",
        "before:block before:h-full before:w-full",
        className
      )}
      style={{ animation: "skeleton-pulse 1.6s ease-in-out infinite" }}
      {...props}
    />
  );
}

// One global keyframe is enough — define it here so the component is
// portable without modifying globals.css further.
if (typeof document !== "undefined") {
  const id = "skeleton-pulse-keyframes";
  if (!document.getElementById(id)) {
    const style = document.createElement("style");
    style.id = id;
    style.textContent = `@keyframes skeleton-pulse { 0%, 100% { opacity: 1 } 50% { opacity: 0.55 } }`;
    document.head.appendChild(style);
  }
}
