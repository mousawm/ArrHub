import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowLeft, Clapperboard, ExternalLink, GitCommitHorizontal, ImageOff, Plus, RefreshCw, Route, Search, TriangleAlert, Tv } from "lucide-react";
import { parseRef, timelineHref, useSearch, useTimeline, type MediaRef } from "@/lib/crossapp";
import { STAGES, currentStage, journeyHref, journeyStages, stageHint, useJourneyLibrary, useJourneys, type AppNames, type JourneyItem } from "@/lib/journey";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { appErr } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { EmptyState } from "@/components/States";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";
import { LibraryView } from "./journey/Library";
import { LibraryContents } from "./journey/Contents";
import { STAGE_ICON, STATE, TABS, tabOf, type JourneyTab } from "./journey/shared";

/** Home → Media journey: every movie and show, what each has and misses, and where titles are on their way. */
export function JourneyPage() {
  const [params, setParams] = useSearchParams();
  const ref = parseRef(params);
  const tab = tabOf(params.get("tab"));
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-faint"><Route className="size-3.5" /> Home</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">Media journey</h1>
          <p className="mt-1 text-sm text-muted">Every movie and show you have: what's on disk, what's missing, and where each title is on its way to your media server.</p>
        </div>
        <TitleSearch />
      </header>
      {ref ? <TitleJourney r={ref} from={params.get("from")} /> : (
        <>
          <JourneyTabs tab={tab} onChange={(t) => setParams(t === "way" ? {} : { tab: t }, { replace: true })} />
          <div role="tabpanel" id={`journey-${tab}`} aria-labelledby={`journey-tab-${tab}`}>
            {tab === "way" ? <Overview /> : <LibraryView key={tab} kind={tab === "movies" ? "movie" : "series"} />}
          </div>
        </>
      )}
    </div>
  );
}

function JourneyTabs({ tab, onChange }: { tab: JourneyTab; onChange: (t: JourneyTab) => void }) {
  // counts appear once a tab's data has been loaded (cached by React Query)
  const movies = useJourneyLibrary("movie", tab === "movies").data;
  const shows = useJourneyLibrary("series", tab === "shows").data;
  const count: Partial<Record<JourneyTab, number>> = { movies: movies?.items.length, shows: shows?.items.length };
  const move = (e: React.KeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    const next = TABS[(i + d + TABS.length) % TABS.length].key;
    onChange(next);
    requestAnimationFrame(() => document.getElementById(`journey-tab-${next}`)?.focus());
  };
  return (
    <div role="tablist" aria-label="Media journey" className="flex gap-1 overflow-x-auto border-b border-border scrollbar-thin">
      {TABS.map((t, i) => {
        const Icon = t.key === "movies" ? Clapperboard : t.key === "shows" ? Tv : Route;
        const on = t.key === tab;
        return (
          <button key={t.key} id={`journey-tab-${t.key}`} type="button" role="tab" aria-selected={on} aria-controls={`journey-${t.key}`} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)} onKeyDown={(e) => move(e, i)}
            className={cn("relative flex items-center gap-1.5 whitespace-nowrap px-3 pb-2.5 pt-1 text-sm transition-colors", on ? "text-fg" : "text-muted hover:text-fg")}>
            <Icon className="size-4" />{t.label}{count[t.key] != null && <span className="tabular text-xs text-faint">{count[t.key]}</span>}
            {on && <motion.span layoutId="journey-tab" className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-fg" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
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

// ---- overview: how the stack works + what's on its way now ------------------------------------------------
function Overview() {
  const integrations = useIntegrations().data ?? [];
  const meta = useConnectorMap();
  const q = useJourneys();
  const [stage, setStage] = useState<string>("");
  const enabled = integrations.filter((i) => i.enabled);
  const items = q.data?.items ?? [];
  const counts = Object.fromEntries((q.data?.stages ?? []).map((s) => [s.key, items.filter((i) => i.stage === s.key).length]));
  const shown = stage ? items.filter((i) => i.stage === stage) : items;
  return (
    <>
      <Card className="p-5">
        <h2 className="text-sm font-semibold">How a title travels through your stack</h2>
        <p className="mt-1 text-sm text-muted">Each step is handled by one of your apps. Steps without an app are skipped.</p>
        <ol className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5" aria-label="Journey steps">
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
      </Card>

      <section aria-labelledby="inflight" className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="inflight" className="me-2 text-sm font-semibold">On their way <span className="font-normal text-faint">· last {q.data?.days ?? 21} days</span></h2>
          <StageChip active={!stage} onClick={() => setStage("")} label="All" count={items.length} />
          {(q.data?.stages ?? []).map((s) => counts[s.key] ? <StageChip key={s.key} active={stage === s.key} onClick={() => setStage(s.key)} label={s.label} count={counts[s.key]} /> : null)}
          <Button size="sm" variant="ghost" className="ms-auto" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh"><RefreshCw className={cn(q.isFetching && "animate-spin")} /></Button>
        </div>
        {q.data && q.data.errors.length > 0 && (
          <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" /> Couldn't check {q.data.errors.map((e) => e.name).join(", ")}; some titles may be missing.
          </p>
        )}
        {q.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-36 rounded-2xl" />)}</div>
        ) : q.isError ? (
          <EmptyState icon={TriangleAlert} title="Couldn't load journeys" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>
        ) : shown.length === 0 ? (
          <EmptyState icon={Route} title="Nothing on its way right now">
            Titles show up here when they're requested, grabbed, downloaded or imported. Browse Movies or Shows to see everything in your library.
          </EmptyState>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Titles on their way">
            {shown.map((i, n) => <JourneyCard key={i.key} i={i} stages={q.data!.stages} index={n} integrations={integrations} />)}
          </ul>
        )}
      </section>
    </>
  );
}

function StageChip({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count: number }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={cn("rounded-full border px-2.5 py-0.5 text-xs transition-colors", active ? "border-fg/30 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
      {label} <span className="tabular text-faint">{count}</span>
    </button>
  );
}

function JourneyCard({ i, stages, index, integrations }: { i: JourneyItem; stages: { key: string; label: string }[]; index: number; integrations: Integration[] }) {
  const st = STATE[i.state];
  const href = journeyHref(i.ref);
  const at = stages.findIndex((s) => s.key === i.stage);
  const accent = integrations.find((x) => x.id === i.app.id)?.accent;
  const body = (
    <>
      <div className="aspect-[2/3] w-16 shrink-0 overflow-hidden rounded-lg border border-border bg-bg-subtle">
        {i.image ? <img src={i.image} alt="" loading="lazy" className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint">{i.type === "series" ? <Tv className="size-4" /> : <Clapperboard className="size-4" />}</div>}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{i.title ?? "Unknown title"}{i.year ? <span className="font-normal text-faint"> ({i.year})</span> : null}</p>
        <p className={cn("mt-0.5 flex items-center gap-1 text-xs font-medium", st.text)}>
          <st.icon className={cn("size-3.5", i.state === "active" && "animate-spin [animation-duration:2.5s]")} />
          {stages[at]?.label ?? i.stage} · {st.label}
        </p>
        <p className="mt-1 line-clamp-2 text-xs text-muted">{i.detail}</p>
        {i.progress != null && i.state === "active" && <Bar value={i.progress} accent={accent || "#0ea5e9"} label={`${i.title} progress`} className="mt-2" />}
        <div className="mt-2 flex items-center gap-2">
          <ol className="flex flex-1 items-center gap-1" aria-label={`Reached ${i.reached.length} of ${stages.length} steps`}>
            {stages.map((s, n) => (
              <li key={s.key} title={s.label} className={cn("h-1.5 flex-1 rounded-full", n === at ? (i.state === "failed" ? "bg-err" : i.state === "done" ? "bg-ok" : "bg-sky-500")
                : i.reached.includes(s.key) || n < at ? "bg-ok/60" : "bg-fg/10")} />
            ))}
          </ol>
          {i.ts && <time dateTime={i.ts} className="shrink-0 text-[11px] text-faint tabular">{timeAgo(i.ts)}</time>}
        </div>
      </div>
    </>
  );
  return (
    <motion.li initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index * 0.03, 0.3) }}>
      {href ? <Link to={href} className="flex h-full gap-3 rounded-2xl border border-border bg-card p-3 transition-colors hover:border-border-strong">{body}</Link>
        : <div className="flex h-full gap-3 rounded-2xl border border-border bg-card p-3">{body}</div>}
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
  useEffect(() => setSel(null), [r.tmdb, r.tvdb, r.imdb, r.title]);
  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-64 rounded-2xl" /></div>;
  if (q.isError || !t) return <EmptyState icon={TriangleAlert} title="Couldn't follow this title" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const title = t.meta.title ?? r.title ?? "Unknown title";
  const names = appNames(integrations, t.apps_considered, r.type);
  const open = sel ?? now;
  const s = stages[open];
  const accent = (id: number) => integrations.find((i) => i.id === id)?.accent ?? "";
  const done = stages.filter((x) => x.state === "done").length;
  return (
    <div className="space-y-5">
      <Link to={from === "movies" || from === "shows" ? `/journey?tab=${from}` : "/journey"} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4 rtl:rotate-180" /> {from === "movies" ? "All movies" : from === "shows" ? "All shows" : "All journeys"}
      </Link>
      <Card className="flex gap-4 p-4 sm:gap-5 sm:p-5">
        <div className="aspect-[2/3] w-16 shrink-0 self-start overflow-hidden rounded-xl border border-border bg-bg-subtle sm:w-24">
          {t.meta.poster ? <img src={t.meta.poster} alt="" className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint"><ImageOff className="size-5" /></div>}
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-medium uppercase tracking-wider text-faint">{t.meta.type === "series" ? "Series" : "Movie"}</p>
          <h2 className="mt-0.5 text-xl font-semibold tracking-tight">{title}{t.meta.year ? <span className="font-normal text-faint"> ({t.meta.year})</span> : null}</h2>
          {t.meta.overview && <p className="mt-1.5 line-clamp-2 text-sm text-muted">{t.meta.overview}</p>}
          {stages.length > 0 && <p className="mt-2 text-sm"><span className="font-medium">{done} of {stages.length}</span> <span className="text-muted">steps done · now at</span> <span className="font-medium">{stages[now].label}</span></p>}
        </div>
        <div className="flex flex-col items-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh"><RefreshCw className={cn(q.isFetching && "animate-spin")} /></Button>
          {timelineHref(r) && <Button variant="secondary" size="sm" asChild><Link to={timelineHref(r)!}><GitCommitHorizontal /> Full timeline</Link></Button>}
        </div>
      </Card>

      {t.errors.length > 0 && (
        <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" /> Couldn't check {t.errors.map((e) => e.name).join(", ")}, so some steps may be missing.
        </p>
      )}

      {stages.length === 0 ? (
        <EmptyState icon={Route} title="No apps to follow it through">Add Sonarr or Radarr (and optionally Seerr, a download client, Bazarr and a media server) to see the journey.</EmptyState>
      ) : (
        <>
          <Card className="overflow-x-auto p-5 scrollbar-thin">
            <ol className="flex min-w-max items-start lg:min-w-0" aria-label="Journey">
              {stages.map((x, n) => {
                const st = STATE[x.state];
                const Icon = STAGE_ICON[x.key];
                const isNow = n === now;
                return (
                  <li key={x.key} className={cn("flex items-start", n < stages.length - 1 && "lg:flex-1")}>
                    <button type="button" onClick={() => setSel(n)} aria-current={isNow ? "step" : undefined} aria-pressed={open === n}
                      className={cn("group flex w-24 shrink-0 flex-col items-center gap-1.5 rounded-xl px-1 py-1 text-center transition-colors", open === n && "bg-fg/[0.05]")}>
                      <span className={cn("relative grid size-11 place-items-center rounded-full border-2 transition-transform group-hover:scale-105", st.ring, isNow && "ring-4 ring-sky-500/20")}>
                        <Icon className={cn("size-5", st.text)} />
                        <st.icon aria-hidden className={cn("absolute -bottom-1 -end-1 size-4 rounded-full bg-card", st.text, x.state === "active" && "animate-spin [animation-duration:2.5s]")} />
                      </span>
                      <span className={cn("text-xs font-medium leading-tight", x.state === "pending" && "text-muted")}>{x.label}</span>
                      <span className={cn("text-[11px]", st.text)}>{isNow && x.state !== "done" ? "Now · " : ""}{x.implied ? "Done" : st.label}</span>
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
                  <Pill tone={s.state === "done" ? "ok" : s.state === "failed" ? "err" : s.state === "active" ? "info" : s.state === "waiting" || s.state === "unknown" ? "warn" : "muted"}>{s.implied ? "Done" : STATE[s.state].label}</Pill>
                  {open === now && s.state !== "done" && <Pill tone="info">You are here</Pill>}
                </div>
                <p className="mt-1 text-sm text-muted">{STAGES.find((d) => d.key === s.key)?.what}</p>
                {stageHint(s, names) && (
                  <p className="mt-3 rounded-xl border border-border bg-bg-subtle/50 p-3 text-sm"><span className="font-medium">{s.state === "done" ? "What happened: " : "What's next: "}</span>{stageHint(s, names)}</p>
                )}
                {s.steps.length > 0 && (
                  <ul className="mt-4 space-y-3">
                    {s.steps.map((x, k) => (
                      <li key={k} className="rounded-xl border border-border/70 p-3 text-sm">
                        <div className="flex flex-wrap items-baseline gap-x-2">
                          <span className="font-medium">{x.title}</span>
                          <span className={cn("text-xs", STATE[x.state].text)}>{STATE[x.state].label}</span>
                          {x.ts && <time dateTime={x.ts} title={new Date(x.ts).toLocaleString()} className="ms-auto text-xs text-faint tabular">{timeAgo(x.ts)}</time>}
                        </div>
                        {x.detail && <p className="mt-0.5 break-words text-muted">{x.detail}</p>}
                        {x.progress != null && x.state === "active" && <Bar value={x.progress} accent="#0ea5e9" label={`${x.title} progress`} className="mt-2 max-w-sm" />}
                        {(x.app || x.href || x.external) && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs">
                            {x.app && <span className="inline-flex items-center gap-1.5 text-faint"><AppIcon icon={meta[x.app.type]?.icon ?? ""} accent={accent(x.app.id)} size="xs" />{x.app.name}</span>}
                            {x.href && <Link to={x.href} className="text-muted underline-offset-2 hover:text-fg hover:underline">View in ArrHub</Link>}
                            {x.external && <a href={x.external} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-muted hover:text-fg"><ExternalLink className="size-3" />Open app</a>}
                          </div>
                        )}
                      </li>
                    ))}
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
