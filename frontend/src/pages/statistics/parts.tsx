import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Bar as ChartBar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BarChart3, ImageOff, Table2 } from "lucide-react";
import type { MediaRef } from "@/lib/crossapp";
import { journeyHref } from "@/lib/journey";
import { KINDS, METHOD, PERIODS, busiest, hourLabel, pointLabel, share, timeTicks, watchTime, weekday, type Period, type Share, type Streams, type TopTitle, type Watching } from "@/lib/stats";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { Bar, Empty } from "@/components/widgets/primitives";
import { cn, formatNumber } from "@/lib/utils";

const AXIS = { fontSize: 11, fill: "var(--faint)" };
const TIP = { background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12, color: "var(--fg)" };
export type View = "chart" | "table";

export function PeriodSwitch({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  return <Segmented label="Time range" value={value} onChange={onChange} options={PERIODS.map(({ value: v, label }) => ({ value: v, label }))} />;
}
export function ViewSwitch({ value, onChange }: { value: View; onChange: (v: View) => void }) {
  return <Segmented label="View" className="ms-auto" value={value} onChange={onChange}
    options={[{ value: "chart", label: <><BarChart3 className="size-4" />Charts</> }, { value: "table", label: <><Table2 className="size-4" />Table</> }]} />;
}

/** One subject on the page. */
export function Panel({ title, subtitle, aside, children, className }: { title: string; subtitle?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card className={cn("min-w-0 p-5", className)}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0"><h3 className="text-sm font-semibold">{title}</h3>{subtitle && <p className="text-xs text-faint">{subtitle}</p>}</div>
        {aside}
      </div>
      {children}
    </Card>
  );
}

function Swatch({ color, label }: { color: string; label: string }) {
  return <span className="inline-flex items-center gap-1.5 text-xs text-muted"><span className="size-2.5 rounded-sm" style={{ background: color }} />{label}</span>;
}

export interface Series { key: string; label: string; color: string; legend?: string }

/** Stacked bars over time, or the same numbers as a table. A value that isn't known is a dash, not a zero. */
export function TimeChart({ title, subtitle, view, first, data, series, format, axis, ticks }: {
  title: string; subtitle?: string; view: View; first: string; data: ({ label: string } & Record<string, number | string | null | undefined>)[]; series: Series[]; format: (n: number) => string; axis: (n: number) => string; ticks?: number[];
}) {
  return (
    <Panel title={title} subtitle={subtitle} aside={<div className="flex flex-wrap gap-x-3 gap-y-1">{series.map((s) => <Swatch key={s.key} color={s.color} label={s.legend ?? s.label} />)}</div>}>
      {view === "chart" ? (
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap="28%">
              <CartesianGrid vertical={false} stroke="var(--border)" />
              <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" minTickGap={12} />
              <YAxis width={44} tick={AXIS} axisLine={false} tickLine={false} tickFormatter={axis} allowDecimals={false} ticks={ticks} domain={ticks ? [0, ticks[ticks.length - 1]] : undefined} />
              <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP} itemStyle={{ color: "var(--fg)" }}
                formatter={(v, n) => [format(Number(v)), series.find((s) => s.key === n)?.label ?? String(n)]} />
              {series.map((s, i) => (
                <ChartBar key={s.key} dataKey={s.key} stackId="a" fill={s.color} stroke="var(--card)" strokeWidth={2} radius={i === series.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={28} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="-mx-5 -mb-5 max-h-96 overflow-auto scrollbar-thin">
          <table className="w-full text-sm" aria-label={title}>
            <thead className="sticky top-0 bg-elevated text-xs text-faint"><tr className="border-y border-border">
              <th className="px-5 py-2 text-start font-medium">{first}</th>{series.map((s) => <th key={s.key} className="px-5 py-2 text-end font-medium">{s.label}</th>)}
            </tr></thead>
            <tbody>
              {[...data].reverse().map((d) => (
                <tr key={d.label} className="border-b border-border last:border-0">
                  <td className="px-5 py-2">{d.label}</td>{series.map((s) => <td key={s.key} className="px-5 py-2 text-end tabular">{d[s.key] == null ? "–" : format(Number(d[s.key]))}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

const UNIT = { day: "Day", week: "Week from", month: "Month", year: "Year" };
/** Watch time over the period, movies against episodes. */
export function WatchTimeChart({ w, view }: { w: Watching; view: View }) {
  const { unit, points } = w.over_time;
  const kinds = KINDS.filter((k) => k.key !== "other" || w.totals.kinds.other > 0);
  return (
    <TimeChart title={`Watch time per ${unit}`} view={view} first={UNIT[unit]} data={points.map((p) => ({ ...p, label: pointLabel(p.date, unit) }))}
      series={kinds.map((k) => ({ ...k, legend: `${k.label} ${share(w.totals.kinds[k.key], w.totals.seconds)}` }))}
      format={watchTime} ticks={timeTicks(Math.max(...points.map((p) => p.movie + p.episode + p.other), 0))} axis={(n) => (n && n < 3600 ? `${n / 60}m` : `${formatNumber(n / 3600)}h`)} />
  );
}

/** Which hours of which days are watched most: one colour, stronger for more. A table, so every cell can be read out. */
export function HoursPanel({ hours, title, className }: { hours: number[][]; title: string; className?: string }) {
  const max = Math.max(...hours.flat(), 1);
  const top = busiest(hours);
  const shade = (s: number) => (s ? `color-mix(in oklab, var(--viz-1) ${Math.round(18 + 82 * (s / max))}%, transparent)` : undefined);
  return (
    <Panel title={title} subtitle={top ? `Most on ${weekday(top.day)}s, and around ${hourLabel(top.hour)}` : undefined} className={className}
      aside={<span aria-hidden className="flex items-center gap-1 text-xs text-faint">Less{[0.1, 0.4, 0.7, 1].map((x) => <span key={x} className="size-2.5 rounded-sm" style={{ background: shade(x * max) }} />)}More</span>}>
      <table className="w-full table-fixed border-separate border-spacing-0.5" aria-label={title}>
        <colgroup><col className="w-9" /></colgroup>
        <thead><tr><th><span className="sr-only">Day</span></th>{Array.from({ length: 24 }, (_, h) => (
          <th key={h} scope="col" className="overflow-visible whitespace-nowrap text-start text-[10px] font-normal text-faint"><span className="sr-only">{h % 6 ? hourLabel(h) : ""}</span>{h % 6 === 0 && hourLabel(h)}</th>
        ))}</tr></thead>
        <tbody>
          {hours.map((row, d) => (
            <tr key={d}>
              <th scope="row" className="pe-1 text-start text-[11px] font-normal text-faint">{weekday(d, "short")}</th>
              {row.map((s, h) => (
                <td key={h} title={`${weekday(d)}, ${hourLabel(h)}: ${watchTime(s)}`} className={cn("h-6 rounded-[3px] p-0 hover:outline hover:outline-1 hover:outline-fg/40", !s && "bg-fg/[0.04]")} style={{ background: shade(s) }}>
                  <span className="sr-only">{watchTime(s)}</span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function Thumb({ src }: { src: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="grid h-12 w-8 shrink-0 place-items-center overflow-hidden rounded-md border border-border bg-bg-subtle text-faint">
      {src && !failed ? <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" /> : <ImageOff className="size-3.5" />}
    </span>
  );
}

/** A title in a list, linked to its Media journey. `part` draws a bar: how much of the longest one it is. */
export function TitleRow({ image, title, year, detail, value, part, to }: { image: string | null; title: string; year?: number | null; detail: string; value: string; part?: number; to: MediaRef | null }) {
  const href = to ? journeyHref(to) : null;
  return (
    <li className="flex items-center gap-3 py-2">
      <Thumb src={image} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <p className="min-w-0 flex-1 truncate text-sm font-medium" title={title}>{href ? <Link to={href} className="hover:underline">{title}</Link> : title}{year ? <span className="font-normal text-faint"> {year}</span> : null}</p>
          <span className="shrink-0 text-xs tabular text-muted">{value}</span>
        </div>
        <p className="truncate text-xs text-faint" title={detail}>{detail}</p>
        {part != null && <Bar value={part * 100} accent="var(--viz-1)" className="mt-1.5" label={title} />}
      </div>
    </li>
  );
}

export function TopTitles({ titles, className }: { titles: TopTitle[]; className?: string }) {
  const detail = (t: TopTitle) => [
    t.kind === "series" ? `${formatNumber(t.episodes)} ${t.episodes === 1 ? "episode" : "episodes"}` : t.kind === "movie" ? "Movie" : "Other",
    t.people?.length ? t.people.join(", ") : t.viewers > 1 ? `${t.viewers} people` : "",
  ].filter(Boolean).join(" · ");
  return (
    <Panel title="Most watched" subtitle="By watch time" className={className}>
      {titles.length ? <ul className="divide-y divide-border">{titles.map((t) => <TitleRow key={t.key} image={t.image} title={t.title} year={t.year} detail={detail(t)} value={watchTime(t.seconds)} part={t.seconds / titles[0].seconds} to={t.ref} />)}</ul>
        : <Empty>Nothing watched in this period.</Empty>}
    </Panel>
  );
}

function Shares({ title, rows, total, label }: { title: string; rows: Share[]; total: number; label?: (k: string) => { label: string; help?: string } }) {
  return (
    <div className="min-w-0">
      <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-faint">{title}</h4>
      <ul className="space-y-2.5">
        {rows.map((r) => {
          const l = label?.(r.key) ?? { label: r.key };
          return (
            <li key={r.key} title={`${watchTime(r.seconds)}, ${formatNumber(r.plays)} ${r.plays === 1 ? "play" : "plays"}`}>
              <div className="mb-1 flex items-baseline gap-2 text-[13px]"><span className="min-w-0 flex-1 truncate">{l.label}{l.help && <span className="text-xs text-faint"> · {l.help}</span>}</span><span className="shrink-0 text-xs tabular text-muted">{share(r.seconds, total)}</span></div>
              <Bar value={(100 * r.seconds) / (total || 1)} accent="var(--viz-1)" label={l.label} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Direct play against transcoding, and what people watch on. */
export function StreamsPanel({ streams, seconds, className }: { streams: Streams | null; seconds: number; className?: string }) {
  return (
    <Panel title="How it's played" className={className}
      subtitle={streams ? `Share of watch time${seconds > streams.seconds ? `, from the ${watchTime(streams.seconds)} ArrHub saw playing` : ""}` : undefined}>
      {streams ? (
        <div className="grid gap-6 md:grid-cols-3">
          <Shares title="Playback" rows={streams.methods} total={streams.seconds} label={(k) => METHOD[k] ?? METHOD.unknown} />
          <Shares title="Devices" rows={streams.devices} total={streams.seconds} />
          <Shares title="Apps" rows={streams.apps} total={streams.seconds} />
        </div>
      ) : <Empty>Not known yet. ArrHub notes devices and transcoding while something plays, so this fills in from now on.</Empty>}
    </Panel>
  );
}
