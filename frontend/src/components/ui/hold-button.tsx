import { useCallback, useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import { Button, type ButtonProps } from "./button";
import { cn } from "@/lib/utils";

/** How long the button has to stay pressed. Long enough that a slip or a double click never gets there. */
export const HOLD_MS = 1000;

/**
 * A button for things that can't be undone: it acts once it has been held down, by mouse, touch, Space or Enter.
 * A screen reader can only click, so there a first click asks for a second one instead.
 * `done` is what it says, in green, once the work it started has really finished.
 */
export function HoldButton({ label, onConfirm, disabled: off, done, className, ...props }: { label: string; onConfirm: () => void; done?: string } & Omit<ButtonProps, "onClick" | "children" | "asChild">) {
  const disabled = off || !!done;
  const [progress, setProgress] = useState(0);
  const [hint, setHint] = useState("");
  const armed = useRef(false);
  const frame = useRef(0);
  const started = useRef<number | null>(null);
  const confirm = useRef(onConfirm);
  confirm.current = onConfirm;

  const stop = useCallback(() => {
    cancelAnimationFrame(frame.current);
    started.current = null;
    setProgress(0);
  }, []);
  useEffect(() => stop, [stop]);
  useEffect(() => { if (disabled) stop(); }, [disabled, stop]);

  const start = (byKey: boolean) => {
    if (disabled || started.current != null) return;
    const from = performance.now();
    started.current = from;
    setHint("");
    // drawn by hand, not with a CSS transition: "reduce motion" switches those off, and this shows how long is left
    const tick = () => {
      const p = Math.min(1, (performance.now() - from) / HOLD_MS);
      setProgress(p);
      if (p < 1) { frame.current = requestAnimationFrame(tick); return; }
      stop();
      if (byKey) ignoreHeldKey();
      confirm.current();
    };
    frame.current = requestAnimationFrame(tick);
  };
  const release = () => {
    if (started.current == null) return;
    stop();
    setHint("Keep it pressed until it fills up.");
  };
  const isKey = (e: React.KeyboardEvent) => e.key === " " || e.key === "Enter";

  return (
    <span className="relative inline-flex">
      <Button variant="danger" {...props} disabled={disabled} className={cn("relative touch-none select-none overflow-hidden [-webkit-touch-callout:none]", done && "bg-ok text-black transition-none disabled:opacity-100", className)}
        onPointerDown={(e) => { if (e.button === 0) start(false); }} onPointerUp={release} onPointerLeave={release} onPointerCancel={release}
        onContextMenu={(e) => e.preventDefault()} onBlur={release}
        onKeyDown={(e) => { if (isKey(e)) { e.preventDefault(); if (!e.repeat) start(true); } }}
        onKeyUp={(e) => { if (isKey(e)) { e.preventDefault(); release(); } }}
        onClick={(e) => {
          if (e.detail !== 0) return; // the end of a press, which was handled above
          if (armed.current) { armed.current = false; confirm.current(); } else { armed.current = true; setHint("Press again to confirm."); }
        }}>
        <span aria-hidden className="absolute inset-y-0 start-0 bg-black/30" style={{ width: `${progress * 100}%` }} />
        {done ? <><Check /> {done}</> : <span className="relative">Hold to {label.charAt(0).toLowerCase() + label.slice(1)}</span>}
      </Button>
      <span role="status" className={done ? "sr-only" : "absolute end-0 top-full mt-1 whitespace-nowrap text-xs text-muted"}>{done ?? hint}</span>
    </span>
  );
}

/** The dialog closes while the key is still down, and its repeats would press whatever gets the focus next. */
function ignoreHeldKey() {
  const eat = (e: KeyboardEvent) => { if (e.repeat) { e.preventDefault(); e.stopPropagation(); } else done(); };
  const done = () => { window.removeEventListener("keydown", eat, true); window.removeEventListener("keyup", done, true); };
  window.addEventListener("keydown", eat, true);
  window.addEventListener("keyup", done, true);
}
