import * as AD from "@radix-ui/react-alert-dialog";
import { useEffect, useRef, type ReactNode } from "react";
import { Button } from "./button";
import { HoldButton } from "./hold-button";

export interface DiffRow { field: string; from: ReactNode; to: ReactNode }

/** How long a dialog keeps showing that it's done before it closes. */
export const DONE_MS = 1200;

/**
 * Confirmation for write actions. Shows an optional before/after diff. Destructive actions
 * have to be held down to confirm; `hold={false}` is for the ones that don't delete anything.
 * With `done` ("Deleted") the hold button turns green and says so, and the dialog closes by itself a moment later.
 */
export function ConfirmDialog({
  open, onOpenChange, title, description, diff, confirmLabel = "Confirm", cancelLabel = "Cancel", destructive, hold = destructive, onConfirm, busy, done, children, wide,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: ReactNode;
  diff?: DiffRow[];
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
  hold?: boolean;
  onConfirm: () => void;
  busy?: boolean;
  done?: string;
  children?: ReactNode;
  wide?: boolean;
}) {
  const close = useRef(onOpenChange);
  close.current = onOpenChange;
  useEffect(() => {
    if (!open || !done) return;
    const t = setTimeout(() => close.current(false), DONE_MS);
    return () => clearTimeout(t);
  }, [open, done]);
  return (
    <AD.Root open={open} onOpenChange={onOpenChange}>
      <AD.Portal>
        <AD.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]" />
        <AD.Content className={`fixed start-1/2 top-1/2 z-50 w-[calc(100%-2rem)] ${wide ? "max-w-2xl" : "max-w-md"} -translate-y-1/2 ltr:-translate-x-1/2 rtl:translate-x-1/2 rounded-2xl border border-border-strong bg-elevated p-6 shadow-2xl`}>
          <AD.Title className="text-base font-semibold">{title}</AD.Title>
          <AD.Description asChild>
            <div className="mt-1.5 text-sm text-muted">{description}</div>
          </AD.Description>
          {diff && diff.length > 0 && (
            <div className="mt-4 max-h-[50vh] overflow-y-auto rounded-xl border border-border scrollbar-thin">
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
          <div className="mt-6 flex justify-end gap-2">
            {!done && <AD.Cancel asChild><Button variant="ghost">{cancelLabel}</Button></AD.Cancel>}
            {hold ? <HoldButton label={confirmLabel} disabled={busy} done={done} onConfirm={onConfirm} /> : (
              <Button variant={destructive ? "danger" : "primary"} disabled={busy} onClick={onConfirm}>{confirmLabel}</Button>
            )}
          </div>
        </AD.Content>
      </AD.Portal>
    </AD.Root>
  );
}
