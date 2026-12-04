import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export function Badge({ className, ...props }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cn("inline-flex items-center gap-1 rounded-full border border-border bg-fg/[0.04] px-2 py-0.5 text-xs font-medium text-muted", className)}
      {...props}
    />
  );
}
