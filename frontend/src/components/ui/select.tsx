import { forwardRef, type SelectHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/** The platform's own select, styled like Input. For long or searchable choices use Combobox. */
export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(({ className, ...props }, ref) => (
  <select ref={ref} className={cn("h-9 w-full rounded-xl border border-border bg-bg-subtle px-3 text-sm text-fg", className)} {...props} />
));
Select.displayName = "Select";
