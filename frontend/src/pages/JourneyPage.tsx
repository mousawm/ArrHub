import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowLeft, ChevronDown, Clapperboard, ExternalLink, GitCommitHorizontal, ImageOff, Plus, RefreshCw, Route, Search, TriangleAlert, Tv } from "lucide-react";
import { parseRef, timelineHref, useSearch, useTimeline, type MediaRef } from "@/lib/crossapp";
import {
  STAGES, cardSteps, currentStage, inLibrary, journeyHref, journeyStages, journeySummary, shownSteps, stageHint, useJourneyLibrary, useJourneys, whereLabel,
  type AppNames, type JourneyGroup, type JourneyItem, type LibraryTitle,
} from "@/lib/journey";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { appErr } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { DownloadFiles } from "@/components/DownloadFiles";
import { AppErrors, Reasons } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";
import { LibraryView } from "./journey/Library";
import { HOLDABLE, MenuWindows, PosterMenu, usePosterMenu } from "./journey/PosterMenu";
import { LibraryContents } from "./journey/Contents";
import { DeleteTitle } from "./journey/DeleteTitle";
import { SearchMissing } from "./journey/SearchMissing";
import { StepActions } from "./journey/StepActions";
import { STAGE_ICON, STATE, TABS, tabOf, type JourneyTab } from "./journey/shared";

/** Home → Media journey: every movie and show, what each has and misses, and where titles are on their way. */
export function JourneyPage() {
  const [params, setParams] = useSearchParams();
  const ref = parseRef(params);
  const tab = tabOf(params.get("tab"));
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end gap-4">
        <div className="min-w-0 flex-1 basis-full lg:basis-0">
          <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-faint"><Route className="size-3.5" /> Home</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">Media journey</h1>
          {!ref && <p className="mt-1 text-sm text-muted">Every movie and show you have: what's on disk, what's missing, and where each title is on its way to your media server.</p>}
        </div>
        {!ref && <SearchMissing />}
        <TitleSearch />
      </header>
      {ref ? <TitleJourney r={ref} from={params.get("from")} /> : (
        <>
          <JourneyTabs tab={tab} onChange={(t) => setParams(t === "way" ? {} : { tab: t }, { replace: true })} />
          <div role="tabpanel" id={`journey-${tab}`} aria-labelledby={`journey-tab-${tab}`}>
            <MenuWindows key={tab}>{tab === "way" ? <Overview /> : <LibraryView kind={tab === "movies" ? "movie" : "series"} />}</MenuWindows>
          </div>
        </>
      )}
    </div>
  );
}

function JourneyTabs({ tab, onChange }: { tab: JourneyTab; onChange: (t: JourneyTab) => void }) {
  // the board and both libraries load with the page, so each tab shows its count before it's opened (and opens instantly)
  const movies = useJourneyLibrary("movie").data;
  const shows = useJourneyLibrary("series").data;
  const board = useJourneys().data;
  const count: Partial<Record<JourneyTab, number>> = { way: board?.items.filter((i) => i.group !== "finished").length, movies: movies?.items.length, shows: shows?.items.length };
  const move = (e: React.KeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    const next = TABS[(i + d + TABS.length) % TABS.length].key;
    onChange(next);
    requestAnimationFrame(() => document.getElementById(`journey-tab-${next}`)?.focus());
  };
  return (
    <div role="tablist" aria-label="Media journey" className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border scrollbar-thin">
      {TABS.map((t, i) => {
        const Icon = t.key === "movies" ? Clapperboard : t.key === "shows" ? Tv : Route;
        const on = t.key === tab;
        return (
          <button key={t.key} id={`journey-tab-${t.key}`} type="button" role="tab" aria-selected={on} aria-controls={`journey-${t.key}`} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)} onKeyDown={(e) => move(e, i)}
            className={cn("relative flex items-center gap-1.5 whitespace-nowrap px-3 pb-2.5 pt-1 text-sm transition-colors", on ? "text-fg" : "text-muted hover:text-fg")}>
            <Icon className="size-4" />{t.label}{count[t.key] != null && <span className="tabular text-xs text-faint">{count[t.key]}</span>}
            {on && <motion.span layoutId="journey-tab" className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-fg" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
          </button>
        );
      })}
    </div>
  );
}

function TitleSearch() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const s = useSearch(q);
  const navigate = useNavigate();
  const seen = new Set<string>();
  const hits = (s.data?.groups ?? []).flatMap((g) => g.items.map((i) => ({ ...i, app: g.app })))
    .filter((i) => {
      const href = i.timeline ? journeyHref(i.timeline) : null;
      if (!href || seen.has(href)) return false;
      seen.add(href);
      return true;
    }).slice(0, 8);
  return (
    <div className="relative w-full sm:w-80">
      <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
      <Input value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        placeholder="Find a movie or show" aria-label="Find a movie or show" className="ps-9" role="combobox" aria-expanded={open && q.trim().length >= 2} aria-controls="journey-results" />
      {open && q.trim().length >= 2 && (
        <ul id="journey-results" role="listbox" className="absolute inset-x-0 top-full z-20 mt-1 max-h-80 overflow-y-auto rounded-xl border border-border-strong bg-elevated p-1 shadow-xl scrollbar-thin">
          {s.isFetching && !hits.length && <li className="px-3 py-2 text-sm text-muted">Searching…</li>}
          {!s.isFetching && !hits.length && <li className="px-3 py-2 text-sm text-muted">Nothing found in your apps.</li>}
          {hits.map((i) => (
            <li key={journeyHref(i.timeline!)} role="option" aria-selected={false}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setOpen(false); setQ(""); navigate(journeyHref(i.timeline!)!); }}
                className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-start text-sm hover:bg-fg/[0.06]">
                <span className="aspect-[2/3] w-7 shrink-0 overflow-hidden rounded bg-bg-subtle">{i.image && <img src={i.image} alt="" className="h-full w-full object-cover" />}</span>
                <span className="min-w-0 flex-1"><span className="block truncate font-medium">{i.title}</span><span className="block truncate text-xs text-muted">{i.subtitle}</span></span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---- the board: what needs attention, what's on its way, what arrived -------------------------------------
const GROUPS: { key: JourneyGroup; title: string }[] = [
  { key: "attention", title: "Needs attention" }, { key: "moving", title: "On their way" }, { key: "finished", title: "Recently finished" },
];
const FINISHED_FIRST = 6;

function Overview() {
  const integrations = useIntegrations().data ?? [];
  const q = useJourneys();
  const movies = useJourneyLibrary("movie").data, shows = useJourneyLibrary("series").data; // what each title's menu can do depends on what it has
  const [params, setParams] = useSearchParams();
  const [allFinished, setAllFinished] = useState(false);
  const items = q.data?.items ?? [];
  const counts = Object.fromEntries((q.data?.stages ?? []).map((s) => [s.key, items.filter((i) => i.stage === s.key).length]));
  const stage = counts[params.get("stage") ?? ""] ? params.get("stage")! : ""; // a step that emptied since falls back to everything
  const setStage = (v: string) => setParams((p) => { if (v) p.set("stage", v); else p.delete("stage"); return p; }, { replace: true });
  const shown = stage ? items.filter((i) => i.stage === stage) : items;
  const quiet = q.isSuccess && !items.some((i) => i.group !== "finished");
  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <div role="group" aria-label="Show only" className="flex flex-1 flex-wrap gap-1.5">
            {items.length > 0 && <Chip on={!stage} onClick={() => setStage("")}>All <span className="tabular text-faint">{items.length}</span></Chip>}
            {(q.data?.stages ?? []).map((s) => counts[s.key] ? <Chip key={s.key} on={stage === s.key} onClick={() => setStage(s.key)}>{s.label} <span className="tabular text-faint">{counts[s.key]}</span></Chip> : null)}
          </div>
          <Button size="sm" variant="ghost" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh"><RefreshCw className={cn(q.isFetching && "animate-spin")} /></Button>
        </div>
        <AppErrors errors={q.data?.errors} what="some titles may be missing." />
      </div>
      {q.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-36 rounded-2xl" />)}</div>
      ) : q.isError ? (
        <EmptyState icon={TriangleAlert} title="Couldn't load journeys" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>
      ) : (
        <>
          {quiet && (
            <EmptyState icon={Route} title="Nothing on its way right now">
              Titles show up here when they're requested, grabbed or downloading. Browse Movies or Shows to see everything in your library.
            </EmptyState>
          )}
          {GROUPS.map((g) => {
            const list = shown.filter((i) => i.group === g.key);
            if (!list.length) return null;
            const cards = g.key === "finished" && !allFinished ? list.slice(0, FINISHED_FIRST) : list;
            return (
              <section key={g.key} aria-labelledby={`journey-group-${g.key}`} className="space-y-3">
                <h2 id={`journey-group-${g.key}`} className="flex items-center gap-2 text-base font-semibold">
                  {g.key === "attention" && <TriangleAlert className="size-4 text-err" />}{g.title}
                  <span className="text-sm font-normal text-faint tabular">{list.length}{g.key === "finished" ? ` · last ${q.data!.days} days` : ""}</span>
                </h2>
                <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label={g.title}>
                  {cards.map((i, n) => <JourneyCard key={i.key} i={i} t={inLibrary(i.type === "movie" ? movies : shows, i.ref)} stages={q.data!.stages} index={n} />)}
                </ul>
                {list.length > cards.length && (
                  <div className="flex justify-center"><Button variant="secondary" size="sm" onClick={() => setAllFinished(true)}>Show more ({list.length - cards.length} left)</Button></div>
                )}
              </section>
            );
          })}
        </>
      )}
      <HowItWorks integrations={integrations} startOpen={quiet && !items.length} />
    </div>
  );
}

/** The route every title takes and which of your apps does each step; folded away once there are titles to look at. */
function HowItWorks({ integrations, startOpen }: { integrations: Integration[]; startOpen: boolean }) {
  const meta = useConnectorMap();
  const [choice, setChoice] = useState<boolean | null>(null);
  const open = choice ?? startOpen;
  const enabled = integrations.filter((i) => i.enabled);
  const without = STAGES.filter((s) => !enabled.some((i) => s.apps.includes(i.type))).length;
  return (
    <Card className="p-5">
      <button type="button" className="flex w-full items-center justify-between gap-3 text-start text-sm font-semibold" onClick={() => setChoice(!open)} aria-expanded={open}>
        How a title travels through your stack
        <span className="flex shrink-0 items-center gap-1 text-xs font-normal text-muted">{without > 0 && `${without} step${without === 1 ? "" : "s"} without an app`}<ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} /></span>
      </button>
      {open && (
        <>
          <p className="mt-1 text-sm text-muted">Each step is handled by one of your apps. Steps without an app are skipped.</p>
          <ol className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-label="Journey steps">
            {STAGES.map((s, n) => {
              const apps = enabled.filter((i) => s.apps.includes(i.type));
              const Icon = STAGE_ICON[s.key];
              const missing = apps.length === 0;
              return (
                <li key={s.key} className={cn("relative rounded-xl border p-3", missing ? "border-dashed border-border bg-transparent" : "border-border bg-bg-subtle/40")}>
                  <div className="flex items-center gap-2">
                    <span className="grid size-6 place-items-center rounded-full bg-fg/[0.06] text-[11px] font-semibold tabular text-muted">{n + 1}</span>
                    <Icon className={cn("size-4", missing ? "text-faint" : "text-fg")} />
                    <span className={cn("text-sm font-medium", missing && "text-muted")}>{s.label}</span>
                  </div>
                  <p className="mt-1.5 text-xs text-muted">{s.what}</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {apps.map((a) => (
                      <Link key={a.id} to={`/app/${a.id}`} className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-1.5 py-0.5 text-xs hover:border-border-strong">
                        <AppIcon icon={meta[a.type]?.icon ?? ""} accent={a.accent} size="xs" />{a.name}
                      </Link>
                    ))}
                    {missing && (
                      <Link to={`/settings/integrations?add=${s.apps[0]}`} className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg"><Plus className="size-3" />
                        Add {s.apps.map((t) => meta[t]?.name ?? t).filter((v, i, a) => a.indexOf(v) === i).join(" or ")}</Link>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </Card>
  );
}

function JourneyCard({ i, t, stages, index }: { i: JourneyItem; t: LibraryTitle | undefined; stages: { key: string; label: string }[]; index: number }) {
  const menu = usePosterMenu();
  const st = STATE[i.state];
  const href = journeyHref(i.ref);
  const { search } = useLocation();
  const steps = cardSteps(i, stages);
  const filled = i.state === "active" && !i.importing ? i.progress : null; // the step it's at fills up as it downloads
  const body = (
    <>
      <div className="aspect-[2/3] w-16 shrink-0 overflow-hidden rounded-lg border border-border bg-bg-subtle">
        {i.image ? <img src={i.image} alt="" loading="lazy" className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint">{i.type === "series" ? <Tv className="size-4" /> : <Clapperboard className="size-4" />}</div>}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate pe-7 font-medium">{i.title ?? "Unknown title"}{i.year ? <span className="font-normal text-faint"> ({i.year})</span> : null}</p>
        <p className={cn("mt-0.5 flex items-center gap-1 text-xs font-medium", st.text)}>
          <st.icon className={cn("size-3.5 shrink-0", i.state === "active" && "animate-spin [animation-duration:2.5s]")} />
          <span className="min-w-0 truncate">{whereLabel(i)}</span>
        </p>
        {i.detail && <p className={cn("mt-1 break-words text-xs text-muted", i.group !== "attention" && i.state !== "failed" && "line-clamp-2")}>{i.detail}</p>}
        <div className="mt-2 flex items-center gap-2">
          <ol className="flex flex-1 items-center gap-1" aria-label={`Reached ${steps.filter((s) => s.at !== "todo").length} of ${steps.length} ${i.upgrade ? "upgrade steps" : "steps"}`}>
            {steps.map((s) => (
              <li key={s.key} title={s.label} className={cn("h-1.5 flex-1 overflow-hidden rounded-full", s.at === "now" ? (i.state === "failed" ? "bg-err" : i.state === "done" ? "bg-ok" : i.state === "waiting" ? "bg-amber-500" : filled != null ? "bg-sky-500/25" : "bg-sky-500")
                : s.at === "done" ? "bg-ok/60" : "bg-fg/10")}>
                {s.at === "now" && filled != null && <span className="block h-full rounded-full bg-sky-500" style={{ width: `${Math.max(4, Math.min(100, filled))}%` }} />}
              </li>
            ))}
          </ol>
          {i.ts && <time dateTime={i.ts} className="shrink-0 text-[11px] text-faint tabular">{timeAgo(i.ts)}</time>}
        </div>
      </div>
    </>
  );
  return (
    <motion.li className={cn("relative", HOLDABLE)} {...(href ? menu.on : {})} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index * 0.03, 0.3) }}>
      {href ? <Link to={href} state={{ back: search }} className="flex h-full gap-3 rounded-2xl border border-border bg-card p-3 transition-colors hover:border-border-strong">{body}</Link>
        : <div className="flex h-full gap-3 rounded-2xl border border-border bg-card p-3">{body}</div>}
      {href && <PosterMenu kind={i.type} r={i.ref} title={i.title ?? "Unknown title"} year={i.year} t={t} way={i.group === "finished" ? null : i} open={menu.open} onOpenChange={menu.setOpen}
        className="absolute end-1.5 top-1.5 grid size-8 place-items-center rounded-lg text-muted outline-none transition-colors hover:bg-fg/[0.07] hover:text-fg focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-fg/[0.07]" />}
    </motion.li>
  );
}

// ---- one title -------------------------------------------------------------------------------------------
function TitleJourney({ r, from }: { r: MediaRef; from: string | null }) {
  const q = useTimeline(r);
  const meta = useConnectorMap();
  const integrations = useIntegrations().data ?? [];
  const [sel, setSel] = useState<number | null>(null);
  const t = q.data;
  const stages = useMemo(() => (t ? journeyStages(t, r.type) : []), [t, r.type]);
  const now = currentStage(stages);
  const back = (useLocation().state as { back?: string } | null)?.back; // the list as it was left, filters included
  const list = back != null ? `/journey${back}` : from === "movies" || from === "shows" ? `/journey?tab=${from}` : "/journey";
  const navigate = useNavigate();
  const rail = useRef<HTMLOListElement>(null);
  useEffect(() => { // on a phone the steps scroll sideways: start at the one that matters
    const at = rail.current?.children[now] as HTMLElement | undefined, box = rail.current?.parentElement;
    if (at && box) box.scrollLeft += at.getBoundingClientRect().left - box.getBoundingClientRect().left - (box.clientWidth - at.offsetWidth) / 2;
  }, [now, stages.length]);
  useEffect(() => setSel(null), [r.tmdb, r.tvdb, r.imdb, r.title]);
  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-64 rounded-2xl" /></div>;
  if (q.isError || !t) return <EmptyState icon={TriangleAlert} title="Couldn't follow this title" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const title = t.meta.title ?? r.title ?? "Unknown title";
  const names = appNames(integrations, t.apps_considered, r.type);
  const open = sel ?? now;
  const s = stages[open];
  const shown = s ? shownSteps(s.steps) : [];
  const alone = shown.length === 1; // then the heading above has said its name and state
  const accent = (id: number) => integrations.find((i) => i.id === id)?.accent ?? "";
  const summary = stages.length ? journeySummary(stages, r.type === "series" ? t.meta.arr_items?.[0]?.missing ?? 0 : 0) : null;
  // a problem that says what to do about itself doesn't need the general advice as well
  const hint = s && !((s.state === "failed" || (s.key === "download" && s.state === "waiting")) && s.steps.some((x) => x.state === s.state && x.reasons?.some((w) => w.fix))) ? stageHint(s, names) : "";
  return (
    <div className="space-y-5">
      <Link to={list} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4 rtl:rotate-180" /> {from === "movies" ? "All movies" : from === "shows" ? "All shows" : "All journeys"}
      </Link>
      <Card className="flex flex-wrap gap-4 p-4 sm:flex-nowrap sm:gap-5 sm:p-5">
        <div className="aspect-[2/3] w-16 shrink-0 self-start overflow-hidden rounded-xl border border-border bg-bg-subtle sm:w-24">
          {t.meta.poster ? <img src={t.meta.poster} alt="" className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint"><ImageOff className="size-5" /></div>}
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-medium uppercase tracking-wider text-faint">{t.meta.type === "series" ? "Series" : "Movie"}</p>
          <h2 className="mt-0.5 text-xl font-semibold tracking-tight">{title}{t.meta.year ? <span className="font-normal text-faint"> ({t.meta.year})</span> : null}</h2>
          {t.meta.overview && <p className="mt-1.5 line-clamp-2 text-sm text-muted">{t.meta.overview}</p>}
          {summary && <p className="mt-2 text-sm"><span className="font-medium">{summary.lead}</span>{summary.rest && <span className="text-muted"> · {summary.rest}</span>}</p>}
        </div>
        <div className="flex w-full flex-row-reverse items-center justify-between gap-2 sm:w-auto sm:flex-col sm:items-end sm:justify-start">
          <Button variant="ghost" size="sm" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh"><RefreshCw className={cn(q.isFetching && "animate-spin")} /></Button>
          <div className="flex flex-wrap gap-2 sm:flex-col sm:items-end">
            {timelineHref(r) && <Button variant="secondary" size="sm" asChild><Link to={timelineHref(r)!}><GitCommitHorizontal /> Full timeline</Link></Button>}
            <DeleteTitle r={{ ...t.ref, type: r.type }} title={title} onDeleted={() => navigate(list)} />
          </div>
        </div>
      </Card>

      <AppErrors errors={t.errors} what="some steps may be missing." />

      {stages.length === 0 ? (
        <EmptyState icon={Route} title="No apps to follow it through">Add Sonarr or Radarr (and optionally Seerr, a download client, Bazarr and a media server) to see the journey.</EmptyState>
      ) : (
        <>
          <Card className="overflow-x-auto p-5 scrollbar-thin">
            <ol ref={rail} className="flex min-w-max items-start lg:min-w-0" aria-label="Journey">
              {stages.map((x, n) => {
                const st = STATE[x.state];
                const Icon = STAGE_ICON[x.key];
                const isNow = n === now;
                return (
                  <li key={x.key} className={cn("flex items-start", n < stages.length - 1 && "lg:flex-1")}>
                    <button type="button" onClick={() => setSel(n)} aria-current={isNow ? "step" : undefined} aria-pressed={open === n}
                      className={cn("group flex w-24 shrink-0 flex-col items-center gap-1.5 rounded-xl px-1 py-1 text-center transition-colors", open === n && "bg-fg/[0.05]")}>
                      <span className={cn("relative grid size-11 place-items-center rounded-full border-2 transition-transform group-hover:scale-105", st.ring, isNow && x.state !== "done" && (x.state === "failed" ? "ring-4 ring-err/20" : "ring-4 ring-sky-500/20"))}>
                        <Icon className={cn("size-5", st.text)} />
                        <st.icon aria-hidden className={cn("absolute -bottom-1 -end-1 size-4 rounded-full bg-card", st.text, x.state === "active" && "animate-spin [animation-duration:2.5s]")} />
                      </span>
                      <span className={cn("text-xs font-medium leading-tight", x.state === "pending" && "text-muted")}>{x.label}</span>
                      <span className={cn("text-[11px]", st.text)}>{isNow && x.state !== "done" ? "Now · " : ""}{x.optional ? "Optional" : st.label}</span>
                    </button>
                    {n < stages.length - 1 && <span aria-hidden className={cn("mt-[22px] h-0.5 w-6 min-w-3 shrink rounded-full lg:w-auto lg:flex-1", x.state === "done" ? STATE.done.line : "bg-border")} />}
                  </li>
                );
              })}
            </ol>
          </Card>

          {s && (
            <motion.div key={s.key} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
              <Card className="p-5">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold">{s.label}</h3>
                  <Pill tone={s.state === "done" ? "ok" : s.state === "failed" ? "err" : s.state === "active" ? "info" : s.state === "waiting" || s.state === "unknown" ? "warn" : "muted"}>{s.optional ? "Optional" : STATE[s.state].label}</Pill>
                  {open === now && s.state !== "done" && <Pill tone="info">You are here</Pill>}
                </div>
                <p className="mt-1 text-sm text-muted">{hint && s.state === "failed" && <span className="font-medium text-fg">What to do: </span>}{hint || s.what}</p>
                {shown.length > 0 && (
                  <ul className="mt-4 space-y-3">
                    {shown.map((x, k) => {
                      const named = !(alone && x.title === s.label), stated = !(alone && x.state === s.state && !s.optional);
                      return (
                      <li key={k} className="rounded-xl border border-border/70 p-3 text-sm">
                        {(named || stated || x.ts) && <div className="flex flex-wrap items-baseline gap-x-2">
                          {named && <span className="font-medium">{x.title}</span>}
                          {stated && <span className={cn("text-xs", STATE[x.state].text)}>{STATE[x.state].label}</span>}
                          {x.ts && <time dateTime={x.ts} title={new Date(x.ts).toLocaleString()} className="ms-auto text-xs text-faint tabular">{timeAgo(x.ts)}</time>}
                        </div>}
                        {x.detail && <p className="mt-0.5 break-words text-muted">{x.detail}</p>}
                        <Reasons reasons={x.reasons} app={x.app?.name} tone={x.state === "failed" ? "err" : "warn"} className="mt-1.5 text-[13px]" />
                        {x.progress != null && x.state === "active" && !x.importing && <Bar value={x.progress} accent="#0ea5e9" label={`${x.title} progress`} className="mt-2" />}
                        <DownloadFiles step={x} />
                        {(x.app || (x.external && x.key === "available")) && (
                          <div className="mt-2.5 flex flex-wrap items-center gap-3 text-xs">
                            {[x.app, x.via?.app].map((a) => a && <span key={a.id} className="inline-flex items-center gap-1.5 text-faint"><AppIcon icon={meta[a.type]?.icon ?? ""} accent={accent(a.id)} size="xs" />{a.name}</span>)}
                            {/* the one thing that can't be done here is watching it */}
                            {x.external && x.key === "available" && <a href={x.external} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-muted hover:text-fg"><ExternalLink className="size-3" />Watch in {x.app?.name ?? "the app"}</a>}
                          </div>
                        )}
                        <StepActions step={x} steps={s.steps} app={integrations.find((i) => i.id === x.app?.id)} client={integrations.find((i) => i.id === x.via?.app?.id)} title={title} year={t.meta.year} />
                      </li>
                      );
                    })}
                  </ul>
                )}
                <div className="mt-4 flex flex-wrap gap-2">
                  {open > 0 && <Button size="sm" variant="ghost" onClick={() => setSel(open - 1)}><ArrowLeft className="rtl:rotate-180" /> {stages[open - 1].label}</Button>}
                  {open < stages.length - 1 && <Button size="sm" variant="ghost" className="ms-auto" onClick={() => setSel(open + 1)}>{stages[open + 1].label} <ArrowLeft className="rotate-180 rtl:rotate-0" /></Button>}
                </div>
              </Card>
            </motion.div>
          )}
        </>
      )}

      <LibraryContents t={t} kind={r.type} />
    </div>
  );
}

function appNames(integrations: Integration[], considered: string[], kind: "movie" | "series"): AppNames {
  const pick = (types: string[], fallback: string) => {
    const hits = integrations.filter((i) => i.enabled && types.includes(i.type) && considered.includes(i.type)).map((i) => i.name);
    return hits.length ? hits.slice(0, 2).join(" / ") : fallback;
  };
  return {
    arr: pick([kind === "movie" ? "radarr" : "sonarr"], kind === "movie" ? "Radarr" : "Sonarr"),
    seerr: pick(["seerr"], "Seerr"), client: pick(["qbittorrent", "sabnzbd"], "the download client"),
    bazarr: pick(["bazarr"], "Bazarr"), lingarr: pick(["lingarr"], "Lingarr"), media: pick(["jellyfin", "plex"], "the media server"),
  };
}
