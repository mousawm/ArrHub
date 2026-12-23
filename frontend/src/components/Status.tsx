import { CheckCircle2, CircleDashed, CircleOff, Loader2, XCircle } from "lucide-react";
import type { StatusSnapshot, StatusState } from "@/lib/types";
import { cn } from "@/lib/utils";

const META: Record<StatusState, { label: string; dot: string; pill: string; Icon: typeof CheckCircle2 }> = {
  online: { label: "Online", dot: "bg-ok", pill: "text-ok border-ok/25 bg-ok/10", Icon: CheckCircle2 },
  error: { label: "Error", dot: "bg-err", pill: "text-err border-err/25 bg-err/10", Icon: XCircle },
  offline: { label: "Offline", dot: "bg-err", pill: "text-err border-err/25 bg-err/10", Icon: CircleOff },
  disabled: { label: "Disabled", dot: "bg-off", pill: "text-faint border-border bg-fg/5", Icon: CircleDashed },
  pending: { label: "Checking", dot: "bg-off animate-pulse", pill: "text-faint border-border bg-fg/5", Icon: Loader2 },
};

export const ERROR_LABEL: Record<string, string> = {
  unreachable: "Unreachable", timeout: "Timed out", tls: "TLS error", auth: "Invalid credentials",
  not_found: "API not found", bad_response: "Unexpected response", config: "Incomplete settings", unknown: "Error",
};

export function warnLevel(s: StatusSnapshot): StatusState | "warning" {
  if (s.state === "online" && (s.latency_ms ?? 0) > 2000) return "warning";
  return s.state;
}

export const needAttention = (n: number) => (n === 1 ? "1 needs attention" : `${n} need attention`);

/** Amber when the app is online but has problems (`warnings`), so green means there's nothing to do. */
export function StatusDot({ state, className, label, warnings = 0 }: { state: StatusState; className?: string; label?: string; warnings?: number }) {
  const m = META[state];
  const warn = state === "online" && warnings > 0;
  return (
    <span className={cn("relative inline-flex size-2 shrink-0", className)} role="img" aria-label={`${label ?? m.label}${warn ? `, ${needAttention(warnings)}` : ""}`}>
      {state === "online" && !warn && <span className="absolute inset-0 rounded-full bg-ok/60 animate-ping [animation-duration:2.5s]" />}
      <span className={cn("relative inline-flex size-2 rounded-full", warn ? "bg-warn" : m.dot)} />
    </span>
  );
}

export function StatusPill({ status, className }: { status: Pick<StatusSnapshot, "state" | "error_kind">; className?: string }) {
  const m = META[status.state];
  const label = (status.state === "error" || status.state === "offline") && status.error_kind ? ERROR_LABEL[status.error_kind] ?? m.label : m.label;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium", m.pill, className)}>
      <m.Icon className={cn("size-3.5", status.state === "pending" && "animate-spin")} aria-hidden />
      {label}
    </span>
  );
}
