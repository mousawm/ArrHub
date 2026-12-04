import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatSpeed } from "@/lib/utils";

export interface SpeedPoint { t: number; dl: number; ul: number }

export function SpeedChart({ points, accent, showUpload }: { points: SpeedPoint[]; accent: string; showUpload: boolean }) {
  if (points.length < 2) return <div className="grid h-40 place-items-center text-xs text-faint">Collecting speed samples…</div>;
  return (
    <div className="h-40" role="img" aria-label="Transfer speed over time">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 6, right: 4, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id="dl-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={accent} stopOpacity={0.35} /><stop offset="100%" stopColor={accent} stopOpacity={0} /></linearGradient>
            <linearGradient id="ul-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#22c55e" stopOpacity={0.25} /><stop offset="100%" stopColor="#22c55e" stopOpacity={0} /></linearGradient>
          </defs>
          <XAxis dataKey="t" hide />
          <YAxis width={84} tickFormatter={(v) => formatSpeed(Number(v))} tick={{ fontSize: 10, fill: "var(--faint)" }} axisLine={false} tickLine={false} domain={[0, "dataMax"]} />
          <Tooltip contentStyle={{ background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12 }}
            labelFormatter={(t) => new Date(Number(t) * 1000).toLocaleTimeString()} formatter={(v, n) => [formatSpeed(Number(v)), n === "dl" ? "Download" : "Upload"]} />
          <Area type="monotone" dataKey="dl" stroke={accent} strokeWidth={1.75} fill="url(#dl-grad)" isAnimationActive={false} />
          {showUpload && <Area type="monotone" dataKey="ul" stroke="#22c55e" strokeWidth={1.5} fill="url(#ul-grad)" isAnimationActive={false} />}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
