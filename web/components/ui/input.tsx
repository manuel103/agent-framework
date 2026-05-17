import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, type = "text", ...props }, ref) => (
  <input
    type={type}
    ref={ref}
    className={cn(
      "flex h-9 w-full rounded-sm border border-fg bg-[rgb(var(--bg))] px-3 text-[12.5px] font-mono text-fg",
      "placeholder:text-fg-faint placeholder:tracking-normal",
      "transition-[border-color] duration-160 ease-out",
      "focus-visible:outline-none focus-visible:border-[rgb(var(--accent))]/70",
      "disabled:cursor-not-allowed disabled:opacity-50",
      className
    )}
    {...props}
  />
));
Input.displayName = "Input";
