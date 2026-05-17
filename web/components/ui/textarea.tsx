import * as React from "react";
import { cn } from "@/lib/utils";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    ref={ref}
    className={cn(
      "flex min-h-24 w-full rounded-sm border border-fg bg-[rgb(var(--bg))] px-3 py-2.5 text-[12.5px] font-mono text-fg",
      "placeholder:text-fg-faint placeholder:tracking-normal",
      "transition-[border-color] duration-160 ease-out",
      "focus-visible:outline-none focus-visible:border-[rgb(var(--accent))]/70",
      "disabled:cursor-not-allowed disabled:opacity-50",
      "resize-y",
      className
    )}
    {...props}
  />
));
Textarea.displayName = "Textarea";
