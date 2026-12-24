import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { HardDrive } from "lucide-react";
import { pointLabel, share, useLibraryStats, useQualityStats, type LibraryStats, type MonthPoint } from "@/lib/stats";
import { AppErrors } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Bar, Empty, Stat, StatGrid } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatBytes, formatNumber, timeAgo } from "@/lib/utils";
import { Failed, Loading } from "./Everyone";
import { Panel, TimeChart, TitleRow, ViewSwitch, type View } from "./parts";

const ADD = "/settings/integrations?add=1";
const FEW = 8;
const plural = (n: number | null, one: string, many = `${one}s`) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** What's on disk, how it grows, and what of it nobody watches. */
export function LibraryTab() {
  const [view, setView] = useState<View>("chart");
  const q = useLibraryStats();
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <Failed error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const missing = d.subtitles && { app: d.subtitles[0].app, movies: sum(d.subtitles.map((s) => s.movies)), episodes: sum(d.subtitles.map((s) => s.episodes)) };
  return (
    <div className="space-y-4">
      <AppErrors errors={d.errors} what="so some numbers below are left out." />
      {!d.apps.length ? <EmptyState icon={HardDrive} title="No library apps added">Add Sonarr or Radarr in <Link className="underline" to={ADD}>Settings → Integrations</Link> to see what's in your library.</EmptyState> : d.disk && (
        <>
          <Card className="p-5">
            <StatGrid>
              <Stat label="Movies" value={formatNumber(d.disk.movies)} />
              <Stat label="Episodes" value={formatNumber(d.disk.episodes)} sub={d.disk.shows != null ? `from ${plural(d.disk.shows, "show")}` : undefined} />
              <Stat label="Storage used" value={formatBytes(d.disk.size)} />
              {missing && (missing.movies != null || missing.episodes != null) && (
                <Stat label="Without subtitles" tone={missing.movies || missing.episodes ? undefined : "ok"}
                  value={<Link to={`/app/${missing.app.id}/wanted`} className="hover:underline">{formatNumber((missing.movies ?? 0) + (missing.episodes ?? 0))}</Link>}
                  sub={[missing.episodes ? plural(missing.episodes, "episode") : "", missing.movies ? plural(missing.movies, "movie") : ""].filter(Boolean).join(", ") || "Nothing missing"} />
              )}
            </StatGrid>
            <p className="mt-4 border-t border-border pt-3 text-xs text-faint">Only what's on disk is counted, not what you're still waiting for.</p>
          </Card>
          {(d.added || d.downloads) && <div className="flex"><ViewSwitch value={view} onChange={setView} /></div>}
          <div className="grid gap-4 lg:grid-cols-2">
            {d.added && <Months title="Titles added per month" subtitle="Without deleted titles" points={d.added} other="shows" view={view} />}
            {d.downloads && <Months title="Downloads per month" subtitle="With upgrades, without deleted titles" points={d.downloads} other="episodes" view={view} />}
          </div>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <QualityPanel />
            <Panel title="Where it's stored" subtitle="By library folder">
              {d.disk.folders.length ? (
                <ul className="space-y-2.5">
                  {d.disk.folders.map((f) => <PartRow key={`${f.app.id}:${f.folder}`} label={f.folder} detail={`${f.app.name}, ${plural(f.titles, "title")}`} value={`${formatBytes(f.size)} · ${share(f.size, d.disk!.size)}`} part={f.size / (d.disk!.size || 1)} />)}
                </ul>
              ) : <Empty>Nothing on disk yet.</Empty>}
            </Panel>
          </div>
        </>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2"><Unwatched d={d} /><Requests d={d} /></div>
    </div>
  );
}

const sum = (xs: (number | null)[]) => { const known = xs.filter((x): x is number => x != null); return known.length ? known.reduce((a, b) => a + b, 0) : null; };

function Months({ title, subtitle, points, other, view }: { title: string; subtitle: string; points: MonthPoint[]; other: "shows" | "episodes"; view: View }) {
  const series = [{ key: "movies", label: "Movies", color: "var(--viz-1)" }, { key: other, label: other === "shows" ? "Shows" : "Episodes", color: "var(--viz-2)" }]
    .filter((s) => points.some((p) => p[s.key as "movies"] != null)); // an app that isn't there has no line, rather than a flat one
  return <TimeChart title={title} subtitle={subtitle} view={view} first="Month" data={points.map((p) => ({ ...p, label: pointLabel(p.date, "month") }))} series={series} format={formatNumber} axis={formatNumber} />;
}

function PartRow({ label, detail, value, part }: { label: string; detail: string; value: string; part: number }) {
  return (
    <li>
      <div className="mb-1 flex items-baseline gap-2 text-[13px]"><span className="min-w-0 flex-1 truncate" title={label}>{label}<span className="text-xs text-faint"> · {detail}</span></span><span className="shrink-0 text-xs tabular text-muted">{value}</span></div>
      <Bar value={part * 100} accent="var(--viz-1)" label={label} />
    </li>
  );
}

function QualityPanel() {
  const q = useQualityStats(true);
  const total = (q.data?.qualities ?? []).reduce((a, x) => a + (x.movies ?? 0) + (x.episodes ?? 0), 0);
  return (
    <Panel title="Quality" subtitle="Files by resolution">
      {q.isLoading ? <Skeleton className="h-32 rounded-2xl" /> : q.isError || !q.data?.qualities ? <Empty>Couldn't load this. {q.isError ? "Try again in a moment." : q.data?.errors.map((e) => `${e.name}: ${e.message}`).join(" ")}</Empty> : (
        <div className="space-y-3">
          <AppErrors errors={q.data.errors} what="so its files aren't counted here." />
          {q.data.qualities.length ? (
            <ul className="space-y-2.5">
              {q.data.qualities.map((x) => {
                const n = (x.movies ?? 0) + (x.episodes ?? 0);
                return <PartRow key={x.label} label={x.label} part={n / total} value={share(n, total)}
                  detail={[x.movies ? plural(x.movies, "movie") : "", x.episodes ? plural(x.episodes, "episode file") : "", formatBytes(x.size)].filter(Boolean).join(", ")} />;
              })}
            </ul>
          ) : <Empty>Nothing on disk yet.</Empty>}
        </div>
      )}
    </Panel>
  );
}

/** A section that needs an app that isn't there says which, in one line. */
const Needs = ({ children }: { children: ReactNode }) => <Empty>{children} in <Link className="underline" to={ADD}>Settings → Integrations</Link>.</Empty>;

function Unwatched({ d }: { d: LibraryStats }) {
  const [all, setAll] = useState(false);
  const u = d.unwatched;
  const shown = u ? (all ? u.items : u.items.slice(0, FEW)) : [];
  return (
    <Panel title="Never watched" subtitle={u?.count ? `${plural(u.count, "title")}, ${formatBytes(u.size)}. Biggest first` : "On disk, but nobody has started it"}>
      {!d.apps.length ? <Needs>Add Sonarr or Radarr</Needs> : !d.players.length ? <Needs>To see what nobody watches, add Jellyfin or Plex</Needs> : !u ? <Empty>Not known right now, because an app couldn't be checked.</Empty> : (
        <>
          {u.count ? <ul className="divide-y divide-border">{shown.map((t) => <TitleRow key={t.key} image={t.image} title={t.title} year={t.year} detail={[t.kind === "movie" ? "Movie" : "Show", t.added ? `added ${timeAgo(t.added)}` : ""].filter(Boolean).join(" · ")} value={formatBytes(t.size)} to={t.ref} />)}</ul>
            : <Empty>{u.titles > u.not_on_server ? "Everything has been watched, or at least started." : "Nothing to compare yet."}</Empty>}
          {u.items.length > FEW && <Button size="sm" variant="ghost" className="mt-2" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show ${u.items.length < u.count ? `the biggest ${u.items.length}` : `all ${u.items.length}`}`}</Button>}
          {u.not_on_server > 0 && <p className="mt-3 text-xs text-faint">{plural(u.not_on_server, "title")} on disk {u.not_on_server === 1 ? "isn't" : "aren't"} in {d.players.map((p) => p.name).join(" or ")}, so {u.not_on_server === 1 ? "it's" : "they're"} left out.</p>}
        </>
      )}
    </Panel>
  );
}

function Requests({ d }: { d: LibraryStats }) {
  const r = d.requests;
  return (
    <Panel title="Requests that were watched" subtitle="Of what arrived, whoever asked for it">
      {!d.seerr ? <Needs>To see if requests get watched, add Seerr</Needs> : !d.players.length ? <Needs>To see if requests get watched, add Jellyfin or Plex</Needs> : !r ? <Empty>Not known right now, because an app couldn't be checked.</Empty> : !r.arrived ? <Empty>No requested titles have arrived yet.</Empty> : (
        <>
          <div className="mb-1.5 flex items-baseline gap-2"><span className="flex-1 text-lg font-semibold tracking-tight tabular">{formatNumber(r.watched)} of {formatNumber(r.arrived)}</span><span className="text-xs tabular text-muted">{share(r.watched, r.arrived)}</span></div>
          <Bar value={(100 * r.watched) / r.arrived} accent="var(--viz-1)" label="Requests that were watched" />
          {r.waiting.length > 0 && <><h4 className="mb-1 mt-4 text-[11px] font-medium uppercase tracking-wider text-faint">Not watched yet, oldest first</h4>
            <ul className="divide-y divide-border">{r.waiting.slice(0, FEW).map((t, i) => <TitleRow key={i} image={t.image} title={t.title} year={t.year} detail={t.kind === "movie" ? "Movie" : "Show"} value={t.requested ? timeAgo(t.requested) : ""} to={t.ref} />)}</ul></>}
        </>
      )}
    </Panel>
  );
}
