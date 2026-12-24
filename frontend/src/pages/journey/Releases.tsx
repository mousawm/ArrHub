import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, ListVideo, Loader2, RefreshCw, Search, SearchX, TimerOff, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { Episode, Season } from "@/lib/journey";
import type { Reason } from "@/lib/reasons";
import type { Integration } from "@/lib/types";
import { Reasons } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { cn, formatBytes } from "@/lib/utils";
import { refreshFiles } from "./DeleteFiles";
import { Note } from "./DeleteTitle";
import { FileName } from "./UploadSubtitles";

export interface Release {
  id: number; title: string; quality: string | null; size: number | null; age_hours: number; indexer: string | null; protocol: string | null;
  seeders: number | null; leechers: number | null; languages: string[]; score: number; formats: string[];
  /** The app would pass on it, and why in its own words. */
  rejected: boolean; rejections: string[];
  /** The app reads its name as another movie or show. */
  other_title: boolean;
  season: number | null; episodes: number[]; whole_season: boolean; sent: boolean;
}
type Part = Pick<Episode, "id" | "season" | "episode" | "title" | "has_file">;
/** `waiting`: the app is busy with another search, and this one hasn't begun. `one_by_one`: too much for one search, so it takes one of `episodes`. */
export interface ReleaseSearch { id: string; state: "waiting" | "searching" | "one_by_one" | "done" | "failed" | "expired"; seconds: number; age: number | null; error: string | null; reasons: Reason[]; episodes: Part[]; items: Release[] }

/** What to look for: a movie as a whole, one season or one episode. `of` reads like "Bleach season 2". `have`: whether there's a file for it now, and for a season the numbers of its episodes that have one. */
export interface Wanted { of: string; season?: number; episode_id?: number; have: boolean | number[] }
export const wantEpisode = (e: Omit<Part, "title">, title: string): Wanted => ({ of: `${title} S${pad(e.season)}E${pad(e.episode)}`, season: e.season, episode_id: e.id, have: e.has_file });
export const wantSeason = (s: Season, title: string): Wanted => ({ of: `${title} ${s.season ? `season ${s.season}` : "specials"}`, season: s.season, have: s.episodes.filter((e) => e.has_file).map((e) => e.episode) });
/** How many files a release would take the place of. */
const replaces = (r: Release, { have }: Wanted) => (!Array.isArray(have) ? Number(have) : r.episodes.length ? r.episodes.filter((n) => have.includes(n)).length : r.whole_season ? have.length : 0);

const SORTS = {
  best: { label: "Best match first", by: () => 0 }, // the order the app would take them in
  seeders: { label: "Most seeders", by: (a: Release, b: Release) => (b.seeders ?? -1) - (a.seeders ?? -1) },
  newest: { label: "Newest", by: (a: Release, b: Release) => a.age_hours - b.age_hours },
  largest: { label: "Largest", by: (a: Release, b: Release) => (b.size ?? 0) - (a.size ?? 0) },
  smallest: { label: "Smallest", by: (a: Release, b: Release) => (a.size ?? Infinity) - (b.size ?? Infinity) },
};
const FILTER_FROM = 9; // fewer are seen at a glance

const age = (hours: number) => (hours < 1 ? "under an hour old" : hours < 48 ? `${Math.round(hours)}h old` : `${Math.round(hours / 24)}d old`);
const pad = (n: number) => String(n).padStart(2, "0");
/** What a release holds, when it isn't a movie: the whole season, or which episodes. */
function covers(r: Release): string | null {
  if (r.season == null) return null;
  if (r.whole_season) return r.season ? `Whole season ${r.season}` : "All specials";
  const e = r.episodes;
  if (!e.length) return null;
  const run = e.length > 2 && e.every((n, i) => !i || n === e[i - 1] + 1);
  return `S${pad(r.season)}${run ? `E${pad(e[0])}–E${pad(e.at(-1)!)}` : e.map((n) => `E${pad(n)}`).join(", ")}`;
}
const seeders = (r: Release) => (r.protocol === "torrent" && r.seeders != null ? `${r.seeders} seeder${r.seeders === 1 ? "" : "s"}` : null);
const score = (r: Release) => (r.score || r.formats.length ? `score ${r.score > 0 ? "+" : ""}${r.score}` : null);
const about = (r: Release) => [r.size ? formatBytes(r.size) : null, age(r.age_hours), r.indexer, r.protocol === "usenet" ? "Usenet" : null];

/** ArrHub doesn't have the search any more: it restarted, or it was hours ago. */
const isLost = (e: unknown) => e instanceof ApiError && e.status === 404;

/** Every release Sonarr or Radarr finds for one movie, season or episode, to pick one by hand. The search runs on ArrHub's side: it goes on when this is closed. */
export function ReleasesDialog({ app, itemId, title, want: asked, onClose }: { app: Integration; itemId: number; title: string; want: Wanted; onClose: () => void }) {
  const [one, setOne] = useState<Wanted | null>(null); // the episode picked from a season that's too much for one search
  const want = one ?? asked;
  const qc = useQueryClient();
  const url = `/api/apps/${app.id}/library/${itemId}/releases`;
  const target = { ...(want.episode_id != null ? { episode_id: want.episode_id } : want.season != null ? { season: want.season } : {}) };
  const [round, setRound] = useState(0);
  const [old, setOld] = useState<string | null>(null); // the search whose results the app says it has forgotten
  const [pick, setPick] = useState<Release | null>(null);
  const start = useQuery({
    queryKey: ["release-search", app.id, itemId, target, round], queryFn: () => api<ReleaseSearch>(url, { method: "POST", json: { ...target, again: round > 0 } }),
    staleTime: Infinity, gcTime: 0, retry: false, refetchOnReconnect: false,
    refetchInterval: (q) => (q.state.data?.state === "waiting" ? 2000 : false), // nothing began yet: ask until it's this one's turn
  });
  const now = useQuery({
    queryKey: ["release-search", app.id, itemId, start.data?.id], queryFn: () => api<ReleaseSearch>(`${url}/${start.data!.id}`), enabled: !!start.data?.id && start.data.id !== old,
    initialData: start.data, staleTime: 1000, gcTime: 0,
    refetchInterval: (q) => (isLost(q.state.error) ? false : q.state.data?.state === "searching" ? 1500 : q.state.data?.state === "done" ? 60_000 : false), // once it's done, only to know when it's too old
  });
  const s = now.data ?? start.data;
  const gone = !!s && (s.id === old || s.state === "expired" || isLost(now.error));
  const again = () => setRound((n) => n + 1);
  const grab = useMutation({
    mutationFn: (r: Release) => api(`${url}/grab`, { method: "POST", json: { search: s!.id, release: r.id, label: want.of } }),
    onSuccess: (_, r) => { toast.success("Sent to download client", { description: r.title }); refreshFiles(qc, app); onClose(); },
    onError: (e) => {
      if (e instanceof ApiError && e.status === 410) setOld(s!.id);
      else toast.error("Couldn't send it to the download client", { description: appErr(e) });
    },
    onSettled: () => setPick(null),
  });
  const retry = (label: string) => <Button onClick={again}><RefreshCw /> {label}</Button>;
  return (
    <Dialog open onOpenChange={(o) => !o && !grab.isPending && onClose()}>
      <DialogContent className="max-w-3xl" title={`Choose a release for ${want.of}`} description={`What ${app.name} finds on your indexers right now. Nothing is downloaded until you pick one.`}>
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-6 py-5 scrollbar-thin">
          {start.isError ? <EmptyState icon={TriangleAlert} title="Couldn't start the search" action={retry("Try again")}>{appErr(start.error)}</EmptyState>
            : gone && s.state === "searching" ? <EmptyState icon={TriangleAlert} title="The search was cut off" action={retry("Search again")}>ArrHub was restarted while it ran, so there are no results.</EmptyState>
            : s?.state === "waiting" ? <Busy title={`${app.name} is still busy with another search`}>It gets one at a time, so it isn't overloaded. Yours starts by itself after that, as long as this stays open.</Busy>
            : !s || s.state === "searching" ? <Searching key={s?.id} app={app} seconds={s?.seconds ?? 0} />
            : s.state === "one_by_one" ? <PickOne app={app} episodes={s.episodes} onPick={(e) => { setOne(wantEpisode(e, title)); setRound(0); }} />
            : gone ? <EmptyState icon={TimerOff} title="These results are too old" action={retry("Search again")}>{s.id === old && "Nothing was downloaded. "}{app.name} only remembers what it found for half an hour. Search again to pick a release.</EmptyState>
            : s.state === "failed" ? <EmptyState icon={TriangleAlert} title="The search didn't work" action={retry("Search again")}><Reasons reasons={s.reasons} app={app.name} /></EmptyState>
            : !s.items.length ? <EmptyState icon={SearchX} title="Nothing found" action={retry("Search again")}>None of your indexers has a release for {want.of} right now.</EmptyState>
            : <Found app={app} want={want} s={s} again={again} onPick={setPick} />}
        </div>
        {pick && <Ask app={app} r={pick} want={want} title={title} busy={grab.isPending} onClose={() => setPick(null)} onConfirm={() => grab.mutate(pick)} />}
      </DialogContent>
    </Dialog>
  );
}

function Busy({ title, time, children }: { title: string; time?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-14 text-center text-sm text-muted">
      <Loader2 className="size-6 animate-spin" />
      <p role="status" className="mt-4 text-base font-semibold text-fg">{title}</p>
      {time && <p className="mt-0.5 tabular" aria-hidden>{time}</p>}
      <p className="mt-1.5 max-w-md">{children}</p>
    </div>
  );
}

/** A season that Sonarr would search episode by episode, for as long as that takes. */
function PickOne({ app, episodes, onPick }: { app: Integration; episodes: Part[]; onPick: (e: Part) => void }) {
  const [id, setId] = useState(episodes[0].id);
  return (
    <EmptyState icon={ListVideo} title="Pick one episode to search for" action={
      <div className="flex flex-wrap items-center justify-center gap-2">
        <Select aria-label="Episode" className="w-64" value={id} onChange={(e) => setId(Number(e.target.value))}>
          {episodes.map((e) => <option key={e.id} value={e.id}>E{pad(e.episode)}{e.title ? ` · ${e.title}` : ""}</option>)}
        </Select>
        <Button variant="primary" onClick={() => onPick(episodes.find((e) => e.id === id)!)}><Search /> Search</Button>
      </div>}>
      {app.name} would search for all {episodes.length} episodes of this season one after another. That takes a long time and can use up its memory until it crashes. Packs that hold more episodes can show up too.
    </EmptyState>
  );
}

function Searching({ app, seconds }: { app: Integration; seconds: number }) {
  const [from] = useState(() => Date.now() - seconds * 1000); // it may have been going for a while
  const [now, setNow] = useState(Date.now);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const passed = Math.max(0, Math.round((now - from) / 1000));
  return (
    <Busy title="Searching your indexers" time={`${Math.floor(passed / 60)}:${pad(passed % 60)}`}>
      {app.name} waits for the slowest one, so this can take a few minutes. You can close this: the search goes on, and it's here when you come back.
    </Busy>
  );
}

function Found({ app, want, s, again, onPick }: { app: Integration; want: Wanted; s: ReleaseSearch; again: () => void; onPick: (r: Release) => void }) {
  const [sort, setSort] = useState<keyof typeof SORTS>("best");
  const [filter, setFilter] = useState("");
  const shown = useMemo(() => {
    const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
    const text = (r: Release) => [r.title, r.quality, r.indexer, ...r.languages, ...r.formats].join(" ").toLowerCase();
    return s.items.filter((r) => { const t = text(r); return words.every((w) => t.includes(w)); }).sort(SORTS[sort].by);
  }, [s.items, sort, filter]);
  const good = shown.filter((r) => !r.rejected), bad = shown.filter((r) => r.rejected);
  const ago = Math.round((s.age ?? 0) / 60);
  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        {s.items.length >= FILTER_FROM && <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" aria-label="Filter releases" className="h-8 min-w-0 flex-1 basis-40 sm:max-w-56" />}
        {s.items.length > 1 && (
          <Select aria-label="Sort by" className="h-8 w-44" value={sort} onChange={(e) => setSort(e.target.value as keyof typeof SORTS)}>
            {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </Select>
        )}
        <span className="text-xs text-faint">{ago ? `Found ${ago} min ago` : "Found just now"}</span>
        <Button size="sm" variant="ghost" className="-ms-3 sm:ms-auto" onClick={again}><RefreshCw /> Search again</Button>
      </div>
      {!shown.length && <p className="text-sm text-muted">No release matches "{filter}".</p>}
      {!good.length && bad.length > 0 && !filter && <Note>{app.name} wouldn't take any of these by itself. The reasons are with each one.</Note>}
      <Group title={`${app.name} would take these`} want={want} rows={good} onPick={onPick} />
      <Group title={`${app.name} would skip these`} want={want} rows={bad} onPick={onPick} />
    </>
  );
}

function Group({ title, want, rows, onPick }: { title: string; want: Wanted; rows: Release[]; onPick: (r: Release) => void }) {
  if (!rows.length) return null;
  return (
    <section className="shrink-0">
      <h3 className="mb-1.5 text-xs font-medium text-faint">{title} · {rows.length}</h3>
      <ul className="divide-y divide-border rounded-xl border border-border" aria-label={title}>
        {rows.map((r) => (
          <li key={r.id} className="flex flex-wrap items-start gap-x-3 gap-y-2 px-3 py-2.5 sm:flex-nowrap">
            <div className="min-w-0 flex-1 basis-full sm:basis-0"><Facts r={r} want={want} /></div>
            {r.sent ? <Pill tone="ok">Sent</Pill>
              : <Button size="sm" variant={r.rejected ? "ghost" : "secondary"} className={r.rejected ? "-ms-3 sm:ms-0" : undefined} onClick={() => onPick(r)} aria-label={`Download ${r.title}${r.rejected ? " anyway" : ""}`}><Download /> {r.rejected ? "Download anyway" : "Download"}</Button>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Facts({ r, want }: { r: Release; want: Wanted }) {
  const holds = covers(r), what = holds && want.of.endsWith(holds) ? null : holds; // said already: it's just the episode asked for
  const few = r.protocol === "torrent" && r.seeders === 0;
  const bits: ReactNode[] = [...about(r).map((b) => b && <span className="whitespace-nowrap">{b}</span>), seeders(r) && <span className={cn("whitespace-nowrap", few && "text-warn")}>{seeders(r)}</span>, r.languages.join(", "),
    score(r) && <span title={r.formats.join(", ") || undefined}>{score(r)}{r.formats.length ? ` (${r.formats.join(", ")})` : ""}</span>].filter(Boolean);
  return (
    <>
      <p className="text-sm [overflow-wrap:anywhere]"><FileName name={r.title} /></p>
      <p className="mt-0.5 text-xs leading-5 text-muted tabular">
        {r.quality && <><Pill>{r.quality}</Pill> </>}{what && <><Pill tone="info">{what}</Pill> </>}
        {bits.map((b, i) => <span key={i}>{i > 0 && " · "}{b}</span>)}
      </p>
      {r.rejections.length > 0 && <ul className="mt-1.5 space-y-0.5 text-xs text-warn" aria-label="Why it would be skipped">{r.rejections.map((x) => <li key={x} className="break-words">{x}</li>)}</ul>}
    </>
  );
}

/** One question before anything is sent. For a release the app would skip it says why once more, and what that can lead to. */
function Ask({ app, r, want, title, busy, onClose, onConfirm }: { app: Integration; r: Release; want: Wanted; title: string; busy: boolean; onClose: () => void; onConfirm: () => void }) {
  const show = app.type === "sonarr", n = replaces(r, want), files = n > 1 ? `the ${n} files you have` : "the file you have";
  return (
    <ConfirmDialog open wide onOpenChange={(o) => !o && !busy && onClose()} busy={busy} onConfirm={onConfirm}
      title={r.rejected ? `${app.name} would skip this release. Download it anyway?` : `Download this release for ${want.of}?`} confirmLabel={r.rejected ? "Download anyway" : "Download"}
      description={busy ? `${app.name} is sending it to your download client…` : `${app.name} sends it to your download client${r.other_title || (r.rejected && n) ? "." : ` and imports it when it's finished.${n ? ` It then replaces ${files}.` : ""}`}`}>
      <div className="flex max-h-[50vh] flex-col gap-4 overflow-y-auto scrollbar-thin">
        <div className="rounded-xl border border-border px-3 py-2.5"><Facts r={r} want={want} /></div>
        {r.other_title && <Note>{app.name} reads this as another {show ? "show" : "movie"} than {title}, so that's where it would go.</Note>}
        {r.rejected && !r.other_title && n > 0 && <Note>Once it's downloaded, {app.name} only replaces {files} if it sees this as an upgrade. If it doesn't, you'll find it under Needs attention, to import by hand.</Note>}
      </div>
    </ConfirmDialog>
  );
}
