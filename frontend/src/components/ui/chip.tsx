import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A small on/off choice in a row of filters. */
export function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={cn("rounded-full border px-2.5 py-0.5 text-xs transition-colors", on ? "border-fg/30 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
      {children}
    </button>
  );
}
