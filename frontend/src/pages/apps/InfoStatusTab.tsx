import { AlertTriangle, ArrowUpCircle, Info } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import type { InfoStatus } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

/** Past moments (when an app started) come as ISO dates. */
const DATE = /^\d{4}-\d\d-\d\dT\d\d:/;

/** Generic server status: the connector returns titled sections of label/value rows plus notices. */
export function InfoStatusTab({ app }: { app: Integration }) {
  const q = useApp<InfoStatus>(app.id, "status", { refetchMs: 60_000 });
  if (q.isLoading) return <div className="grid gap-4 lg:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-48 rounded-2xl" />)}</div>;
  if (q.isError || !q.data) return <EmptyState icon={AlertTriangle} title="Couldn't load status" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const { sections, notices } = q.data;
  return (
    <div className="space-y-4">
      {notices.map((n, i) => (
        <p key={i} role="status" className={cn("flex items-center gap-2 rounded-xl border px-3 py-2 text-sm",
          n.tone === "warn" ? "border-warn/30 bg-warn/[0.06]" : n.tone === "err" ? "border-err/30 bg-err/[0.06]" : "border-sky-500/25 bg-sky-500/10")}>
          {n.tone === "info" ? <ArrowUpCircle className="size-4 text-sky-500" /> : n.tone === "warn" ? <AlertTriangle className="size-4 text-warn" /> : <Info className="size-4 text-err" />}{n.text}
        </p>
      ))}
      <div className="grid gap-4 lg:grid-cols-3">
        {sections.filter((s) => s.rows.length).map((s) => (
          <Card key={s.title} className="p-5">
            <h2 className="text-sm font-semibold">{s.title}</h2>
            <dl className="mt-3 space-y-2 text-sm">
              {s.rows.map((r) => (
                <div key={r.label} className="flex justify-between gap-3">
                  <dt className="shrink-0 text-faint">{r.label}</dt>
                  <dd className={cn("truncate text-end font-medium", r.tone === "warn" && "text-warn", r.tone === "ok" && "text-ok", r.tone === "err" && "text-err",
                    r.value.startsWith("/") && "font-mono text-xs")} title={DATE.test(r.value) ? new Date(r.value).toLocaleString() : r.value}>{DATE.test(r.value) ? timeAgo(r.value) : r.value}</dd>
                </div>
              ))}
            </dl>
          </Card>
        ))}
      </div>
    </div>
  );
}
