import { Link } from "react-router-dom";
import { RefreshCw, Settings2, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./ui/button";
import { ERROR_LABEL } from "./Status";
import { cn } from "@/lib/utils";

export function EmptyState({ icon: Icon, title, children, action, className }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center justify-center rounded-2xl border border-dashed border-border-strong px-6 py-14 text-center", className)}>
      <span className="grid size-12 place-items-center rounded-2xl border border-border bg-card text-muted"><Icon className="size-5" /></span>
      <h3 className="mt-4 text-base font-semibold">{title}</h3>
      {children && <div className="mt-1.5 max-w-md text-sm text-muted">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ConnectionError({ kind, message, hint, integrationId, onRetry, retrying, compact }: {
  kind: string | null; message: string; hint?: string; integrationId: number; onRetry?: () => void; retrying?: boolean; compact?: boolean;
}) {
  return (
    <div role="alert" className={cn("rounded-xl border border-err/25 bg-err/[0.06]", compact ? "p-3" : "p-5")}>
      <p className="text-sm font-semibold text-err">{kind ? ERROR_LABEL[kind] ?? "Error" : "Error"}</p>
      <p className="mt-1 break-words text-[13px] text-fg/90">{message}</p>
      {hint && <p className="mt-1.5 text-[13px] text-muted">{hint}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {onRetry && (
          <Button size="sm" onClick={(e) => { e.preventDefault(); e.stopPropagation(); onRetry(); }} disabled={retrying}>
            <RefreshCw className={cn(retrying && "animate-spin")} /> Retry
          </Button>
        )}
        <Button size="sm" variant="ghost" asChild>
          <Link to={`/settings/integrations?edit=${integrationId}`} onClick={(e) => e.stopPropagation()}><Settings2 /> Edit connection</Link>
        </Button>
      </div>
    </div>
  );
}
