import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  AlertOctagon, ArrowUpCircle, BarChart3, Captions, CheckCircle2, ChevronLeft, ChevronRight, Download, ExternalLink, FileX2, Hand, Languages,
  Loader2, PackageOpen, RefreshCw, RotateCcw, Search, ShieldAlert, Table2, Upload, Wand2,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import {
  langLabel, type LangProfile, type Provider, type SubHistoryItem, type SubHistoryPage, type SubLang, type SubStats, type WantedItem, type WantedPage,
} from "@/lib/subtitles";
import type { Integration } from "@/lib/types";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Segmented } from "@/components/ui/segmented";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Bar as Meter, Pill, Stat, StatGrid } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { InfoStatusTab } from "../InfoStatusTab";
import { cn, formatNumber, timeAgo } from "@/lib/utils";

type Kind = "episodes" | "movies";
const PAGE = 50;
const KIND_OPTS = (counts: Partial<Record<Kind, number | undefined>>) => ([
  { value: "episodes" as Kind, label: <>Episodes{counts.episodes != null && <span className="tabular text-faint">{formatNumber(counts.episodes)}</span>}</> },
  { value: "movies" as Kind, label: <>Movies{counts.movies != null && <span className="tabular text-faint">{formatNumber(counts.movies)}</span>}</> },
]);

function Pager({ start, total, onChange }: { start: number; total: number; onChange: (s: number) => void }) {
  if (total <= PAGE) return null;
  return (
    <div className="flex items-center justify-end gap-2 text-sm text-muted">
      <span className="tabular">{start + 1}–{Math.min(start + PAGE, total)} of {formatNumber(total)}</span>
      <Button size="icon-sm" variant="ghost" aria-label="Previous page" disabled={start === 0} onClick={() => onChange(Math.max(0, start - PAGE))}><ChevronLeft /></Button>
      <Button size="icon-sm" variant="ghost" aria-label="Next page" disabled={start + PAGE >= total} onClick={() => onChange(start + PAGE)}><ChevronRight /></Button>
    </div>
  );
}

function bazarrLink(app: Integration, it: { kind: string; id: number | null; series_id?: number | null }) {
  if (it.kind === "movie" || (!it.series_id && it.id)) return `${app.native_url}/movies/${it.id}`;
  return `${app.native_url}/series/${it.series_id}`;
}

// ---- Status: InfoStatus + providers + language profiles ------------------------------
export function BazarrStatusTab({ app }: { app: Integration }) {
  return (
    <div className="space-y-4">
      <InfoStatusTab app={app} />
      <div className="grid gap-4 lg:grid-cols-2">
        <ProvidersCard app={app} />
        <ProfilesCard app={app} />
      </div>
    </div>
  );
}

function ProvidersCard({ app }: { app: Integration }) {
  const q = useApp<Provider[]>(app.id, "providers", { refetchMs: 60_000 });
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const reset = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/providers/reset`, { method: "POST" }),
    onSuccess: () => { toast.success("Throttled providers reset", { description: "Bazarr will use them again on its next search." }); setConfirm(false); qc.invalidateQueries({ queryKey: ["app", app.id] }); },
    onError: (e) => toast.error("Couldn't reset providers", { description: appErr(e) }),
  });
  const items = q.data ?? [];
  const throttled = items.filter((p) => p.throttled);
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between gap-2 border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold">Providers</h2>
        {!isReadOnly(app) && throttled.length > 0 && <Button size="sm" onClick={() => setConfirm(true)}><RotateCcw /> Reset throttled</Button>}
      </div>
      {q.isLoading ? <Skeleton className="m-5 h-24 rounded-xl" />
        : q.isError ? <p className="px-5 py-4 text-sm text-err">{appErr(q.error)}</p>
        : !items.length ? <p className="px-5 py-4 text-sm text-faint">No subtitle providers are enabled in Bazarr.</p>
        : (
          <ul className="divide-y divide-border" aria-label="Subtitle providers">
            {items.map((p) => (
              <li key={p.name} className="flex flex-wrap items-center gap-3 px-5 py-2.5 text-sm">
                <span className="min-w-0 flex-1 truncate font-medium">{p.name}</span>
                {p.throttled
                  ? <><Pill tone="warn"><ShieldAlert className="size-3" />{p.status || "Throttled"}</Pill>{p.retry && <span className="text-xs text-faint">retry {p.retry}</span>}</>
                  : <Pill tone="ok"><CheckCircle2 className="size-3" />Active</Pill>}
                {p.throttled && <Reasons reasons={p.reasons} app={app.name} tone="warn" className="basis-full" />}
              </li>
            ))}
          </ul>
        )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={reset.isPending} title="Reset throttled providers?"
        description="Bazarr paused these providers after errors or rate limits. Resetting lets Bazarr try them again straight away; if the cause is still there they will be throttled again."
        diff={throttled.map((p) => ({ field: p.name, from: p.status || "Throttled", to: "Active" }))} confirmLabel="Reset" onConfirm={() => reset.mutate()} />
    </Card>
  );
}

function ProfilesCard({ app }: { app: Integration }) {
  const q = useApp<LangProfile[]>(app.id, "profiles", { refetchMs: 300_000 });
  return (
    <Card className="overflow-hidden">
      <h2 className="border-b border-border px-5 py-3 text-sm font-semibold">Language profiles</h2>
      {q.isLoading ? <Skeleton className="m-5 h-24 rounded-xl" />
        : q.isError ? <p className="px-5 py-4 text-sm text-err">{appErr(q.error)}</p>
        : !(q.data ?? []).length ? <p className="px-5 py-4 text-sm text-faint">No language profiles yet. Create one in Bazarr so it knows which subtitles to find.</p>
        : (
          <ul className="divide-y divide-border">
            {q.data!.map((p) => (
              <li key={p.id} className="px-5 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium">{p.name}</span>
                  {p.cutoff && <span className="text-xs text-faint">stops upgrading at {p.cutoff}</span>}
                  {p.tag && <Pill>tag: {p.tag}</Pill>}
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {p.languages.map((l, i) => <Pill key={i} tone="info"><Languages className="size-3" />{langLabel(l)}</Pill>)}
                </div>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

// ---- Wanted -------------------------------------------------------------------------
export function WantedTab({ app }: { app: Integration }) {
  const [kind, setKind] = useState<Kind>("episodes");
  const [start, setStart] = useState(0);
  const [filter, setFilter] = useState("");
  const [searchAll, setSearchAll] = useState(false);
  const ro = isReadOnly(app);
  const qc = useQueryClient();
  const eps = useApp<WantedPage>(app.id, `wanted?kind=episodes&start=${kind === "episodes" ? start : 0}&length=${PAGE}`, { refetchMs: 30_000 });
  const mov = useApp<WantedPage>(app.id, `wanted?kind=movies&start=${kind === "movies" ? start : 0}&length=${PAGE}`, { refetchMs: 30_000 });
  const q = kind === "episodes" ? eps : mov;
  const jobs = q.data?.jobs ?? [];
  const busy = jobs.length > 0;
  useApp<WantedPage>(app.id, `wanted?kind=${kind}&start=${start}&length=${PAGE}`, { refetchMs: busy ? 5000 : 30_000, enabled: busy });

  const search = useMutation({
    mutationFn: ({ it, l }: { it: WantedItem; l: SubLang }) => api(`/api/apps/${app.id}/subtitles/search`, {
      method: "POST", json: { kind: it.kind, id: it.id, series_id: it.series_id ?? null, language: l.code, forced: l.forced, hi: l.hi, title: itemTitle(it) },
    }),
    onSuccess: (_d, { it, l }) => {
      toast.success(`Searching ${langLabel(l)} subtitles`, { description: `${itemTitle(it)}. Bazarr queued the search; the item leaves this list once a subtitle is found.` });
      window.setTimeout(() => qc.invalidateQueries({ queryKey: ["app", app.id] }), 2500);
    },
    onError: (e, { l }) => toast.error(`Couldn't search ${l.name} subtitles`, { description: appErr(e) }),
  });
  const all = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/subtitles/search-all`, { method: "POST", json: { kind } }),
    onSuccess: () => { toast.success(`Searching all wanted ${kind}`, { description: "Bazarr queued the search. Progress shows above the list." }); setSearchAll(false); window.setTimeout(() => qc.invalidateQueries({ queryKey: ["app", app.id] }), 1500); },
    onError: (e) => toast.error("Couldn't start the search", { description: appErr(e) }),
  });

  const items = useMemo(() => (q.data?.items ?? []).filter((it) => !filter || `${it.title} ${it.episode ?? ""} ${it.episode_title ?? ""} ${it.missing.map((m) => m.name).join(" ")}`.toLowerCase().includes(filter.toLowerCase())), [q.data, filter]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Wanted type" value={kind} onChange={(k) => { setKind(k); setStart(0); }} options={KIND_OPTS({ episodes: eps.data?.total, movies: mov.data?.total })} />
        <div className="relative min-w-48 flex-1">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter this page by title or language" aria-label="Filter wanted items" className="ps-9" />
        </div>
        {!ro && <Button onClick={() => setSearchAll(true)} disabled={!q.data?.total}><Search /> Search all {kind}</Button>}
      </div>

      {busy && (
        <Card className="space-y-2 p-4" role="status" aria-live="polite">
          {jobs.map((j) => (
            <div key={j.id} className="flex flex-wrap items-center gap-3 text-sm">
              <Loader2 className="size-4 animate-spin text-sky-500" />
              <span className="font-medium">{j.name}</span>
              <span className="text-xs text-faint">{j.status === "pending" ? "Queued in Bazarr" : j.message ?? "Running"}</span>
              {j.progress != null && <div className="flex min-w-40 flex-1 items-center gap-2"><Meter value={j.progress} accent={app.accent} label={`${j.name} progress`} /><span className="text-xs tabular text-muted">{j.progress}%</span></div>}
            </div>
          ))}
        </Card>
      )}

      {q.isLoading ? <Skeleton className="h-80 rounded-2xl" />
        : q.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load wanted subtitles" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !q.data?.total ? <EmptyState icon={CheckCircle2} title={`No ${kind} are missing subtitles`}>Everything matches its language profile in Bazarr.</EmptyState>
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label={`Wanted ${kind}`}>
              {items.map((it) => (
                <li key={`${it.kind}-${it.id}`} className="flex flex-wrap items-center gap-3 px-5 py-3">
                  <Captions className="size-4 shrink-0 text-faint" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <a href={bazarrLink(app, it)} target="_blank" rel="noreferrer" className="group inline-flex max-w-full items-center gap-1.5 text-sm font-medium hover:underline">
                      <span className="truncate">{it.title}{it.episode ? ` · ${it.episode}` : ""}</span>
                      <ExternalLink className="size-3 shrink-0 text-faint opacity-0 group-hover:opacity-100" aria-hidden />
                    </a>
                    {it.episode_title && <p className="truncate text-xs text-faint">{it.episode_title}</p>}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {it.missing.map((l) => {
                      const pending = search.isPending && search.variables?.it.id === it.id && search.variables.l.code === l.code;
                      return ro
                        ? <Pill key={l.code + l.forced + l.hi} tone="warn">{langLabel(l)}</Pill>
                        : (
                          <Button key={l.code + l.forced + l.hi} size="sm" variant="secondary" disabled={pending} onClick={() => search.mutate({ it, l })}
                            aria-label={`Search ${langLabel(l)} subtitles for ${itemTitle(it)}`}>
                            {pending ? <Loader2 className="animate-spin" /> : <Search />}{langLabel(l)}
                          </Button>
                        );
                    })}
                  </div>
                </li>
              ))}
              {!items.length && <li className="px-5 py-6 text-center text-sm text-faint">Nothing on this page matches "{filter}".</li>}
            </ul>
          </Card>
        )}
      {q.data && <Pager start={start} total={q.data.total} onChange={setStart} />}

      <ConfirmDialog open={searchAll} onOpenChange={setSearchAll} busy={all.isPending} title={`Search all wanted ${kind}?`}
        description={<>Bazarr will search every provider for all <b>{formatNumber(q.data?.total ?? 0)}</b> {kind} missing subtitles. With many items this can take a while and use up provider limits.</>}
        confirmLabel="Start search" onConfirm={() => all.mutate()} />
    </div>
  );
}

function itemTitle(it: { title: string; episode?: string | null }) {
  return `${it.title}${it.episode ? ` ${it.episode}` : ""}`;
}

// ---- History ------------------------------------------------------------------------
const ACTION_ICON: Record<string, { icon: LucideIcon; tone?: string }> = {
  downloaded: { icon: Download, tone: "text-ok" }, manual: { icon: Hand, tone: "text-ok" }, upgraded: { icon: ArrowUpCircle, tone: "text-ok" },
  uploaded: { icon: Upload }, synced: { icon: RefreshCw }, translated: { icon: Wand2, tone: "text-ok" }, extracted: { icon: PackageOpen },
  deleted: { icon: FileX2, tone: "text-warn" },
};
const AXIS = { fontSize: 11, fill: "var(--faint)" };
const TIP = { background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12, color: "var(--fg)" };
type Timeframe = "week" | "month" | "trimester" | "year";

export function SubtitleHistoryTab({ app }: { app: Integration }) {
  const [kind, setKind] = useState<Kind>("episodes");
  const [start, setStart] = useState(0);
  const q = useApp<SubHistoryPage>(app.id, `subtitle-history?kind=${kind}&start=${start}&length=${PAGE}`, { refetchMs: 60_000 });
  return (
    <div className="space-y-4">
      <HistoryStats app={app} />
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="History type" value={kind} onChange={(k) => { setKind(k); setStart(0); }} options={KIND_OPTS({})} />
        {q.data && <span className="text-xs text-faint">{formatNumber(q.data.total)} events</span>}
      </div>
      {q.isLoading ? <Skeleton className="h-80 rounded-2xl" />
        : q.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load history" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !q.data?.items.length ? <EmptyState icon={Captions} title="No subtitle history yet">Downloads, upgrades and translations by Bazarr show up here.</EmptyState>
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label={`Subtitle history for ${kind}`}>
              {q.data.items.map((h, i) => <HistoryRow key={i} h={h} app={app} kind={kind} />)}
            </ul>
          </Card>
        )}
      {q.data && <Pager start={start} total={q.data.total} onChange={setStart} />}
    </div>
  );
}

function HistoryRow({ h, app, kind }: { h: SubHistoryItem; app: Integration; kind: Kind }) {
  const a = ACTION_ICON[h.action] ?? { icon: Captions };
  const Icon = a.icon;
  return (
    <li className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
      <Icon className={cn("size-4 shrink-0", a.tone ?? "text-muted")} aria-hidden />
      <span className="w-36 shrink-0 text-xs font-medium text-muted">{h.action_label}</span>
      <div className="min-w-0 flex-1">
        <a href={bazarrLink(app, { kind: kind === "movies" ? "movie" : "episode", id: h.id, series_id: h.series_id })} target="_blank" rel="noreferrer" className="block truncate font-medium hover:underline">
          {h.title}{h.episode ? ` · ${h.episode}` : ""}
        </a>
        {h.description && <p className="truncate text-xs text-faint" title={h.description}>{h.description}</p>}
      </div>
      {h.language && <Pill tone="info"><Languages className="size-3" />{langLabel(h.language)}</Pill>}
      {h.provider && <span className="text-xs text-muted">{h.provider}</span>}
      {h.score && <span className="text-xs tabular text-faint" title="Match score">{h.score}</span>}
      {h.blacklisted && <Pill tone="warn">Blacklisted</Pill>}
      <span className="w-20 shrink-0 text-end text-xs text-faint" title={h.ts ? new Date(h.ts).toLocaleString() : undefined}>{timeAgo(h.ts)}</span>
    </li>
  );
}

function HistoryStats({ app }: { app: Integration }) {
  const [tf, setTf] = useState<Timeframe>("month");
  const [view, setView] = useState<"chart" | "table">("chart");
  const q = useApp<SubStats>(app.id, `subtitle-stats?timeframe=${tf}`, { refetchMs: 300_000 });
  const data = (q.data?.days ?? []).map((d) => ({ ...d, label: new Date(`${d.date}T00:00:00`).toLocaleDateString([], { month: "short", day: "numeric" }) }));
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="me-auto text-sm font-semibold">Subtitles downloaded</h2>
        <Segmented label="Time frame" value={tf} onChange={setTf} options={[
          { value: "week", label: "Week" }, { value: "month", label: "Month" }, { value: "trimester", label: "3 months" }, { value: "year", label: "Year" }]} />
        <Segmented label="View" value={view} onChange={setView} options={[
          { value: "chart", label: <><BarChart3 className="size-4" />Chart</> }, { value: "table", label: <><Table2 className="size-4" />Table</> }]} />
      </div>
      {q.isLoading ? <Skeleton className="mt-4 h-48 rounded-xl" />
        : q.isError ? <p className="mt-4 text-sm text-err">{appErr(q.error)}</p>
        : (
          <>
            <div className="mt-4"><StatGrid cols={2}>
              <Stat label="Episodes" value={formatNumber(q.data!.total_episodes)} />
              <Stat label="Movies" value={formatNumber(q.data!.total_movies)} />
            </StatGrid></div>
            {!data.length ? <p className="mt-4 text-sm text-faint">Nothing downloaded in this period.</p>
              : view === "chart" ? (
                <>
                  <div className="mt-3 flex gap-3 text-xs text-muted">
                    <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: "var(--viz-1)" }} />Episodes</span>
                    <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: "var(--viz-2)" }} />Movies</span>
                  </div>
                  <div className="mt-2 h-48">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap="24%">
                        <CartesianGrid vertical={false} stroke="var(--border)" />
                        <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                        <YAxis width={36} tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                        <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP} formatter={(v, n) => [formatNumber(Number(v)), n === "episodes" ? "Episodes" : "Movies"]} />
                        <Bar dataKey="episodes" stackId="s" fill="var(--viz-1)" stroke="var(--card)" strokeWidth={2} maxBarSize={24} isAnimationActive={false} />
                        <Bar dataKey="movies" stackId="s" fill="var(--viz-2)" stroke="var(--card)" strokeWidth={2} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </>
              ) : (
                <div className="mt-3 max-h-64 overflow-auto scrollbar-thin">
                  <table className="w-full text-sm">
                    <thead className="sticky top-0 bg-elevated text-xs text-faint"><tr className="border-b border-border">
                      <th className="py-2 text-start font-medium">Day</th><th className="py-2 text-end font-medium">Episodes</th><th className="py-2 text-end font-medium">Movies</th>
                    </tr></thead>
                    <tbody>{data.map((d) => <tr key={d.date} className="border-b border-border last:border-0"><td className="py-1.5">{d.label}</td><td className="py-1.5 text-end tabular">{d.episodes}</td><td className="py-1.5 text-end tabular">{d.movies}</td></tr>)}</tbody>
                  </table>
                </div>
              )}
          </>
        )}
    </Card>
  );
}
