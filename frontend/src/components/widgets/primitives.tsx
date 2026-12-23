import { motion } from "motion/react";
import { useState, type ReactNode } from "react";
import { ImageOff } from "lucide-react";
import { cn } from "@/lib/utils";

export function Stat({ label, value, tone, hint, sub }: { label: string; value: ReactNode; tone?: "ok" | "warn" | "err" | "muted"; hint?: string; sub?: string }) {
  return (
    <div className="min-w-0" title={hint}>
      <dt className="truncate text-[11px] font-medium text-faint">{label}</dt>
      <dd className={cn("mt-0.5 truncate text-lg font-semibold tracking-tight tabular",
        tone === "ok" && "text-ok", tone === "warn" && "text-warn", tone === "err" && "text-err", tone === "muted" && "text-muted")}>{value ?? "–"}</dd>
      {sub && <dd className="truncate text-xs text-faint">{sub}</dd>}
    </div>
  );
}

export function StatGrid({ children, cols = 4 }: { children: ReactNode; cols?: 2 | 3 | 4 }) {
  // Own container so columns respond to the space the grid actually has (widgets, tabs, cards alike).
  return (
    <div className="@container">
      <dl className={cn("grid gap-3", cols === 2 && "grid-cols-2", cols === 3 && "grid-cols-2 @xs:grid-cols-3", cols === 4 && "grid-cols-2 @sm:grid-cols-4")}>{children}</dl>
    </div>
  );
}

/** Animated progress / usage bar. `tone` auto-escalates by thresholds when `auto` is set. */
export function Bar({ value, accent, auto, label, className }: { value: number | null | undefined; accent?: string; auto?: boolean; label?: string; className?: string }) {
  const v = Math.max(0, Math.min(100, value ?? 0));
  const color = auto ? (v >= 90 ? "var(--color-err)" : v >= 75 ? "var(--color-warn)" : accent ?? "var(--color-ok)") : accent ?? "var(--fg)";
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-fg/[0.08]", className)} role="progressbar" aria-valuenow={v < 100 ? Math.min(99, Math.round(v)) : 100} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <motion.div className="h-full rounded-full" style={{ background: color }} initial={{ width: 0 }} animate={{ width: `${v}%` }} transition={{ duration: 0.6, ease: "easeOut" }} />
    </div>
  );
}

export function Section({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mt-4">
      <div className="mb-2 flex items-center justify-between"><h4 className="text-[11px] font-medium uppercase tracking-wider text-faint">{title}</h4>{action}</div>
      {children}
    </div>
  );
}

export function Row({ title, subtitle, right, children }: { title: ReactNode; subtitle?: ReactNode; right?: ReactNode; children?: ReactNode }) {
  return (
    <li className="min-w-0 py-1.5">
      <div className="flex items-baseline gap-2">
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{title}</span>
        {right && <span className="shrink-0 text-xs text-muted tabular">{right}</span>}
      </div>
      {subtitle && <p className="truncate text-xs text-faint">{subtitle}</p>}
      {children}
    </li>
  );
}

export function Pill({ children, tone = "muted" }: { children: ReactNode; tone?: "ok" | "warn" | "err" | "muted" | "info" }) {
  const cls = { ok: "text-ok bg-ok/10 border-ok/20", warn: "text-warn bg-warn/10 border-warn/20", err: "text-err bg-err/10 border-err/20", muted: "text-muted bg-fg/5 border-border", info: "text-sky-500 bg-sky-500/10 border-sky-500/20" }[tone];
  return <span className={cn("inline-flex items-center gap-1 rounded-full border px-1.5 py-px text-[11px] font-medium", cls)}>{children}</span>;
}

export function Poster({ src, title, subtitle }: { src: string | null; title: string; subtitle?: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <figure className="w-full min-w-0">
      <div className="aspect-[2/3] overflow-hidden rounded-lg border border-border bg-bg-subtle">
        {src && !failed ? (
          <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover transition-transform duration-300 hover:scale-105" />
        ) : (
          <div className="grid h-full place-items-center text-faint"><ImageOff className="size-4" /></div>
        )}
      </div>
      <figcaption className="mt-1 truncate text-[11px] font-medium" title={title}>{title}</figcaption>
      {subtitle && <p className="truncate text-[10px] text-faint">{subtitle}</p>}
    </figure>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-2 text-[13px] text-faint">{children}</p>;
}
