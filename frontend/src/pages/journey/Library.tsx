import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Clapperboard, Plus, RefreshCw, Search, TriangleAlert, Tv } from "lucide-react";
import { journeyHref, SHELF, shelfOf, useJourneyLibrary, whereLabel, type LibraryTitle, type Shelf } from "@/lib/journey";
import { appErr } from "@/lib/apps";
import { EmptyState } from "@/components/States";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { STATE, type JourneyTab } from "./shared";

type Filter = "all" | "way" | Shelf;
type Sort = "title" | "added" | "missing";
const SORTS: Sort[] = ["title", "added", "missing"];
const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" }, { key: "way", label: "On its way" }, { key: "missing", label: SHELF.missing.label }, { key: "complete", label: SHELF.complete.label },
  { key: "upcoming", label: SHELF.upcoming.label }, { key: "unmonitored", label: SHELF.unmonitored.label }, { key: "empty", label: SHELF.empty.label },
];
const PAGE = 60;

/** A title is "on its way" while something is still happening to it (a finished import alone doesn't count). */
export const onItsWay = (t: LibraryTitle) => !!t.journey && t.journey.group !== "finished";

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
    const c: Record<string, number> = { all: items.length, way: items.filter(onItsWay).length };
    for (const t of items) c[shelfOf(t, kind)] = (c[shelfOf(t, kind)] ?? 0) + 1;
    return c;
  }, [items, kind]);
  const shown = useMemo(() => {
    const typed = text.trim().toLowerCase();
    const out = items.filter((t) => (!typed || t.title.toLowerCase().includes(typed))
      && (filter === "all" || (filter === "way" ? onItsWay(t) : shelfOf(t, kind) === filter)));
    if (sort === "added") out.sort((a, b) => (b.copies[0].added ?? "").localeCompare(a.copies[0].added ?? ""));
    if (sort === "missing") out.sort((a, b) => (b.copies[0].missing ?? 0) - (a.copies[0].missing ?? 0) || a.sort_title.localeCompare(b.sort_title));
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
      {q.data.errors.length > 0 && (
        <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" /> Couldn't check {q.data.errors.map((e) => e.name).join(", ")}; some {noun} may be missing.
        </p>
      )}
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

function TitleCard({ t, kind, tab, back, multi }: { t: LibraryTitle; kind: "movie" | "series"; tab: JourneyTab; back: string; multi: boolean }) {
  const c = t.copies[0];
  const shelf = SHELF[shelfOf(t, kind)];
  const way = onItsWay(t) ? t.journey : null;
  const st = way ? STATE[way.state] : null;
  const href = journeyHref(t.ref);
  const what = kind === "series"
    ? (c.want ? `${c.have ?? 0}/${c.want} episodes` : `${c.seasons ?? 0} season${c.seasons === 1 ? "" : "s"}`)
    : (c.has_file ? c.file_quality ?? "On disk" : null);
  return (
    <li>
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
          <div className="mt-auto flex flex-wrap items-center gap-1">
            <Pill tone={shelf.tone}>{shelf.label}{kind === "series" && shelf.label === SHELF.missing.label && c.missing ? ` ${c.missing}` : ""}</Pill>
            {what && <span className="text-[11px] text-faint tabular">{what}</span>}
          </div>
          {kind === "series" && (c.want ?? 0) > 0 && <Bar value={c.percent ?? 0} accent={(c.missing ?? 0) > 0 ? "var(--color-warn)" : "var(--color-ok)"} label={`${t.title} episodes on disk`} />}
          {multi && <p className="truncate text-[11px] text-faint">{t.copies.map((x) => x.app.name).join(" · ")}</p>}
        </div>
      </Link>
    </li>
  );
}
