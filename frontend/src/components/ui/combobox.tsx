import * as Popover from "@radix-ui/react-popover";
import { Command } from "cmdk";
import { Check, ChevronsUpDown } from "lucide-react";
import { useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export interface ComboOption { value: string; label: string; hint?: string }

/** Searchable select (Radix Popover + cmdk). Single or multi selection. */
export function Combobox({ options, value, onChange, placeholder = "Select…", multiple, label, invalid, className, footer, emptyText = "No matches" }: {
  options: ComboOption[]; value: string[]; onChange: (v: string[]) => void; placeholder?: string; multiple?: boolean;
  label: string; invalid?: boolean; className?: string; footer?: ReactNode; emptyText?: string;
}) {
  const [open, setOpen] = useState(false);
  const selected = options.filter((o) => value.includes(o.value));
  const text = selected.length === 0 ? placeholder : multiple && selected.length > 1 ? `${selected[0].label} +${selected.length - 1}` : selected[0].label;
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button type="button" aria-label={label} aria-invalid={invalid || undefined}
          className={cn("flex h-8 w-full min-w-0 items-center gap-1 rounded-lg border border-border bg-bg-subtle px-2.5 text-start text-[13px] hover:border-border-strong",
            selected.length === 0 && "text-faint", invalid && "border-err/60", className)}>
          <span className="min-w-0 flex-1 truncate">{text}</span>
          <ChevronsUpDown className="size-3.5 shrink-0 text-faint" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="start" sideOffset={4} className="z-50 w-[var(--radix-popover-trigger-width)] min-w-64 overflow-hidden rounded-xl border border-border-strong bg-elevated shadow-xl">
          <Command label={label}>
            <Command.Input autoFocus placeholder="Search…" className="h-9 w-full border-b border-border bg-transparent px-3 text-sm outline-none placeholder:text-faint" />
            <Command.List className="max-h-64 overflow-y-auto p-1 scrollbar-thin">
              <Command.Empty className="px-3 py-4 text-center text-xs text-faint">{emptyText}</Command.Empty>
              {options.map((o) => {
                const on = value.includes(o.value);
                return (
                  <Command.Item key={o.value} value={`${o.label} ${o.hint ?? ""} ${o.value}`}
                    onSelect={() => {
                      if (multiple) onChange(on ? value.filter((v) => v !== o.value) : [...value, o.value]);
                      else { onChange([o.value]); setOpen(false); }
                    }}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] data-[selected=true]:bg-fg/[0.07]">
                    <Check className={cn("size-3.5 shrink-0", on ? "opacity-100" : "opacity-0")} />
                    <span className="min-w-0 flex-1 truncate">{o.label}</span>
                    {o.hint && <span className="shrink-0 text-[11px] text-faint">{o.hint}</span>}
                  </Command.Item>
                );
              })}
            </Command.List>
            {footer && <div className="border-t border-border p-2">{footer}</div>}
          </Command>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
