import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AlertOctagon, BarChart3, Table2, XCircle } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import { successRate, type DayStat, type StatsData } from "@/lib/prowlarr";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Stat, StatGrid } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatNumber } from "@/lib/utils";

const AXIS = { fontSize: 11, fill: "var(--faint)" };
const TIP = { background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12, color: "var(--fg)" };
const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });

function ChartCard({ title, subtitle, legend, children }: { title: string; subtitle?: string; legend?: React.ReactNode; children: React.ReactNode }) {
  return (
    <Card className="p-5">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div><h3 className="text-sm font-semibold">{title}</h3>{subtitle && <p className="text-xs text-faint">{subtitle}</p>}</div>
        {legend}
      </div>
      <div className="h-56">{children}</div>
    </Card>
  );
}

function Swatch({ color, label, icon }: { color: string; label: string; icon?: React.ReactNode }) {
  return <span className="inline-flex items-center gap-1.5 text-xs text-muted"><span className="size-2.5 rounded-sm" style={{ background: color }} />{icon}{label}</span>;
}

export function StatsTab({ app }: { app: Integration }) {
  const [days, setDays] = useState(7);
  const [view, setView] = useState<"chart" | "table">("chart");
  const q = useApp<StatsData>(app.id, `indexer-stats?days=${days}`, { refetchMs: 300_000 });

  if (q.isLoading) return <div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-72 rounded-2xl" /><Skeleton className="h-72 rounded-2xl" /></div>;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't load statistics" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;

  const s = q.data;
  const series = s.series.map((d) => ({ ...d, ok: Math.max(0, d.queries - d.failed), label: day(d.date) }));
  const total = s.series.reduce((a, d) => ({ q: a.q + d.queries, g: a.g + d.grabs, f: a.f + d.failed }), { q: 0, g: 0, f: 0 });
  const rate = successRate(total.q, total.f);
  const top = s.indexers.slice(0, 10);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label="Time range" className="flex rounded-xl border border-border bg-card p-0.5">
          {[7, 14, 30].map((d) => (
            <button key={d} role="radio" aria-checked={days === d} onClick={() => setDays(d)} className={cn("rounded-lg px-3 py-1.5 text-sm", days === d ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>Last {d} days</button>
          ))}
        </div>
        <div role="radiogroup" aria-label="View" className="ms-auto flex rounded-xl border border-border bg-card p-0.5">
          <button role="radio" aria-checked={view === "chart"} onClick={() => setView("chart")} className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", view === "chart" ? "bg-fg/[0.08] font-medium" : "text-muted")}><BarChart3 className="size-4" />Charts</button>
          <button role="radio" aria-checked={view === "table"} onClick={() => setView("table")} className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", view === "table" ? "bg-fg/[0.08] font-medium" : "text-muted")}><Table2 className="size-4" />Table</button>
        </div>
      </div>

      <Card className="p-5">
        <StatGrid>
          <Stat label={`Queries, last ${days} days`} value={formatNumber(total.q)} />
          <Stat label="Grabs" value={formatNumber(total.g)} />
          <Stat label="Successful queries" value={rate != null ? `${rate}%` : "–"} tone={rate != null && rate < 90 ? "warn" : undefined} />
          <Stat label="Failed queries & grabs" value={formatNumber(total.f)} tone={total.f ? "err" : undefined} />
        </StatGrid>
      </Card>

      {view === "chart" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title="Queries per day" subtitle="Searches and RSS checks sent to indexers"
            legend={<div className="flex gap-3"><Swatch color="var(--viz-1)" label="Successful" /><Swatch color="var(--viz-fail)" label="Failed" icon={<XCircle className="size-3 text-err" />} /></div>}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap="28%">
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                <YAxis width={44} tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP}
                  formatter={(v, n) => [formatNumber(Number(v)), n === "ok" ? "Successful" : "Failed"]} labelFormatter={(l) => String(l)} />
                <Bar dataKey="ok" stackId="q" fill="var(--viz-1)" stroke="var(--card)" strokeWidth={2} maxBarSize={28} isAnimationActive={false} />
                <Bar dataKey="failed" stackId="q" fill="var(--viz-fail)" stroke="var(--card)" strokeWidth={2} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>
          <ChartCard title="Grabs per day" subtitle="Releases sent to a download client">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap="28%">
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                <YAxis width={44} tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP} formatter={(v) => [formatNumber(Number(v)), "Grabs"]} />
                <Bar dataKey="grabs" fill="var(--viz-2)" radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>
          <ChartCard title="Average response time" subtitle="Mean indexer response per day (ms)">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series} margin={{ top: 12, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                <YAxis width={44} tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                <Tooltip cursor={{ stroke: "var(--border-strong)" }} contentStyle={TIP} formatter={(v) => [v == null ? "–" : `${v} ms`, "Avg response"]} />
                <Line dataKey="avg_response_ms" stroke="var(--viz-3)" strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }} connectNulls isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </ChartCard>
          <ChartCard title="Busiest indexers" subtitle={`Top ${top.length} by queries`}>
            {top.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={top} layout="vertical" margin={{ top: 0, right: 8, bottom: 0, left: 0 }} barCategoryGap="22%">
                  <CartesianGrid horizontal={false} stroke="var(--border)" />
                  <XAxis type="number" tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={112} interval={0} tick={{ ...AXIS, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
                  <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP}
                    formatter={(v, _n, p) => [`${formatNumber(Number(v))} queries · ${formatNumber(p.payload.grabs)} grabs`, ""]} />
                  <Bar dataKey="queries" fill="var(--viz-1)" radius={[0, 4, 4, 0]} maxBarSize={16} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            ) : <p className="grid h-full place-items-center text-sm text-faint">No queries in this period.</p>}
          </ChartCard>
        </div>
      ) : <DailyTable series={s.series} />}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="overflow-hidden lg:col-span-2">
          <h3 className="px-5 pt-5 text-sm font-semibold">Per indexer, last {days} days</h3>
          <div className="mt-3 max-h-96 overflow-auto scrollbar-thin">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-elevated text-xs text-faint"><tr className="border-y border-border">
                <th className="px-5 py-2 text-start font-medium">Indexer</th><th className="px-3 py-2 text-end font-medium">Queries</th><th className="px-3 py-2 text-end font-medium">Grabs</th>
                <th className="px-3 py-2 text-end font-medium">Failed</th><th className="px-3 py-2 text-end font-medium">Success</th><th className="px-5 py-2 text-end font-medium">Avg response</th>
              </tr></thead>
              <tbody>
                {s.indexers.map((x) => {
                  const r = successRate(x.queries, x.failed);
                  return (
                    <tr key={x.id} className="border-b border-border last:border-0">
                      <td className="px-5 py-2 font-medium">{x.name}</td><td className="px-3 py-2 text-end tabular">{formatNumber(x.queries)}</td>
                      <td className="px-3 py-2 text-end tabular">{formatNumber(x.grabs)}</td>
                      <td className={cn("px-3 py-2 text-end tabular", x.failed ? "text-err" : "text-muted")}>{formatNumber(x.failed)}</td>
                      <td className={cn("px-3 py-2 text-end tabular", r != null && r < 90 && "text-warn")}>{r != null ? `${r}%` : "–"}</td>
                      <td className="px-5 py-2 text-end tabular text-muted">{x.avg_response_ms != null ? `${x.avg_response_ms} ms` : "–"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
        <Card className="p-5">
          <h3 className="text-sm font-semibold">Who's searching</h3>
          <p className="text-xs text-faint">Apps that queried Prowlarr (by user agent)</p>
          <ul className="mt-3 divide-y divide-border text-sm">
            {s.user_agents.length ? s.user_agents.slice(0, 8).map((u) => (
              <li key={u.name} className="flex items-center justify-between gap-2 py-2"><span className="truncate">{u.name}</span><span className="shrink-0 text-xs tabular text-muted">{formatNumber(u.queries)} q · {formatNumber(u.grabs)} g</span></li>
            )) : <li className="py-2 text-faint">No queries recorded.</li>}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function DailyTable({ series }: { series: DayStat[] }) {
  return (
    <Card className="overflow-hidden">
      <table className="w-full text-sm" aria-label="Daily indexer statistics">
        <thead className="bg-elevated text-xs text-faint"><tr className="border-b border-border">
          <th className="px-5 py-2 text-start font-medium">Day</th><th className="px-3 py-2 text-end font-medium">Queries</th><th className="px-3 py-2 text-end font-medium">Failed</th>
          <th className="px-3 py-2 text-end font-medium">RSS</th><th className="px-3 py-2 text-end font-medium">Grabs</th><th className="px-5 py-2 text-end font-medium">Avg response</th>
        </tr></thead>
        <tbody>
          {[...series].reverse().map((d) => (
            <tr key={d.date} className="border-b border-border last:border-0">
              <td className="px-5 py-2">{day(d.date)}</td><td className="px-3 py-2 text-end tabular">{formatNumber(d.queries)}</td>
              <td className={cn("px-3 py-2 text-end tabular", d.failed ? "text-err" : "text-muted")}>{formatNumber(d.failed)}</td>
              <td className="px-3 py-2 text-end tabular text-muted">{formatNumber(d.rss)}</td><td className="px-3 py-2 text-end tabular">{formatNumber(d.grabs)}</td>
              <td className="px-5 py-2 text-end tabular text-muted">{d.avg_response_ms != null ? `${d.avg_response_ms} ms` : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
