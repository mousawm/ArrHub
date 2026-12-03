import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { RrdPoint, Timeframe } from "@/lib/proxmox";
import { formatBytes } from "@/lib/utils";
import { cn } from "@/lib/utils";

const AXIS = { fontSize: 11, fill: "var(--faint)" };
const TIP = { background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12, color: "var(--fg)" };

export const TIMEFRAMES: { id: Timeframe; label: string }[] = [
  { id: "hour", label: "Hour" }, { id: "day", label: "Day" }, { id: "week", label: "Week" }, { id: "month", label: "Month" },
];

export function TimeframePicker({ value, onChange }: { value: Timeframe; onChange: (t: Timeframe) => void }) {
  return (
    <div role="radiogroup" aria-label="Chart range" className="flex rounded-xl border border-border bg-card p-0.5">
      {TIMEFRAMES.map((t) => (
        <button key={t.id} role="radio" aria-checked={value === t.id} onClick={() => onChange(t.id)}
          className={cn("rounded-lg px-3 py-1.5 text-sm", value === t.id ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>{t.label}</button>
      ))}
    </div>
  );
}

function tick(tf: Timeframe) {
  return (t: number) => {
    const d = new Date(t * 1000);
    return tf === "hour" || tf === "day" ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", day: "numeric" });
  };
}
const when = (t: unknown) => new Date(Number(t) * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

function Frame({ title, subtitle, legend, children, compact }: { title: string; subtitle?: string; legend?: React.ReactNode; children: React.ReactNode; compact?: boolean }) {
  return (
    <figure className="min-w-0">
      <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <span><span className="text-sm font-semibold">{title}</span>{subtitle && <span className="ms-2 text-xs text-faint">{subtitle}</span>}</span>{legend}
      </figcaption>
      <div className={compact ? "h-36" : "h-48"}>{children}</div>
    </figure>
  );
}
function Swatch({ color, label }: { color: string; label: string }) {
  return <span className="inline-flex items-center gap-1.5 text-xs text-muted"><span className="h-0.5 w-3 rounded-full" style={{ background: color }} />{label}</span>;
}

/** CPU %, memory and network over time. One series per chart, except network (in/out, with a legend). */
export function UsageCharts({ points, timeframe, compact }: { points: RrdPoint[]; timeframe: Timeframe; compact?: boolean }) {
  const data = points.filter((p) => p.cpu != null || p.mem != null);
  if (!data.length) return <p className="py-8 text-center text-sm text-faint">No chart data reported for this range yet.</p>;
  const maxmem = Math.max(...data.map((p) => p.maxmem ?? 0));
  const fmt = tick(timeframe);
  const x = <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} scale="time" tickFormatter={fmt} tick={AXIS} axisLine={false} tickLine={false} minTickGap={40} />;
  return (
    <div className={cn("grid gap-6", compact ? "md:grid-cols-3" : "lg:grid-cols-3")}>
      <Frame title="CPU" subtitle="% of allocated cores" compact={compact}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />{x}
            <YAxis width={36} tick={AXIS} axisLine={false} tickLine={false} domain={[0, (m: number) => Math.max(10, Math.ceil(m / 10) * 10)]} unit="%" />
            <Tooltip contentStyle={TIP} labelFormatter={when} formatter={(v) => [`${Number(v).toFixed(1)}%`, "CPU"]} />
            <Area dataKey="cpu" stroke="var(--viz-1)" fill="var(--viz-1)" fillOpacity={0.12} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
          </AreaChart>
        </ResponsiveContainer>
      </Frame>
      <Frame title="Memory" subtitle={maxmem ? `of ${formatBytes(maxmem, 0)}` : undefined} compact={compact}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />{x}
            <YAxis width={64} tick={AXIS} axisLine={false} tickLine={false} domain={[0, maxmem || "auto"]} tickFormatter={(v) => formatBytes(v, 0)} />
            <Tooltip contentStyle={TIP} labelFormatter={when} formatter={(v) => [formatBytes(Number(v)), "Used"]} />
            <Area dataKey="mem" stroke="var(--viz-2)" fill="var(--viz-2)" fillOpacity={0.12} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
          </AreaChart>
        </ResponsiveContainer>
      </Frame>
      <Frame title="Network" subtitle="per second" compact={compact}
        legend={<span className="flex gap-3"><Swatch color="var(--viz-1)" label="In" /><Swatch color="var(--viz-3)" label="Out" /></span>}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />{x}
            <YAxis width={64} tick={AXIS} axisLine={false} tickLine={false} tickFormatter={(v) => formatBytes(v, 0)} />
            <Tooltip contentStyle={TIP} labelFormatter={when} formatter={(v, n) => [`${formatBytes(Number(v))}/s`, n === "netin" ? "In" : "Out"]} />
            <Line dataKey="netin" stroke="var(--viz-1)" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            <Line dataKey="netout" stroke="var(--viz-3)" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
          </LineChart>
        </ResponsiveContainer>
      </Frame>
    </div>
  );
}
