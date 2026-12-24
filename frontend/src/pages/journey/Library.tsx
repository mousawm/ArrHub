import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Captions, CircleAlert, Clapperboard, EyeOff, Plus, RefreshCw, Search, TriangleAlert, Tv, type LucideIcon } from "lucide-react";
import { episodesOut, journeyHref, marksOf, SHELF, shelfOf, useJourneyLibrary, whereLabel, type LibraryTitle, type Mark } from "@/lib/journey";
import { appErr } from "@/lib/apps";
import { AppErrors } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { HOLDABLE, PosterMenu, usePosterMenu } from "./PosterMenu";
import { STATE, type JourneyTab } from "./shared";

type Filter = "all" | "way" | "gaps" | "missing" | "subs" | "unmonitored" | "complete" | "upcoming" | "empty";
type Sort = "title" | "added" | "missing";
const SORTS: Sort[] = ["title", "added", "missing"];
const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" }, { key: "way", label: "On its way" }, { key: "gaps", label: "Anything missing" }, { key: "missing", label: SHELF.missing.label },
  { key: "subs", label: "Missing subtitles" }, { key: "unmonitored", label: SHELF.unmonitored.label }, { key: "complete", label: SHELF.complete.label },
  { key: "upcoming", label: SHELF.upcoming.label }, { key: "empty", label: SHELF.empty.label },
];
const PAGE = 60;

/** A title is "on its way" while something is still happening to it (a finished import alone doesn't count). */
export const onItsWay = (t: LibraryTitle) => !!t.journey && t.journey.group !== "finished";

/** Every filter a title belongs under. It can miss several things at once. */
function filtersOf(t: LibraryTitle, kind: "movie" | "series"): Set<Filter> {
  const out = new Set<Filter>(["all"]), marks = marksOf(t, kind), shelf = shelfOf(t, kind);
  if (onItsWay(t)) out.add("way");
  if (marks.length) out.add("gaps");
  for (const m of marks) out.add(({ files: "missing", subs: "subs", off: "unmonitored" } as const)[m.kind]);
  if (shelf === "complete" || shelf === "upcoming" || shelf === "unmonitored" || shelf === "empty") out.add(shelf);
  return out;
}
/** How much of each thing a title misses: files first, then episodes nobody is looking for, then subtitles. */
const missingOrder = (t: LibraryTitle, kind: "movie" | "series") => {
  const n = (k: Mark["kind"]) => marksOf(t, kind).find((m) => m.kind === k)?.count ?? 0;
  return [n("files"), n("off"), n("subs")];
};

/** Media journey → Movies / Shows: every title in Radarr or Sonarr, what it has, and where it is on its way.
 *  Filter, sort and search live in the address, so they're still there when you come back from a title. */
export function LibraryView({ kind }: { kind: "movie" | "series" }) {
  const q = useJourneyLibrary(kind);
  const [params, setParams] = useSearchParams();
  const needle = params.get("q") ?? "";
  const [text, setText] = useState(needle);
  const put = useCallback((k: string, v: string) => setParams((p) => { if (v) p.set(k, v); else p.delete(k); return p; }, { replace: true }), [setParams]);
  useEffect(() => {
    if (text.trim() === needle) return;
    const id = setTimeout(() => put("q", text.trim()), 350); // `put` changes with the address, so a filter picked meanwhile isn't undone
    return () => clearTimeout(id);
  }, [text, needle, put]);
  const back = useMemo(() => { // where a title leads back to: what's in the search box now, which the address gets a moment later
    const p = new URLSearchParams(params);
    if (text.trim()) p.set("q", text.trim()); else p.delete("q");
    return `?${p}`;
  }, [params, text]);
  const filter = FILTERS.find((f) => f.key === params.get("show"))?.key ?? "all";
  const sort = SORTS.find((s) => s === params.get("sort") && (s !== "missing" || kind === "series")) ?? "title";
  const [limit, setLimit] = useState(PAGE);
  const tab: JourneyTab = kind === "movie" ? "movies" : "shows";
  const noun = kind === "movie" ? "movies" : "shows";
  const arr = kind === "movie" ? "Radarr" : "Sonarr";

  const items = q.data?.items ?? [];
  const counts = useMemo(() => {
    const c: Partial<Record<Filter, number>> = {};
    for (const t of items) for (const f of filtersOf(t, kind)) c[f] = (c[f] ?? 0) + 1;
    return c;
  }, [items, kind]);
  const shown = useMemo(() => {
    const typed = text.trim().toLowerCase();
    const out = items.filter((t) => (!typed || t.title.toLowerCase().includes(typed))
      && filtersOf(t, kind).has(filter));
    if (sort === "added") out.sort((a, b) => (b.copies[0].added ?? "").localeCompare(a.copies[0].added ?? ""));
    if (sort === "missing") {
      const by = new Map(out.map((t) => [t, missingOrder(t, kind)]));
      out.sort((a, b) => { const x = by.get(a)!, y = by.get(b)!; return y[0] - x[0] || y[1] - x[1] || y[2] - x[2] || a.sort_title.localeCompare(b.sort_title); });
    }
    return out;
  }, [items, text, filter, sort, kind]);

  if (q.isLoading) return <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">{Array.from({ length: 12 }, (_, i) => <Skeleton key={i} className="aspect-[2/3] rounded-2xl" />)}</div>;
  if (q.isError || !q.data) return <EmptyState icon={TriangleAlert} title={`Couldn't load your ${noun}`} action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  if (!q.data.apps.length) {
    return (
      <EmptyState icon={kind === "movie" ? Clapperboard : Tv} title={`Add ${arr} to see your ${noun}`}
        action={<Button asChild><Link to={`/settings/integrations?add=${arr.toLowerCase()}`}><Plus /> Add {arr}</Link></Button>}>
        This tab lists everything {arr} manages, what's on disk and what's still missing.
      </EmptyState>
    );
  }

  const multi = q.data.apps.length > 1;
  return (
    <section className="space-y-3" aria-label={kind === "movie" ? "Movies" : "Shows"}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={text} onChange={(e) => { setText(e.target.value); setLimit(PAGE); }} placeholder={`Filter ${noun}`} aria-label={`Filter ${noun}`} className="ps-9" />
        </div>
        <Segmented label="Sort" value={sort as Sort} onChange={(v) => put("sort", v === "title" ? "" : v)} className="text-xs"
          options={[{ value: "title", label: "A–Z" }, { value: "added", label: "Recently added" }, ...(kind === "series" ? [{ value: "missing" as Sort, label: "Most missing" }] : [])]} />
        <Button size="sm" variant="ghost" className="ms-auto" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh"><RefreshCw className={cn(q.isFetching && "animate-spin")} /></Button>
      </div>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Show only">
        {FILTERS.filter((c) => c.key === "all" || c.key === filter || counts[c.key]).map((c) => (
          <Chip key={c.key} on={filter === c.key} onClick={() => { put("show", c.key === "all" ? "" : c.key); setLimit(PAGE); }}>
            {c.label} <span className="tabular text-faint">{counts[c.key] ?? 0}</span>
          </Chip>
        ))}
      </div>
      <AppErrors errors={q.data.errors} what={`some ${noun} may be missing.`} />
      <AppErrors errors={q.data.unchecked} what="some posters may not show everything that's missing." />
      {shown.length === 0 ? (
        <EmptyState icon={kind === "movie" ? Clapperboard : Tv} title={items.length ? `No ${noun} match` : `No ${noun} in ${arr} yet`}>
          {items.length ? "Try another filter or search." : `Once ${arr} has ${noun}, they show up here.`}
        </EmptyState>
      ) : (
        <>
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6" aria-label={`${kind === "movie" ? "Movies" : "Shows"} in your library`}>
            {shown.slice(0, limit).map((t) => <TitleCard key={t.key} t={t} kind={kind} tab={tab} back={back} multi={multi} />)}
          </ul>
          {shown.length > limit && (
            <div className="flex justify-center"><Button variant="secondary" size="sm" onClick={() => setLimit((n) => n + PAGE * 2)}>Show more ({shown.length - limit} left)</Button></div>
          )}
        </>
      )}
    </section>
  );
}

const MARK: Record<Mark["kind"], { icon: LucideIcon; cls: string }> = {
  files: { icon: CircleAlert, cls: "border-warn bg-warn text-black hover:bg-warn/90" },
  subs: { icon: Captions, cls: "border-warn/50 bg-card/95 text-amber-700 hover:bg-card dark:text-warn" },
  off: { icon: EyeOff, cls: "border-border-strong bg-card/95 text-muted hover:bg-card hover:text-fg" },
};

function TitleCard({ t, kind, tab, back, multi }: { t: LibraryTitle; kind: "movie" | "series"; tab: JourneyTab; back: string; multi: boolean }) {
  const c = t.copies[0];
  const on = shelfOf(t, kind), shelf = SHELF[on], marks = marksOf(t, kind), out = episodesOut(c);
  const menu = usePosterMenu();
  const way = onItsWay(t) ? t.journey : null;
  const st = way ? STATE[way.state] : null;
  const href = journeyHref(t.ref);
  const what = kind === "series"
    ? (out ? `${c.have ?? 0}/${out} episodes` : `${c.seasons ?? 0} season${c.seasons === 1 ? "" : "s"}`)
    : (c.has_file ? c.file_quality ?? "On disk" : null);
  return (
    <li className={cn("relative", HOLDABLE)} {...menu.on}>
      <Link to={href ? `${href}&from=${tab}` : "/journey"} state={{ back }} className="group flex h-full flex-col overflow-hidden rounded-2xl border border-border bg-card transition-colors hover:border-border-strong">
        <div className="relative aspect-[2/3] overflow-hidden bg-bg-subtle">
          {t.image ? <img src={t.image} alt="" loading="lazy" className="h-full w-full object-cover transition-transform group-hover:scale-[1.02]" />
            : <div className="grid h-full place-items-center text-faint">{kind === "series" ? <Tv className="size-6" /> : <Clapperboard className="size-6" />}</div>}
          {way && st && (
            <span className={cn("absolute inset-x-1.5 bottom-1.5 flex items-center gap-1 rounded-lg border bg-card/95 px-1.5 py-1 text-[11px] font-medium backdrop-blur", st.text)}>
              <st.icon className={cn("size-3 shrink-0", way.state === "active" && "animate-spin [animation-duration:2.5s]")} />
              <span className="truncate">{whereLabel(way)}</span>
            </span>
          )}
        </div>
        <div className="flex flex-1 flex-col gap-1 p-2.5">
          <p className="line-clamp-2 text-sm font-medium leading-snug">{t.title}{t.year ? <span className="font-normal text-faint"> ({t.year})</span> : null}</p>
          {way?.group === "attention" && way.detail && <p className={cn("line-clamp-4 break-words text-[11px] leading-snug", st?.text)} title={way.detail}>{way.detail}</p>}
          <div className="mt-auto flex flex-wrap items-center gap-1">
            <Pill tone={shelf.tone}>{shelf.label}{kind === "series" && on === "missing" ? ` ${marks.find((m) => m.kind === "files")?.count}` : ""}</Pill>
            {what && <span className="text-[11px] text-faint tabular">{what}</span>}
          </div>
          {kind === "series" && out > 0 && <Bar value={(100 * (c.have ?? 0)) / out} accent={on === "missing" ? "var(--color-warn)" : on === "complete" ? "var(--color-ok)" : on === "coming" ? "var(--color-sky-500)" : "var(--color-off)"} label={`${t.title} episodes on disk`} />}
          {multi && <p className="truncate text-[11px] text-faint">{t.copies.map((x) => x.app.name).join(" · ")}</p>}
        </div>
      </Link>
      <PosterMenu kind={kind} r={t.ref} title={t.title} year={t.year} t={t} way={way} open={menu.open} onOpenChange={menu.setOpen}
        className="absolute end-2 top-2 grid size-8 place-items-center rounded-lg bg-black/60 text-white outline-none backdrop-blur transition-colors hover:bg-black/80 focus-visible:ring-2 focus-visible:ring-white/70 data-[state=open]:bg-black/80" />
      {marks.length > 0 && ( // over the picture, not in the link: they open the menu
        <div className="pointer-events-none absolute inset-x-px top-px flex aspect-[2/3] flex-col justify-end">
          <div className={cn("flex flex-col gap-1 px-1.5", way ? "pb-9" : "pb-1.5")}>
            {marks.map((m) => {
              const { icon: Icon, cls } = MARK[m.kind];
              return (
                <button key={m.kind} type="button" onClick={() => menu.setOpen(true)} title={m.full} aria-label={`${t.title}: ${m.full}. Show what to do`}
                  className={cn("pointer-events-auto flex min-h-6.5 items-center gap-1 rounded-lg border px-1.5 py-1 text-start text-[11px] font-medium outline-none backdrop-blur transition-colors focus-visible:ring-2 focus-visible:ring-ring", cls)}>
                  <Icon className="size-3 shrink-0" /><span className="min-w-0 break-words leading-tight">{m.label}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </li>
  );
}
