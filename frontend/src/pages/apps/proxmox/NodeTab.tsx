import { useState } from "react";
import { AlertOctagon, Database, Share2 } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import { formatUptime, type NodeStatus, type RrdPoint, type Timeframe } from "@/lib/proxmox";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill, Stat, StatGrid } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { formatBytes } from "@/lib/utils";
import { TimeframePicker, UsageCharts } from "./UsageCharts";

const usage = (u: { used: number | null; total: number | null }) => u.total ? `${formatBytes(u.used, 1)} / ${formatBytes(u.total, 1)}` : "–";
const tone = (p: number | null | undefined) => (p ?? 0) >= 90 ? "err" : (p ?? 0) >= 85 ? "warn" : undefined;

export function NodeTab({ app }: { app: Integration }) {
  const [tf, setTf] = useState<Timeframe>("hour");
  const q = useApp<NodeStatus>(app.id, "status", { refetchMs: 15_000 });
  const rrd = useApp<{ points: RrdPoint[] }>(app.id, `rrd?timeframe=${tf}`, { refetchMs: 60_000 });
  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-32 rounded-2xl" /><Skeleton className="h-64 rounded-2xl" /></div>;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't read the Proxmox node" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const n = q.data;
  return (
    <div className="space-y-4">
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 className="text-lg font-semibold">Node {n.node}</h2>
          <span className="text-sm text-muted">Proxmox VE {n.version ?? "?"}{n.kernel ? ` · kernel ${n.kernel}` : ""}</span>
          {n.nodes.length > 1 && <span className="text-xs text-faint">Cluster: {n.nodes.map((x) => `${x.node} (${x.status})`).join(", ")}</span>}
        </div>
        <StatGrid cols={4}>
          <Stat label="CPU" value={n.cpu != null ? `${n.cpu}%` : "–"} tone={tone(n.cpu)} sub={n.cpus ? `${n.cpus} threads${n.cpu_model ? ` · ${n.cpu_model}` : ""}` : undefined} />
          <Stat label="Memory" value={n.mem.pct != null ? `${n.mem.pct}%` : "–"} tone={tone(n.mem.pct)} sub={usage(n.mem)} />
          <Stat label="Root disk" value={n.rootfs.pct != null ? `${n.rootfs.pct}%` : "–"} tone={tone(n.rootfs.pct)} sub={usage(n.rootfs)} />
          <Stat label="Uptime" value={formatUptime(n.uptime)} sub={n.load ? `Load ${n.load.join(" · ")}` : undefined} />
        </StatGrid>
        {n.swap.total ? <p className="mt-3 text-xs text-faint">Swap {usage(n.swap)} ({n.swap.pct ?? 0}%)</p> : null}
      </Card>

      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Node usage</h2>
          <TimeframePicker value={tf} onChange={setTf} />
        </div>
        {rrd.isLoading ? <Skeleton className="h-48" /> : rrd.isError ? <p className="text-sm text-err">{appErr(rrd.error)}</p> : <UsageCharts points={rrd.data?.points ?? []} timeframe={tf} />}
      </Card>

      <Card className="overflow-hidden">
        <h2 className="border-b border-border px-5 py-3 text-sm font-semibold">Storage</h2>
        <ul className="divide-y divide-border">
          {n.storage.map((s) => (
            <li key={s.id} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 px-5 py-3 sm:grid-cols-[14rem_1fr_10rem]">
              <div className="min-w-0">
                <p className="flex items-center gap-1.5 text-sm font-medium"><Database className="size-3.5 text-faint" />{s.id}</p>
                <p className="truncate text-xs text-faint">{s.type}{s.content ? ` · ${s.content.replaceAll(",", ", ")}` : ""}</p>
              </div>
              <div className="order-3 col-span-2 sm:order-none sm:col-span-1">{s.active && s.total ? <Bar value={s.pct} auto label={`${s.id} used`} /> : null}</div>
              <div className="text-end text-xs text-muted tabular">
                {!s.active ? <Pill tone="warn">inactive</Pill> : s.total ? <>{s.pct}% · {formatBytes((s.total ?? 0) - (s.used ?? 0), 0)} free</> : "–"}
                {s.shared && <span className="ms-2 inline-flex items-center gap-1 text-faint"><Share2 className="size-3" />shared</span>}
              </div>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
