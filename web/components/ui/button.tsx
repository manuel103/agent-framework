import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  // Base: instrument aesthetic — square corners, mono caps, no shadow.
  // Press feedback uses transform:scale(0.97) per emil-design-eng.
  [
    "group/btn inline-flex items-center justify-center gap-2 select-none whitespace-nowrap",
    "rounded-sm border text-[11px] font-medium uppercase tracking-[0.16em]",
    "transition-[transform,color,background-color,border-color] duration-160 ease-out",
    "active:scale-[0.97]",
    "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[rgb(var(--accent))] focus-visible:ring-offset-0",
    "disabled:pointer-events-none disabled:opacity-40",
  ].join(" "),
  {
    variants: {
      variant: {
        default: [
          "border-[rgb(var(--accent))] bg-[rgb(var(--accent))] text-[rgb(var(--bg))]",
          "hover:bg-transparent hover:text-[rgb(var(--accent))]",
        ].join(" "),
        secondary: [
          "border-fg bg-surface-solid text-fg-dim",
          "hover:border-fg-soft hover:text-fg",
        ].join(" "),
        outline: [
          "border-fg-soft bg-transparent text-fg-dim",
          "hover:border-fg hover:text-fg",
        ].join(" "),
        ghost: [
          "border-transparent bg-transparent text-fg-mute",
          "hover:text-fg",
        ].join(" "),
        destructive: [
          "border-[rgb(var(--fail))]/40 bg-transparent text-[rgb(var(--fail))]",
          "hover:bg-[rgb(var(--fail))]/10",
        ].join(" "),
        link: "border-transparent bg-transparent text-accent underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4",
        sm: "h-7 px-3 text-[10px]",
        lg: "h-10 px-5 text-xs",
        icon: "h-9 w-9 px-0",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  )
);
Button.displayName = "Button";
