import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import { AlertOctagon, Bookmark, BookmarkX, Check, Clapperboard, ImageOff, LayoutGrid, List, Search, Tv } from "lucide-react";
import { appErr, imageUrl, useApp } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatBytes } from "@/lib/utils";
import { ItemDrawer } from "./ItemDrawer";

export interface LibraryItem {
  id: number; title: string; sort_title: string; year: number | null; monitored: boolean; status: string | null; poster: string | null;
  profile: string | null; size: number | null; has_file: boolean; missing: number; percent: number; added: string | null;
  have?: number; want?: number; total_episodes?: number; seasons?: number; network?: string; studio?: string;
  file_quality?: string | null; available?: boolean; tmdb_id?: number | null; tvdb_id?: number | null; imdb_id?: string | null; slug?: string | null;
}

type Filter = "all" | "monitored" | "unmonitored" | "missing" | "complete" | "continuing" | "ended";
type Sort = "title" | "year" | "added" | "size" | "missing";

// Takes the element itself (not a ref): the grid only mounts after the library loads, and a
// ref change doesn't re-run the effect, so the width was never measured on first visit.
function usePosterCols(el: HTMLDivElement | null) {
  const [w, setW] = useState(1000);
  useEffect(() => {
    if (!el) return;
    setW(el.clientWidth);
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  const cols = Math.max(2, Math.floor((w + 16) / (w < 640 ? 128 : 164)));
  const colW = (w - (cols - 1) * 16) / cols;
  return { cols, rowH: Math.round(colW * 1.5 + 62) };
}

export function ArrLibraryTab({ app }: { app: Integration }) {
  const q = useApp<LibraryItem[]>(app.id, "library", { refetchMs: 120_000 });
  const isSeries = app.type === "sonarr";
  const [params, setParams] = useSearchParams();
  const [view, setView] = useState<"grid" | "list">(() => (localStorage.getItem("arrhub-lib-view") as "grid" | "list") || "grid");
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("title");
  const [search, setSearch] = useState("");
  const gridRef = useRef<HTMLDivElement | null>(null);
  const [gridEl, setGridEl] = useState<HTMLDivElement | null>(null);
  const setGrid = useCallback((el: HTMLDivElement | null) => { gridRef.current = el; setGridEl(el); }, []);
  const { cols, rowH } = usePosterCols(gridEl);
  useEffect(() => localStorage.setItem("arrhub-lib-view", view), [view]);

  const items = useMemo(() => {
    const needle = search.toLowerCase().trim();
    const f = (q.data ?? []).filter((i) => {
      if (needle && !`${i.title} ${i.year ?? ""}`.toLowerCase().includes(needle)) return false;
      switch (filter) {
        case "monitored": return i.monitored;
        case "unmonitored": return !i.monitored;
        case "missing": return i.missing > 0;
        case "complete": return isSeries ? (i.want ?? 0) > 0 && i.missing === 0 : i.has_file;
        case "continuing": return i.status === "continuing";
        case "ended": return i.status === "ended";
        default: return true;
      }
    });
    const key: Record<Sort, (i: LibraryItem) => number | string> = {
      title: (i) => i.sort_title, year: (i) => -(i.year ?? 0), added: (i) => -(i.added ? Date.parse(i.added) : 0), size: (i) => -(i.size ?? 0), missing: (i) => -i.missing,
    };
    return f.sort((a, b) => { const x = key[sort](a), y = key[sort](b); return x < y ? -1 : x > y ? 1 : 0; });
  }, [q.data, filter, sort, search, isSeries]);

  const rowCount = view === "grid" ? Math.ceil(items.length / cols) : items.length;
  const virt = useWindowVirtualizer({ count: rowCount, estimateSize: () => (view === "grid" ? rowH + 16 : 60), overscan: 4, scrollMargin: gridRef.current?.offsetTop ?? 0 });
  useEffect(() => { virt.measure(); }, [view, cols, rowH, virt]);

  const openId = Number(params.get("item")) || null;
  const open = (id: number) => setParams((p) => { p.set("item", String(id)); return p; });
  const close = () => setParams((p) => { p.delete("item"); return p; });

  if (q.isLoading) return <div className="grid grid-cols-3 gap-4 sm:grid-cols-5 lg:grid-cols-7">{Array.from({ length: 14 }, (_, i) => <Skeleton key={i} className="aspect-[2/3] rounded-xl" />)}</div>;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load the library" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;

  const filters: [Filter, string][] = isSeries
    ? [["all", "All"], ["monitored", "Monitored"], ["unmonitored", "Unmonitored"], ["missing", "Missing episodes"], ["complete", "Complete"], ["continuing", "Continuing"], ["ended", "Ended"]]
    : [["all", "All"], ["monitored", "Monitored"], ["unmonitored", "Unmonitored"], ["missing", "Missing"], ["complete", "Downloaded"]];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={`Search ${isSeries ? "series" : "movies"}`} aria-label="Search library" className="h-8 ps-9" />
        </div>
        <select value={filter} onChange={(e) => setFilter(e.target.value as Filter)} aria-label="Filter" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm">
          {filters.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Sort by" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm">
          <option value="title">Title</option><option value="year">Year (newest)</option><option value="added">Recently added</option><option value="size">Size on disk</option><option value="missing">Most missing</option>
        </select>
        <span className="text-xs text-faint tabular">{items.length} of {q.data?.length ?? 0}</span>
        <div role="radiogroup" aria-label="View" className="ms-auto flex rounded-xl border border-border bg-card p-0.5">
          <button role="radio" aria-checked={view === "grid"} aria-label="Poster grid" onClick={() => setView("grid")} className={cn("rounded-lg p-1.5", view === "grid" ? "bg-fg/[0.08]" : "text-muted")}><LayoutGrid className="size-4" /></button>
          <button role="radio" aria-checked={view === "list"} aria-label="List" onClick={() => setView("list")} className={cn("rounded-lg p-1.5", view === "list" ? "bg-fg/[0.08]" : "text-muted")}><List className="size-4" /></button>
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState icon={isSeries ? Tv : Clapperboard} title="Nothing here">{q.data?.length ? "No items match these filters." : `${app.name} has no ${isSeries ? "series" : "movies"} yet.`}</EmptyState>
      ) : (
        <div ref={setGrid} role={view === "grid" ? "list" : "table"} aria-label="Library" style={{ height: virt.getTotalSize(), position: "relative" }}>
          {view === "list" && <div role="row" className="sr-only"><span role="columnheader">Title</span></div>}
          {virt.getVirtualItems().map((row) => (
            <div key={row.key} ref={virt.measureElement} data-index={row.index} className={view === "grid" ? "pb-4" : "pb-2"} style={{ position: "absolute", top: 0, left: 0, width: "100%", transform: `translateY(${row.start - virt.options.scrollMargin}px)` }}>
              {view === "grid" ? (
                <div className="grid gap-4" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
                  {items.slice(row.index * cols, row.index * cols + cols).map((i) => <PosterCard key={i.id} app={app} item={i} isSeries={isSeries} onOpen={() => open(i.id)} />)}
                </div>
              ) : <ListRow app={app} item={items[row.index]} isSeries={isSeries} onOpen={() => open(items[row.index].id)} />}
            </div>
          ))}
        </div>
      )}
      {openId && <ItemDrawer app={app} id={openId} onClose={close} />}
    </div>
  );
}

function Poster({ app, path, className }: { app: Integration; path: string | null; className?: string }) {
  const [failed, setFailed] = useState(false);
  const src = imageUrl(app, path);
  return src && !failed
    ? <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} className={cn("h-full w-full object-cover", className)} />
    : <div className="grid h-full w-full place-items-center bg-bg-subtle text-faint"><ImageOff className="size-5" /></div>;
}

function Progress({ item, isSeries, app }: { item: LibraryItem; isSeries: boolean; app: Integration }) {
  if (isSeries) {
    const pct = item.want ? (100 * (item.have ?? 0)) / item.want : 0;
    return <div className="flex items-center gap-2"><Bar value={pct} accent={item.missing ? "var(--color-warn)" : app.accent} label={`${item.title} episodes`} /><span className="shrink-0 text-[11px] tabular text-faint">{item.have}/{item.want}</span></div>;
  }
  return item.has_file ? <Pill tone="ok"><Check className="size-3" />{item.file_quality ?? "Downloaded"}</Pill>
    : item.missing ? <Pill tone="warn">Missing</Pill> : <Pill>{item.available === false ? "Not released" : "Not monitored"}</Pill>;
}

function PosterCard({ app, item, isSeries, onOpen }: { app: Integration; item: LibraryItem; isSeries: boolean; onOpen: () => void }) {
  return (
    <button role="listitem" onClick={onOpen} className="group min-w-0 text-start" aria-label={`${item.title}${item.year ? ` (${item.year})` : ""}`}>
      <div className="relative aspect-[2/3] overflow-hidden rounded-xl border border-border bg-bg-subtle shadow-sm transition-all duration-200 group-hover:-translate-y-0.5 group-hover:border-border-strong group-hover:shadow-lg">
        <Poster app={app} path={item.poster} className="transition-transform duration-300 group-hover:scale-[1.03]" />
        <span className={cn("absolute end-1.5 top-1.5 grid size-6 place-items-center rounded-md backdrop-blur", item.monitored ? "bg-black/50 text-white" : "bg-black/50 text-white/50")} title={item.monitored ? "Monitored" : "Not monitored"}>
          {item.monitored ? <Bookmark className="size-3.5 fill-current" /> : <BookmarkX className="size-3.5" />}
        </span>
        {item.missing > 0 && isSeries && <span className="absolute start-1.5 top-1.5 rounded-md bg-warn px-1.5 py-0.5 text-[10px] font-semibold text-black">{item.missing} missing</span>}
      </div>
      <p className="mt-2 truncate text-[13px] font-medium">{item.title}</p>
      <div className="mt-1"><Progress item={item} isSeries={isSeries} app={app} /></div>
    </button>
  );
}

function ListRow({ app, item, isSeries, onOpen }: { app: Integration; item: LibraryItem; isSeries: boolean; onOpen: () => void }) {
  return (
    <Card role="row" onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()} tabIndex={0}
      className="flex h-[52px] cursor-pointer items-center gap-3 px-3 transition-colors hover:border-border-strong">
      <div className="h-10 w-7 shrink-0 overflow-hidden rounded"><Poster app={app} path={item.poster} /></div>
      <div role="cell" className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{item.title} <span className="font-normal text-faint">{item.year}</span></p><p className="truncate text-xs text-faint">{[item.profile, isSeries ? item.network : item.studio].filter(Boolean).join(" · ")}</p></div>
      <div role="cell" className="hidden w-48 sm:block"><Progress item={item} isSeries={isSeries} app={app} /></div>
      <div role="cell" className="hidden w-20 text-end text-xs tabular text-muted md:block">{formatBytes(item.size)}</div>
      <div role="cell" className="w-6 text-faint">{item.monitored ? <Bookmark className="size-4 fill-current" aria-label="Monitored" /> : <BookmarkX className="size-4" aria-label="Not monitored" />}</div>
    </Card>
  );
}
