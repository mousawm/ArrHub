import { useMemo, useState } from "react";
import { AlertOctagon, CheckCircle2, ListChecks, Loader2, TriangleAlert, XCircle } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import type { PveTask } from "@/lib/proxmox";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Reasons } from "@/components/Reasons";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

const STATE = {
  running: <Pill tone="info"><Loader2 className="size-3 animate-spin" />Running</Pill>,
  ok: <Pill tone="ok"><CheckCircle2 className="size-3" />OK</Pill>,
  warning: <Pill tone="warn"><TriangleAlert className="size-3" />Warnings</Pill>,
  error: <Pill tone="err"><XCircle className="size-3" />Failed</Pill>,
};
const FILTERS = [{ id: "all", label: "All" }, { id: "power", label: "Power" }, { id: "backup", label: "Backups" }, { id: "problems", label: "Problems" }] as const;
const POWER = new Set(["Start", "Shutdown", "Stop", "Reboot", "Start all", "Stop all"]);

function duration(a: string | null, b: string | null) {
  if (!a || !b) return null;
  const s = Math.max(0, Math.round((Date.parse(b) - Date.parse(a)) / 1000));
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

export function PveTasksTab({ app }: { app: Integration }) {
  const q = useApp<PveTask[]>(app.id, "tasks", { refetchMs: 10_000 });
  const [f, setF] = useState<(typeof FILTERS)[number]["id"]>("all");
  const rows = useMemo(() => (q.data ?? []).filter((t) => f === "all" || (f === "power" ? POWER.has(t.label) : f === "backup" ? t.type === "vzdump" : t.state === "error" || t.state === "warning")), [q.data, f]);
  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load tasks" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const count = (id: string) => (q.data ?? []).filter((t) => id === "all" || (id === "power" ? POWER.has(t.label) : id === "backup" ? t.type === "vzdump" : t.state === "error" || t.state === "warning")).length;
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Task filter" className="flex flex-wrap gap-1.5">
        {FILTERS.map((x) => (
          <button key={x.id} role="tab" aria-selected={f === x.id} onClick={() => setF(x.id)}
            className={cn("rounded-full border px-3 py-1 text-sm", f === x.id ? "border-fg/30 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
            {x.label} <span className="tabular text-faint">{count(x.id)}</span>
          </button>
        ))}
      </div>
      {rows.length === 0 ? <EmptyState icon={ListChecks} title="No tasks here">Proxmox keeps recent cluster tasks; older ones are in its Task History.</EmptyState> : (
        <Card className="overflow-hidden">
          <ul aria-label="Proxmox tasks" className="divide-y divide-border">
            {rows.map((t) => (
              <li key={t.upid} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{t.label}{t.id ? <span className="font-normal text-muted"> · {t.guest ? `${t.guest} (${t.id})` : t.id}</span> : null}</p>
                  <p className="truncate text-xs text-faint">{t.node} · {t.user}</p>
                </div>
                <span className="w-20 text-end text-xs tabular text-faint">{duration(t.start, t.end) ?? ""}</span>
                <time dateTime={t.start ?? undefined} title={t.start ? new Date(t.start).toLocaleString() : undefined} className="w-20 text-end text-xs text-muted">{timeAgo(t.start)}</time>
                <span className="w-24 text-end">{STATE[t.state]}</span>
                <Reasons reasons={t.reasons} app={app.name} tone={t.state === "error" ? "err" : "warn"} className="basis-full" />
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
