import { type ReactNode } from "react";
import { cn } from "@/lib/utils";

export function EmptyState({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-sm border border-dashed border-fg-soft bg-surface px-8 py-16 text-center",
        className
      )}
    >
      <h3 className="text-[13px] font-medium text-fg">{title}</h3>
      {description && (
        <p className="mt-2 max-w-md text-[12px] text-fg-mute">{description}</p>
      )}
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}
