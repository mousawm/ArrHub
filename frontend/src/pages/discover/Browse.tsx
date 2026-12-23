import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Compass, Info, KeyRound, Loader2, Plus, RefreshCw, Search, Star, TriangleAlert } from "lucide-react";
import { flat, parseTitleParam, titleKey, titleParam, useChart, useDiscoverState, useShelf, useTitleSearch, type DiscoverState, type Kind, type Title } from "@/lib/discover";
import { appErr } from "@/lib/apps";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { KeyForm } from "./Settings";
import { TitlePanel } from "./TitlePanel";
import { AppErrors } from "@/components/Reasons";
import { Art, GRID, HavePill, KindIcon, RequestButton, TitleTile, useHave } from "./shared";

/** Discover → Browse: shelves of what's trending, search, and a full list per shelf. All of it lives in the address. */
export function Browse() {
  const [params, setParams] = useSearchParams();
  const st = useDiscoverState();
  const q = params.get("q") ?? "";
  const chart = params.get("chart") ?? "";
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  useEffect(() => {
    const v = text.trim();
    if (v === q || v.length === 1) return;
    const id = setTimeout(() => setParams((p) => { if (v) p.set("q", v); else p.delete("q"); return p; }, { replace: true }), 350);
    return () => clearTimeout(id);
  }, [text, q, setParams]);
  const open = (param: string) => setParams((p) => { p.set("title", param); return p; });
  const close = () => setParams((p) => { p.delete("title"); return p; });
  if (st.isLoading) return <Loading />;
  if (st.isError || !st.data) return <EmptyState icon={TriangleAlert} title="Couldn't load Discover" action={<Button onClick={() => st.refetch()}><RefreshCw /> Retry</Button>}>{appErr(st.error)}</EmptyState>;
  const s = st.data;
  return (
    <div className="space-y-6">
      <div className="relative">
        <Search className="pointer-events-none absolute start-4 top-1/2 size-4 -translate-y-1/2 text-faint" />
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search any movie or show" aria-label="Search any movie or show" className="h-11 ps-11" type="search" />
      </div>
      {q.length >= 2 ? <Results q={q} s={s} open={open} />
        : chart && s.charts.some((c) => c.id === chart) ? <ChartView id={chart} s={s} open={open} />
        : s.provider ? <Shelves s={s} open={open} /> : <NoSource />}
      <TitlePanel r={parseTitleParam(params.get("title"))} onClose={close} onOpen={open} />
    </div>
  );
}

function Loading() {
  return <div className="space-y-6"><Skeleton className="h-11 rounded-xl" /><Skeleton className="h-64 rounded-2xl" /><div className={GRID}>{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="aspect-[2/3] rounded-2xl" />)}</div></div>;
}

function NoSource() {
  return (
    <Card className="p-6">
      <div className="flex items-start gap-4">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-border bg-bg-subtle text-muted"><KeyRound className="size-5" /></span>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold">See what's trending</h2>
          <p className="mt-1 text-sm text-muted">Add a free TMDB key and this page fills with trending and popular titles. If you use Seerr, <Link to="/settings/integrations?add=seerr" className="text-fg underline underline-offset-2">connect it</Link> and no key is needed. Search above already works through Radarr and Sonarr.</p>
          <div className="mt-4 max-w-lg"><KeyForm name="tmdb" /></div>
        </div>
      </div>
    </Card>
  );
}

// ---- shelves -------------------------------------------------------------------------------------
function Shelves({ s, open }: { s: DiscoverState; open: (p: string) => void }) {
  return (
    <>
      <Featured id={s.charts[0].id} s={s} open={open} />
      {s.charts.map((c) => <Shelf key={c.id} id={c.id} label={c.label} s={s} open={open} />)}
    </>
  );
}

function Featured({ id, s, open }: { id: string; s: DiscoverState; open: (p: string) => void }) {
  const q = useShelf(id);
  // The first popular title you don't have yet; if you have them all, simply the first.
  const items = (q.data?.items ?? []).filter((t) => t.backdrop && t.overview);
  const t = items.find((x) => !x.status) ?? items[0];
  if (q.isLoading) return <Skeleton className="h-64 rounded-2xl sm:h-80" />;
  return t ? <FeaturedCard t={t} blocked={s.targets[t.type].problem} onOpen={() => open(titleParam(t))} /> : null;
}

function FeaturedCard({ t, blocked, onOpen }: { t: Title; blocked: string | null; onOpen: () => void }) {
  const have = useHave(t);
  return (
    <section aria-label="Featured" className="relative isolate flex min-h-64 items-end overflow-hidden rounded-2xl border border-border bg-bg-subtle sm:min-h-80">
      <div className="absolute inset-0 -z-10"><Art src={t.backdrop} type={t.type} /></div>
      <div aria-hidden className="absolute inset-0 -z-10 bg-gradient-to-t from-black/90 via-black/50 to-black/10" />
      <div className="w-full max-w-2xl space-y-3 p-5 text-white sm:p-8">
        <p className="flex items-center gap-3 text-xs font-medium"><span className="flex items-center gap-1"><KindIcon type={t.type} className="size-3.5" />{t.type === "series" ? "Show" : "Movie"}{t.year ? ` · ${t.year}` : ""}</span>
          {t.rating ? <span className="flex items-center gap-1 tabular"><Star aria-hidden className="size-3.5 text-warn" />{t.rating.toFixed(1)}</span> : null}</p>
        <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">{t.title}</h2>
        <p className="line-clamp-2 text-sm text-white/85 sm:line-clamp-3">{t.overview}</p>
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {have ? <span className="rounded-full bg-card"><HavePill s={have} /></span> : <RequestButton t={t} size="md" blocked={blocked} className="bg-white text-black hover:opacity-90" />}
          <Button onClick={onOpen} className="border-white/30 bg-black/40 text-white hover:border-white/50 hover:bg-black/60"><Info /> Details</Button>
        </div>
      </div>
    </section>
  );
}

function Shelf({ id, label, s, open }: { id: string; label: string; s: DiscoverState; open: (p: string) => void }) {
  const q = useShelf(id);
  if (q.isError) return <p role="status" className="flex items-center gap-2 text-sm text-muted"><TriangleAlert className="size-4 text-warn" />{label}: {appErr(q.error)} <button type="button" className="text-fg underline underline-offset-2" onClick={() => q.refetch()}>Retry</button></p>;
  return (
    <section aria-labelledby={`shelf-${id}`} className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 id={`shelf-${id}`} className="text-base font-semibold">{label}</h2>
        <Link to={`/discover?chart=${id}`} className="flex items-center gap-1 text-xs text-muted hover:text-fg" aria-label={`See all: ${label}`}>See all <ArrowRight className="size-3.5 rtl:rotate-180" /></Link>
      </div>
      <ul className="-mx-1 flex snap-x scroll-px-1 gap-3 overflow-x-auto px-1 pb-2 scrollbar-thin">
        {q.isLoading ? Array.from({ length: 7 }, (_, i) => <li key={i} className="w-36 shrink-0 sm:w-40"><Skeleton className="aspect-[2/3] rounded-2xl" /></li>)
          : q.data?.items.map((t) => <li key={titleKey(t)} className="w-36 shrink-0 snap-start sm:w-40"><TitleTile t={t} blocked={s.targets[t.type].problem} onOpen={(x) => open(titleParam(x))} /></li>)}
      </ul>
    </section>
  );
}

// ---- one long list ---------------------------------------------------------------------------------
type Pages = ReturnType<typeof useChart>;

export function Grid({ q, s, open, empty }: { q: Pages; s: DiscoverState; open: (p: string) => void; empty: string }) {
  const items = flat(q.data?.pages);
  if (q.isLoading) return <div className={GRID}>{Array.from({ length: 12 }, (_, i) => <Skeleton key={i} className="aspect-[2/3] rounded-2xl" />)}</div>;
  if (q.isError && !items.length) return <EmptyState icon={TriangleAlert} title="Couldn't load titles" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  if (!items.length) return <EmptyState icon={Compass} title="Nothing found">{empty}</EmptyState>;
  return (
    <div className="space-y-4">
      <AppErrors errors={q.data!.pages.flatMap((p) => p.errors)} what="you may already have some of these." />
      <ul className={cn(GRID, q.isPlaceholderData && "opacity-60")} aria-label="Titles" aria-busy={q.isPlaceholderData}>
        {items.map((t) => <li key={titleKey(t)}><TitleTile t={t} blocked={s.targets[t.type].problem} onOpen={(x) => open(titleParam(x))} /></li>)}
      </ul>
      {q.hasNextPage && <div className="flex justify-center"><Button variant="secondary" size="sm" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage}>{q.isFetchingNextPage ? <Loader2 className="animate-spin" /> : <Plus />} Show more</Button></div>}
    </div>
  );
}

function Results({ q, s, open }: { q: string; s: DiscoverState; open: (p: string) => void }) {
  const res = useTitleSearch(q);
  return (
    <section aria-label="Search results" className="space-y-3">
      <h2 className="text-base font-semibold">Results for “{q}”</h2>
      <Grid q={res} s={s} open={open} empty="Check the spelling, or try the original title." />
    </section>
  );
}

function ChartView({ id, s, open }: { id: string; s: DiscoverState; open: (p: string) => void }) {
  const [params, setParams] = useSearchParams();
  const genre = Number(params.get("genre")) || null;
  const q = useChart(id, genre);
  const kind: Kind | null = /_(popular|top)$/.test(id) ? (id.startsWith("movies") ? "movie" : "series") : null; // the others can't be filtered by genre
  const set = (g: number | null) => setParams((p) => { if (g) p.set("genre", String(g)); else p.delete("genre"); return p; }, { replace: true });
  return (
    <section className="space-y-4" aria-labelledby="chart">
      <div className="flex items-center gap-2">
        <Button size="icon-sm" variant="ghost" asChild><Link to="/discover" aria-label="Back to Discover"><ArrowLeft className="rtl:rotate-180" /></Link></Button>
        <h2 id="chart" className="text-base font-semibold">{s.charts.find((c) => c.id === id)?.label}</h2>
      </div>
      {kind && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Genre">
          {[{ id: 0, name: "All" }, ...s.genres[kind]].map((g) => (
            <Chip key={g.id} on={(genre ?? 0) === g.id} onClick={() => set(g.id || null)}>{g.name}</Chip>
          ))}
        </div>
      )}
      <Grid q={q} s={s} open={open} empty="Try another genre." />
    </section>
  );
}
