import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { useRef, type ComponentProps, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

export function DialogContent({
  className, children, side = "center", title, description, hideClose, onOpenAutoFocus, onCloseAutoFocus, ...props
}: Omit<ComponentProps<typeof DialogPrimitive.Content>, "title"> & { side?: "center" | "end" | "start"; title: ReactNode; description?: ReactNode; hideClose?: boolean }) {
  const opener = useRef<Element | null>(null); // most dialogs open without a DialogTrigger, and then nothing gives the focus back
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px] data-[state=open]:animate-[fadeIn_150ms_ease-out]" />
      <DialogPrimitive.Content
        className={cn(
          "fixed z-50 flex flex-col border border-border-strong bg-elevated text-fg shadow-2xl outline-none",
          side === "center" && "start-1/2 top-1/2 w-[calc(100%-2rem)] max-w-lg -translate-y-1/2 ltr:-translate-x-1/2 rtl:translate-x-1/2 rounded-2xl max-h-[90vh]",
          side === "end" && "inset-y-0 end-0 w-full max-w-xl rounded-s-2xl",
          side === "start" && "inset-y-0 start-0 w-72 max-w-[85vw] rounded-e-2xl",
          className,
        )}
        onOpenAutoFocus={(e) => { opener.current = document.activeElement; onOpenAutoFocus?.(e); }}
        onCloseAutoFocus={(e) => {
          onCloseAutoFocus?.(e);
          const back = opener.current;
          if (e.defaultPrevented || !(back instanceof HTMLElement) || back === document.body || !back.isConnected) return;
          e.preventDefault();
          back.focus({ preventScroll: true });
        }}
        {...props}
      >
        <div className={cn("flex items-start justify-between gap-4 px-6 pt-5", side === "start" && "sr-only")}>
          <div className="min-w-0">
            <DialogPrimitive.Title className="text-base font-semibold tracking-tight">{title}</DialogPrimitive.Title>
            {description ? (
              <DialogPrimitive.Description className="mt-1 text-sm text-muted">{description}</DialogPrimitive.Description>
            ) : (
              <DialogPrimitive.Description className="sr-only">{typeof title === "string" ? title : "Dialog"}</DialogPrimitive.Description>
            )}
          </div>
          {!hideClose && (
            <DialogPrimitive.Close className="-me-2 rounded-lg p-1.5 text-muted hover:bg-fg/5 hover:text-fg" aria-label="Close">
              <X className="size-4" />
            </DialogPrimitive.Close>
          )}
        </div>
        {children}
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
