import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  AlertOctagon, AlertTriangle, BarChart3, Ban, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, CircleDashed, Clapperboard, Eraser,
  ListX, Loader2, Pause, Play, PlayCircle, RotateCcw, Search, Table2, Trash2, Tv, Wand2, XCircle,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import {
  isActive, JOB_STATUS, useLiveLogs, type JobDetail, type JobPage, type JobStatus, type LingarrMedia, type LingarrStats, type MediaPage,
  type TranslateTarget, type TranslationJob,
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
import { TranslateDialog } from "@/components/TranslateDialog";
import { LogLine } from "../arr/StatusTab";
import { cn, formatNumber, timeAgo } from "@/lib/utils";

const STATUS_ICON: Record<JobStatus, LucideIcon> = {
  pending: CircleDashed, in_progress: Loader2, completed: CheckCircle2, failed: XCircle, cancelled: Ban, interrupted: AlertTriangle,
};

export function JobStatusPill({ s }: { s: JobStatus }) {
  const Icon = STATUS_ICON[s] ?? CircleDashed;
  const m = JOB_STATUS[s] ?? { label: s, tone: "muted" as const };
  return <Pill tone={m.tone}><Icon className={cn("size-3", s === "in_progress" && "animate-spin")} />{m.label}</Pill>;
}

function useDebounced<T>(v: T, ms = 300) {
  const [d, setD] = useState(v);
  useEffect(() => { const t = window.setTimeout(() => setD(v), ms); return () => window.clearTimeout(t); }, [v, ms]);
  return d;
}

// ---- Jobs ---------------------------------------------------------------------------
type JobFilter = "all" | "active" | "completed" | "problems" | "cancelled";
const FILTERS: { id: JobFilter; label: string; match: (s: JobStatus) => boolean }[] = [
  { id: "all", label: "All", match: () => true },
  { id: "active", label: "Active", match: isActive },
  { id: "completed", label: "Completed", match: (s) => s === "completed" },
  { id: "problems", label: "Failed", match: (s) => s === "failed" || s === "interrupted" },
  { id: "cancelled", label: "Cancelled", match: (s) => s === "cancelled" },
];
type JobAction = "cancel" | "remove" | "retry" | "resume";
const ACTION_COPY: Record<JobAction, { label: string; icon: LucideIcon; done: string }> = {
  cancel: { label: "Cancel", icon: Ban, done: "Translation cancelled" },
  remove: { label: "Remove", icon: Trash2, done: "Removed from Lingarr's list" },
  retry: { label: "Retry", icon: RotateCcw, done: "Translation queued again" },
  resume: { label: "Resume", icon: PlayCircle, done: "Translation resumed" },
};

export function TranslationJobsTab({ app }: { app: Integration }) {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState<JobFilter>("all");
  const [open, setOpen] = useState<number | null>(params.get("id") ? Number(params.get("id")) : null);
  const [confirm, setConfirm] = useState<{ job: TranslationJob; action: "cancel" | "remove" } | null>(null);
  const q2 = useDebounced(search);
  const ro = isReadOnly(app);
  const qc = useQueryClient();
  const base = `jobs?page=${page}&page_size=50${q2 ? `&search=${encodeURIComponent(q2)}` : ""}`;
  const peek = useApp<JobPage>(app.id, base, { refetchMs: 30_000 });
  const anyActive = (peek.data?.items ?? []).some((j) => isActive(j.status));
  useApp<JobPage>(app.id, base, { refetchMs: anyActive ? 4000 : 30_000, enabled: anyActive });
  useEffect(() => { setPage(1); }, [q2]);

  const act = useMutation({
    mutationFn: ({ job, action }: { job: TranslationJob; action: JobAction }) => api<{ message: string }>(`/api/apps/${app.id}/jobs/${job.id}/${action}`, { method: "POST" }),
    onSuccess: (_r, { job, action }) => {
      toast.success(ACTION_COPY[action].done, { description: job.title });
      setConfirm(null);
      qc.invalidateQueries({ queryKey: ["app", app.id] });
      qc.invalidateQueries({ queryKey: ["timeline"] });
    },
    onError: (e, { action }) => toast.error(`Couldn't ${ACTION_COPY[action].label.toLowerCase()} the translation`, { description: appErr(e) }),
  });

  const all = peek.data?.items ?? [];
  const f = FILTERS.find((x) => x.id === filter)!;
  const items = all.filter((j) => f.match(j.status));
  const total = peek.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 50));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Filter translations" className="flex flex-wrap gap-1.5">
          {FILTERS.map((x) => (
            <button key={x.id} role="tab" aria-selected={filter === x.id} onClick={() => setFilter(x.id)}
              className={cn("rounded-full border px-3 py-1 text-sm", filter === x.id ? "border-fg/30 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
              {x.label} <span className="tabular text-faint">{all.filter((j) => x.match(j.status)).length}</span>
            </button>
          ))}
        </div>
        <div className="relative ms-auto min-w-56">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => { setSearch(e.target.value); if (params.get("q")) { params.delete("q"); setParams(params, { replace: true }); } }}
            placeholder="Search titles" aria-label="Search translations" className="ps-9" />
        </div>
      </div>
      {total > 50 && <p className="text-xs text-faint">Filters count the {all.length} translations on this page.</p>}

      {peek.isLoading ? <Skeleton className="h-80 rounded-2xl" />
        : peek.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load translations" action={<Button onClick={() => peek.refetch()}>Retry</Button>}>{appErr(peek.error)}</EmptyState>
        : !all.length ? <EmptyState icon={Wand2} title={q2 ? `No translations match "${q2}"` : "No translations yet"}>Start one from the Library tab or the Media Timeline.</EmptyState>
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label="Translations">
              {items.map((j) => (
                <JobRow key={j.id} app={app} j={j} ro={ro} open={open === j.id} onToggle={() => setOpen(open === j.id ? null : j.id)}
                  busy={act.isPending && act.variables?.job.id === j.id}
                  onAction={(action) => (action === "cancel" || action === "remove") ? setConfirm({ job: j, action }) : act.mutate({ job: j, action })} />
              ))}
              {!items.length && <li className="px-5 py-6 text-center text-sm text-faint">No {f.label.toLowerCase()} translations on this page.</li>}
            </ul>
          </Card>
        )}
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm text-muted">
          <span className="tabular">Page {page} of {pages}</span>
          <Button size="icon-sm" variant="ghost" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft /></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Next page" disabled={page >= pages} onClick={() => setPage(page + 1)}><ChevronRight /></Button>
        </div>
      )}
      <ConfirmDialog open={!!confirm} onOpenChange={(o) => { if (!o) setConfirm(null); }} busy={act.isPending}
        title={confirm?.action === "cancel" ? "Cancel this translation?" : "Remove this translation from Lingarr?"}
        description={<>{confirm?.job.title} ({confirm?.job.source} → {confirm?.job.target}). {confirm?.action === "remove"
          ? "This removes the entry from Lingarr's list. Subtitle files already written are not deleted."
          : "Lines translated so far are kept, so you can resume it later."}</>}
        diff={confirm ? [{ field: "Status", from: JOB_STATUS[confirm.job.status]?.label, to: confirm.action === "cancel" ? "Cancelled" : "Removed" }] : undefined}
        destructive={confirm?.action === "remove"} confirmLabel={confirm?.action === "cancel" ? "Cancel translation" : "Remove"}
        onConfirm={() => confirm && act.mutate(confirm)} />
    </div>
  );
}

function JobRow({ app, j, ro, open, onToggle, onAction, busy }: {
  app: Integration; j: TranslationJob; ro: boolean; open: boolean; onToggle: () => void; onAction: (a: JobAction) => void; busy: boolean;
}) {
  const actions: JobAction[] = isActive(j.status) ? ["cancel"] : j.status === "completed" ? ["retry", "remove"]
    : j.status === "failed" || j.status === "interrupted" || j.status === "cancelled" ? ["resume", "retry", "remove"] : ["remove"];
  return (
    <li data-job={j.id}>
      <div className="flex flex-wrap items-center gap-3 px-5 py-3">
        <button onClick={onToggle} aria-expanded={open} aria-label={`Details for ${j.title}`} className="rounded-md p-1 text-faint hover:text-fg">
          <ChevronDown className={cn("size-4 transition-transform", !open && "-rotate-90")} />
        </button>
        {j.media_type === "Movie" ? <Clapperboard className="size-4 shrink-0 text-faint" aria-label="Movie" /> : <Tv className="size-4 shrink-0 text-faint" aria-label="Episode" />}
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{j.title}</p>
          <p className="text-xs text-faint"><span className="font-mono uppercase">{j.source ?? "?"} → {j.target ?? "?"}</span> · {j.completed ? `finished ${timeAgo(j.completed)}` : `added ${timeAgo(j.created)}`}</p>
          {j.status === "in_progress" && j.progress != null && (
            <div className="mt-1.5 flex max-w-sm items-center gap-2"><Meter value={j.progress} accent={app.accent} label={`${j.title} progress`} /><span className="text-xs tabular text-muted">{j.progress}%</span></div>
          )}
          <Reasons reasons={j.reasons} app={app.name} brief={!open} className="mt-1" />
        </div>
        <JobStatusPill s={j.status} />
        {!ro && (
          <div className="flex gap-1.5">
            {actions.map((a) => {
              const c = ACTION_COPY[a];
              return <Button key={a} size="sm" variant={a === "remove" ? "ghost" : "secondary"} disabled={busy} onClick={() => onAction(a)} aria-label={`${c.label} ${j.title}`}><c.icon />{c.label}</Button>;
            })}
          </div>
        )}
      </div>
      {open && <JobDetails app={app} id={j.id} />}
    </li>
  );
}

function JobDetails({ app, id }: { app: Integration; id: number }) {
  const q = useApp<JobDetail>(app.id, `jobs/${id}`, { refetchMs: 5000 });
  if (q.isLoading) return <Skeleton className="mx-5 mb-4 h-20 rounded-xl" />;
  if (q.isError || !q.data) return <p className="px-5 pb-4 text-sm text-err">{appErr(q.error)}</p>;
  const d = q.data;
  return (
    <div className="mx-5 mb-4 space-y-3 rounded-xl bg-bg-subtle p-4 text-sm">
      {(d.source_file || d.translated_file) && (
        <dl className="grid gap-1 text-xs">
          {d.source_file && <div className="flex gap-2"><dt className="w-20 shrink-0 text-faint">Source</dt><dd className="break-all font-mono">{d.source_file}</dd></div>}
          {d.translated_file && <div className="flex gap-2"><dt className="w-20 shrink-0 text-faint">Translated</dt><dd className="break-all font-mono">{d.translated_file}</dd></div>}
        </dl>
      )}
      {d.events.length > 0 && (
        <ol className="space-y-1.5" aria-label="Translation events">
          {d.events.map((e, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2 text-xs">
              <JobStatusPill s={e.status} />
              <span className="text-muted">{e.message}</span>
              <span className="ms-auto text-faint">{e.ts ? new Date(e.ts).toLocaleString() : ""}</span>
            </li>
          ))}
        </ol>
      )}
      {d.error && !d.reasons?.length && <p className="text-xs text-err">{d.error}</p>}
      {d.stack && <details><summary className="cursor-pointer text-xs text-faint">Technical details</summary><pre className="mt-2 max-h-48 overflow-auto text-[11px] text-muted scrollbar-thin">{d.stack}</pre></details>}
    </div>
  );
}

// ---- Library (Lingarr media) ----------------------------------------------------------
export function LingarrMediaTab({ app }: { app: Integration }) {
  const [kind, setKind] = useState<"movies" | "shows">("movies");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<TranslateTarget | null>(null);
  const s = useDebounced(search);
  useEffect(() => { setPage(1); }, [s, kind]);
  const q = useApp<MediaPage>(app.id, `media?kind=${kind}&page=${page}&page_size=30${s ? `&search=${encodeURIComponent(s)}` : ""}`, { refetchMs: 120_000 });
  const ro = isReadOnly(app);
  const pages = Math.max(1, Math.ceil((q.data?.total ?? 0) / 30));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Media type" value={kind} onChange={setKind} options={[
          { value: "movies", label: <><Clapperboard className="size-4" />Movies</> }, { value: "shows", label: <><Tv className="size-4" />Shows</> }]} />
        <div className="relative ms-auto min-w-56">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={`Search ${kind}`} aria-label={`Search ${kind}`} className="ps-9" />
        </div>
      </div>
      <p className="text-xs text-faint">Lingarr's own copy of your Radarr and Sonarr libraries. Translate a title on demand; Lingarr picks the source subtitle.</p>
      {q.isLoading ? <Skeleton className="h-80 rounded-2xl" />
        : q.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load Lingarr's library" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !q.data?.items.length ? <EmptyState icon={kind === "movies" ? Clapperboard : Tv} title={s ? `Nothing matches "${s}"` : `No ${kind} in Lingarr yet`}>Lingarr syncs titles from Radarr and Sonarr on a schedule (see Tasks).</EmptyState>
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label={`Lingarr ${kind}`}>
              {q.data.items.map((m) => <MediaRow key={m.id} m={m} ro={ro} onTranslate={() => setTarget({ integrationId: app.id, mediaType: m.media_type, mediaId: m.id, title: m.title })} />)}
            </ul>
          </Card>
        )}
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm text-muted">
          <span className="tabular">Page {page} of {pages}</span>
          <Button size="icon-sm" variant="ghost" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft /></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Next page" disabled={page >= pages} onClick={() => setPage(page + 1)}><ChevronRight /></Button>
        </div>
      )}
      <TranslateDialog target={target} onClose={() => setTarget(null)} />
    </div>
  );
}

function MediaRow({ m, ro, onTranslate }: { m: LingarrMedia; ro: boolean; onTranslate: () => void }) {
  const langs = [...new Set((m.subtitles ?? []).map((s) => s.language).filter(Boolean))];
  return (
    <li className="flex flex-wrap items-center gap-3 px-5 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{m.title}</p>
        <p className="text-xs text-faint">
          {m.media_type === "Movie" ? (langs.length ? `${m.subtitles!.length} subtitle file${m.subtitles!.length === 1 ? "" : "s"}` : "No subtitles found next to the video")
            : `${m.seasons ?? 0} season${m.seasons === 1 ? "" : "s"}${m.episodes ? ` · ${m.episodes} episodes` : ""}`}
        </p>
      </div>
      {langs.length > 0 && <div className="flex flex-wrap gap-1">{langs.map((l) => <Pill key={l} tone="info"><span className="font-mono uppercase">{l}</span></Pill>)}</div>}
      {!m.include && <Pill tone="muted">Excluded from automation</Pill>}
      {!ro && <Button size="sm" onClick={onTranslate} disabled={m.media_type === "Movie" && !langs.length} aria-label={`Translate ${m.title}`}><Wand2 /> Translate…</Button>}
    </li>
  );
}

// ---- Stats ----------------------------------------------------------------------------
const AXIS = { fontSize: 11, fill: "var(--faint)" };
const TIP = { background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12, color: "var(--fg)" };

export function LingarrStatsTab({ app }: { app: Integration }) {
  const [days, setDays] = useState(30);
  const [view, setView] = useState<"chart" | "table">("chart");
  const q = useApp<LingarrStats>(app.id, `translation-stats?days=${days}`, { refetchMs: 300_000 });
  if (q.isLoading) return <Skeleton className="h-96 rounded-2xl" />;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't load statistics" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const s = q.data;
  const daily = s.daily.map((d) => ({ ...d, label: new Date(`${d.date}T00:00:00`).toLocaleDateString([], { month: "short", day: "numeric" }) }));
  const inPeriod = s.daily.reduce((a, d) => a + d.count, 0);
  return (
    <div className="space-y-4">
      <Card className="p-5">
        <StatGrid>
          <Stat label="Files translated" value={formatNumber(s.totals.files ?? 0)} sub={`${formatNumber(inPeriod)} in the last ${days} days`} />
          <Stat label="Lines translated" value={formatNumber(s.totals.lines ?? 0)} />
          <Stat label="Characters translated" value={formatNumber(s.totals.characters ?? 0)} />
          <Stat label="Subtitles known" value={formatNumber(s.totals.subtitles ?? 0)} sub={`${formatNumber(s.totals.movies ?? 0)} movies · ${formatNumber(s.totals.episodes ?? 0)} episodes`} />
        </StatGrid>
      </Card>
      <Card className="p-5">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="me-auto text-sm font-semibold">Translations per day</h2>
          <Segmented label="Time range" value={days} onChange={setDays} options={[7, 30, 90].map((d) => ({ value: d, label: `${d} days` }))} />
          <Segmented label="View" value={view} onChange={setView} options={[
            { value: "chart", label: <><BarChart3 className="size-4" />Chart</> }, { value: "table", label: <><Table2 className="size-4" />Table</> }]} />
        </div>
        {!daily.length ? <p className="mt-4 text-sm text-faint">No translations in this period.</p>
          : view === "chart" ? (
            <div className="mt-4 h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={daily} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap="24%">
                  <CartesianGrid vertical={false} stroke="var(--border)" />
                  <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                  <YAxis width={36} tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
                  <Tooltip cursor={{ fill: "var(--fg)", fillOpacity: 0.05 }} contentStyle={TIP} formatter={(v) => [formatNumber(Number(v)), "Translations"]} />
                  <Bar dataKey="count" fill="var(--viz-1)" radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-3 max-h-64 overflow-auto scrollbar-thin">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-elevated text-xs text-faint"><tr className="border-b border-border"><th className="py-2 text-start font-medium">Day</th><th className="py-2 text-end font-medium">Translations</th></tr></thead>
                <tbody>{daily.map((d) => <tr key={d.date} className="border-b border-border last:border-0"><td className="py-1.5">{d.label}</td><td className="py-1.5 text-end tabular">{d.count}</td></tr>)}</tbody>
              </table>
            </div>
          )}
      </Card>
      <div className="grid gap-4 lg:grid-cols-3">
        <Ranked title="By service" rows={s.by_service} accent={app.accent} />
        <Ranked title="By model" rows={s.by_model} accent={app.accent} />
        <Ranked title="Subtitles by language" rows={s.by_language} accent={app.accent} mono />
      </div>
    </div>
  );
}

function Ranked({ title, rows, accent, mono }: { title: string; rows: { name: string; count: number }[]; accent: string; mono?: boolean }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <Card className="p-5">
      <h3 className="text-sm font-semibold">{title}</h3>
      {!rows.length ? <p className="mt-3 text-sm text-faint">Nothing yet.</p> : (
        <ul className="mt-3 space-y-2.5">
          {rows.slice(0, 8).map((r) => (
            <li key={r.name} className="text-sm">
              <div className="flex justify-between gap-2"><span className={cn("truncate", mono && "font-mono uppercase")}>{r.name}</span><span className="tabular text-muted">{formatNumber(r.count)}</span></div>
              <Meter value={(100 * r.count) / max} accent={accent} label={`${r.name}: ${r.count}`} className="mt-1" />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---- Live logs (D26) -----------------------------------------------------------------
export function LiveLogsTab({ app }: { app: Integration }) {
  const [paused, setPaused] = useState(false);
  const [level, setLevel] = useState<"all" | "warn" | "error">("all");
  const [search, setSearch] = useState("");
  const { lines, state, error, pending, clear, retry } = useLiveLogs(app.id, paused);
  const rows = useMemo(() => lines.filter((l) => (level === "all" || (level === "warn" ? ["warn", "error", "fatal"] : ["error", "fatal"]).includes(l.level))
    && (!search || `${l.message} ${l.logger}`.toLowerCase().includes(search.toLowerCase()))), [lines, level, search]);
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center gap-2">
        <span role="status" aria-live="polite" className="inline-flex items-center gap-2 text-sm">
          {state === "live" ? <><span className="relative flex size-2.5"><span className="absolute inline-flex size-full animate-ping rounded-full bg-ok opacity-60" /><span className="relative inline-flex size-2.5 rounded-full bg-ok" /></span>{paused ? "Paused" : "Live"}</>
            : state === "error" ? <><XCircle className="size-4 text-err" />Stream stopped</>
            : <><Loader2 className="size-4 animate-spin text-muted" />{state === "connecting" ? "Connecting…" : "Reconnecting…"}</>}
        </span>
        <Segmented label="Log level" value={level} onChange={setLevel} options={[{ value: "all", label: "All" }, { value: "warn", label: "Warnings+" }, { value: "error", label: "Errors" }]} />
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter messages" aria-label="Filter log messages" className="h-8 min-w-48 flex-1" />
        <Button size="sm" onClick={() => setPaused(!paused)} aria-pressed={paused}>{paused ? <><Play />Resume{pending ? ` (${pending} new)` : ""}</> : <><Pause />Pause</>}</Button>
        <Button size="sm" variant="ghost" onClick={clear}><Eraser />Clear</Button>
      </div>
      {state === "error" && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-err/30 bg-err/[0.06] px-3 py-2 text-sm">
          <AlertOctagon className="size-4 text-err" />{error}<Button size="sm" className="ms-auto" onClick={retry}><RotateCcw />Reconnect</Button>
        </div>
      )}
      <p className="mt-3 text-xs text-faint">Streamed live from {app.name} through ArrHub. Newest first; keeps the last 1,000 lines.</p>
      {rows.length ? <ul className="mt-2 divide-y divide-border" aria-label="Live log">{rows.map((l, i) => <LogLine key={`${l.time}-${i}-${l.message.slice(0, 20)}`} l={{ ...l, time: l.time ?? "", exception: l.exception ?? "" }} />)}</ul>
        : <div className="mt-6 grid place-items-center py-8 text-sm text-faint"><ListX className="mb-2 size-6" />{lines.length ? "No lines match the filter." : "Waiting for log lines…"}</div>}
    </Card>
  );
}
