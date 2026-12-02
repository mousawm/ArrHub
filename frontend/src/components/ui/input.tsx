import { forwardRef, type InputHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(
  ({ className, invalid, ...props }, ref) => (
    <input
      ref={ref}
      aria-invalid={invalid || undefined}
      className={cn(
        "h-9 w-full rounded-xl border border-border bg-bg-subtle px-3 text-sm text-fg placeholder:text-faint/80 transition-colors",
        "hover:border-border-strong focus-visible:border-ring focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
        "disabled:opacity-50",
        invalid && "border-err/60 focus-visible:border-err focus-visible:ring-err/25",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";
