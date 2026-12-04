import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Single-choice segmented control (radiogroup). */
export function Segmented<T extends string | number>({ value, onChange, options, label, className }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode }[]; label: string; className?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className={cn("flex rounded-xl border border-border bg-card p-0.5", className)}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", value === o.value ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
