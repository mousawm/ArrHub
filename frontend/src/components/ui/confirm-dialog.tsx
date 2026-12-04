import * as AD from "@radix-ui/react-alert-dialog";
import { useState, type ReactNode } from "react";
import { Button } from "./button";
import { Input } from "./input";

export interface DiffRow { field: string; from: ReactNode; to: ReactNode }

/**
 * Confirmation for write actions. Shows an optional before/after diff; destructive actions
 * require typing `confirmText` exactly.
 */
export function ConfirmDialog({
  open, onOpenChange, title, description, diff, confirmLabel = "Confirm", destructive, confirmText, onConfirm, busy, children, wide,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: ReactNode;
  diff?: DiffRow[];
  confirmLabel?: string;
  destructive?: boolean;
  confirmText?: string;
  onConfirm: () => void;
  busy?: boolean;
  children?: ReactNode;
  wide?: boolean;
}) {
  const [typed, setTyped] = useState("");
  const ok = !confirmText || typed === confirmText;
  return (
    <AD.Root open={open} onOpenChange={(o) => { if (!o) setTyped(""); onOpenChange(o); }}>
      <AD.Portal>
        <AD.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]" />
        <AD.Content className={`fixed start-1/2 top-1/2 z-50 w-[calc(100%-2rem)] ${wide ? "max-w-2xl" : "max-w-md"} -translate-y-1/2 ltr:-translate-x-1/2 rtl:translate-x-1/2 rounded-2xl border border-border-strong bg-elevated p-6 shadow-2xl`}>
          <AD.Title className="text-base font-semibold">{title}</AD.Title>
          <AD.Description asChild>
            <div className="mt-1.5 text-sm text-muted">{description}</div>
          </AD.Description>
          {diff && diff.length > 0 && (
            <div className="mt-4 overflow-hidden rounded-xl border border-border">
              <table className="w-full text-[13px]">
                <thead className="bg-bg-subtle text-faint">
                  <tr><th className="px-3 py-2 text-start font-medium">Field</th><th className="px-3 py-2 text-start font-medium">Before</th><th className="px-3 py-2 text-start font-medium">After</th></tr>
                </thead>
                <tbody>
                  {diff.map((d) => (
                    <tr key={d.field} className="border-t border-border align-top">
                      <td className="px-3 py-2 font-medium">{d.field}</td>
                      <td className="px-3 py-2 text-err/90 line-through decoration-err/40 break-all">{d.from}</td>
                      <td className="px-3 py-2 text-ok break-all">{d.to}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {children && <div className="mt-4">{children}</div>}
          {confirmText && (
            <div className="mt-4 space-y-2">
              <p className="text-sm">Type <span className="rounded-md bg-fg/10 px-1.5 py-0.5 font-mono text-[13px]">{confirmText}</span> to confirm.</p>
              <Input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label={`Type ${confirmText} to confirm`} autoFocus />
            </div>
          )}
          <div className="mt-6 flex justify-end gap-2">
            <AD.Cancel asChild><Button variant="ghost">Cancel</Button></AD.Cancel>
            <Button variant={destructive ? "danger" : "primary"} disabled={!ok || busy} onClick={onConfirm}>
              {confirmLabel}
            </Button>
          </div>
        </AD.Content>
      </AD.Portal>
    </AD.Root>
  );
}
