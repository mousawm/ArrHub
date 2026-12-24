import { useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarClock, ChevronDown, CircleArrowUp, CircleCheck, CircleX, Download, FileX, Lock, MoreHorizontal, Plus, RefreshCw, Search, SlidersHorizontal, TextSearch, Trash2, TriangleAlert, Upload } from "lucide-react";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import type { ArrCopy, MediaRef, Timeline, TimelineStep } from "@/lib/crossapp";
import { parseTitleParam, titleParam } from "@/lib/discover";
import { downloadLabel, episodeState, gapsOf, langState, refreshJourney, seasonsOf, shownSteps, swapOf, unitOfEpisode, useCoverage, videoOfEpisode, type Coverage, type Episode, type Season, type Unit } from "@/lib/journey";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { Reasons } from "@/components/Reasons";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes } from "@/lib/utils";
import { ItemDrawer } from "@/pages/apps/arr/ItemDrawer";
import { TitlePanel } from "@/pages/discover/TitlePanel";
import { LangBadges, SeasonLangs, useCoverageActions, WhatsMissing } from "./Coverage";
import { DeleteFilesDialog } from "./DeleteFiles";
import { askText, GetMovieDialog, useGetMissing, type Ask, type Kind } from "./GetMissing";
import { ManagePanel } from "./Manage";
import { wantEpisode, wantSeason, type Wanted } from "./Releases";
import { ReleaseWindow, type ReleaseAsk } from "./ReplaceFile";
import { UploadSubtitlesDialog } from "./UploadSubtitles";

/** What the title has on disk and what it's missing, per Sonarr/Radarr copy, with a way to ask for the rest. */
export function LibraryContents({ t, kind }: { t: Timeline; kind: Kind }) {
  const integrations = useIntegrations().data ?? [];
  const copies = t.meta.arr_items ?? [];
  const arrName = kind === "movie" ? "Radarr" : "Sonarr";
  const title = t.meta.title ?? "this title";
  if (!copies.length) return <NotInLibrary r={{ ...t.ref, type: kind }} title={title} arrName={arrName} />;
  return (
    <section className="space-y-4" aria-label="In your library">
      {copies.map((c) => {
        const app = integrations.find((i) => i.id === c.id);
        if (!app) return null;
        return kind === "series"
          ? <SeriesContents key={c.id} app={app} copy={c} title={title} showApp={copies.length > 1} />
          : <MovieContents key={c.id} app={app} copy={c} title={title} coming={shownSteps(t.steps).find((s) => s.queue && s.app?.id === c.id)} showApp={copies.length > 1} />;
      })}
    </section>
  );
}

/** Nothing tracks it yet: ask for it here, the way Discover does. */
function NotInLibrary({ r, title, arrName }: { r: MediaRef; title: string; arrName: string }) {
  const [asking, setAsking] = useState<string | null>(null);
  const qc = useQueryClient();
  const own = r.tmdb || r.tvdb ? titleParam({ type: r.type, tmdb: r.tmdb ?? null, tvdb: r.tvdb ?? null }) : null;
  return (
    <Card className="p-5">
      <h2 className="text-base font-semibold">In your library</h2>
      <p className="mt-1 text-sm text-muted">{title} isn't in {arrName} yet, so there's nothing on disk.{!own && ` Add it in ${arrName} to start its journey.`}</p>
      {own && <Button size="sm" className="mt-3" onClick={() => setAsking(own)}><Plus /> Request it</Button>}
      <TitlePanel r={parseTitleParam(asking)} onClose={() => { setAsking(null); refreshJourney(qc); }} onOpen={setAsking} />
    </Card>
  );
}

function Heading({ app, itemId, title, showApp, children }: { app: Integration; itemId: number; title: string; showApp: boolean; children?: React.ReactNode }) {
  const meta = useConnectorMap();
  const [manage, setManage] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <h2 className="me-auto flex items-center gap-2 text-base font-semibold">
        In your library
        {showApp && <span className="inline-flex items-center gap-1.5 text-sm font-normal text-muted"><AppIcon icon={meta[app.type]?.icon ?? ""} accent={app.accent} size="xs" />{app.name}</span>}
      </h2>
      {!isReadOnly(app) && (
        <div className="-ms-3 flex flex-wrap items-center gap-2 sm:ms-0"> {/* on a phone they go below the heading together, in line with it */}
          <Button size="sm" variant="ghost" onClick={() => setManage(true)}><SlidersHorizontal /> Manage</Button>
          {children}
        </div>
      )}
      {isReadOnly(app) && <Pill><Lock className="size-3" /> Read-only</Pill>}
      {manage && <ManagePanel app={app} itemId={itemId} title={title} onClose={() => setManage(false)} />}
      <span className="sr-only">{title}</span>
    </div>
  );
}

// ---- shows: seasons and episodes -----------------------------------------------------------------------------
/** Episodes worth asking for: aired but missing, or not aired and nobody's watching for them yet. */
const askable = (e: Episode) => { const s = episodeState(e); return s === "missing" || (s === "upcoming" && !e.monitored); };

function SeriesContents({ app, copy, title, showApp }: { app: Integration; copy: ArrCopy; title: string; showApp: boolean }) {
  const q = useApp<Episode[]>(app.id, `library/${copy.item_id}/episodes`, { refetchMs: 30_000 });
  const seasons = useMemo(() => seasonsOf(Array.isArray(q.data) ? q.data : []), [q.data]);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState<(Ask & { eps: Episode[] }) | null>(null);
  const [del, setDel] = useState<{ of: string; episodeIds?: number[] } | null>(null);
  const [release, setRelease] = useState<ReleaseAsk | null>(null);
  const ask = useGetMissing(app, copy.item_id, "series");
  const ro = isReadOnly(app);
  const regular = seasons.filter((s) => s.season > 0);
  const all = regular.flatMap((s) => s.episodes);
  const total = { have: sum(regular, "have"), missing: sum(regular, "missing"), downloading: sum(regular, "downloading"), upcoming: sum(regular, "upcoming"), episodes: all.length };
  const upgrading = all.filter((e) => e.has_file && e.download).length;
  const wantAll = all.filter(askable);
  const busy = (a: Partial<Ask>) => ask.isPending && ask.variables?.label === a.label;
  const request = (a: Ask, eps: Episode[]) => (eps.length > 1 || !copy.monitored ? setConfirm({ ...a, eps }) : ask.mutate(a));
  const toggle = (n: number) => setOpen((o) => { const x = new Set(o); if (x.has(n)) x.delete(n); else x.add(n); return x; });
  const cov = useCoverage("series", app.id, copy.item_id);
  const actions = useCoverageActions(cov.data, "series", copy.item_id, title);
  const units = useMemo(() => seasons.flatMap((s) => s.episodes.map(unitOfEpisode)), [seasons]);
  const gaps = useMemo(() => gapsOf(units, cov.data), [units, cov.data]);
  const [onlyGaps, setOnlyGaps] = useState(false);
  const [upload, setUpload] = useState(false);
  const videos = useMemo(() => seasons.flatMap((s) => s.episodes.map(videoOfEpisode)), [seasons]);
  const hasGap = (e: Episode) => askable(e) || episodeState(e) === "downloading" || hasLangGap(cov.data, unitOfEpisode(e));

  if (q.isLoading) return <Card className="space-y-3 p-5"><Skeleton className="h-6 w-48" /><Skeleton className="h-10" /><Skeleton className="h-10" /></Card>;
  if (q.isError) {
    return (
      <Card className="p-5">
        <Heading app={app} itemId={copy.item_id} title={title} showApp={showApp} />
        <p className="mt-2 flex items-center gap-2 text-sm text-muted"><TriangleAlert className="size-4 text-warn" /> Couldn't load the episodes from {app.name}: {appErr(q.error)}
          <Button size="sm" variant="ghost" onClick={() => q.refetch()}><RefreshCw /> Retry</Button></p>
      </Card>
    );
  }
  const allLabel = `everything ${title} is missing`;
  return (
    <Card className="p-5">
      <Heading app={app} itemId={copy.item_id} title={title} showApp={showApp}>
        {!ro && all.concat(seasons.find((s) => s.season === 0)?.episodes ?? []).some((e) => e.has_file) && (
          <Button size="sm" variant="ghost" onClick={() => setDel({ of: title })}><Trash2 /> Delete all files</Button>
        )}
      </Heading>
      <p className="mt-1 text-sm text-muted">
        <span className="font-medium text-fg">{total.have} of {total.episodes}</span> episodes on disk
        {total.missing > 0 && <> · <span className="text-warn">{total.missing} missing</span></>}
        {total.downloading > 0 && <> · <span className="text-sky-500">{total.downloading} downloading</span></>}
        {upgrading > 0 && <> · <span className="text-sky-500">{upgrading} upgrading</span></>}
        {total.upcoming > 0 && <> · {total.upcoming} not aired yet</>}
        {!copy.monitored && <> · the series isn't monitored</>}
      </p>
      <div className="mt-4">
        <WhatsMissing kind="series" units={units} gaps={gaps} cov={cov.data} actions={actions}
          video={{ units: wantAll.filter((e) => e.aired).map(unitOfEpisode), later: wantAll.filter((e) => !e.aired).length, downloading: total.downloading,
            action: !ro && wantAll.length > 0 && (
              <Button size="sm" onClick={() => request({ label: allLabel, episode_ids: wantAll.map((e) => e.id) }, wantAll)} disabled={busy({ label: allLabel })}>
                <Search /> Get all missing ({wantAll.length})
              </Button>
            ) }}>
          {actions.can.search && videos.some((v) => v.hasFile) && <UploadButton onClick={() => setUpload(true)} />}
        </WhatsMissing>
      </div>
      {seasons.length > 0 && (
        <div className="mt-4 flex items-center justify-end">
          <Segmented label="Episodes to show" value={onlyGaps ? "gaps" : "all"} onChange={(v) => setOnlyGaps(v === "gaps")} className="text-xs"
            options={[{ value: "all", label: "All episodes" }, { value: "gaps", label: "Only what's missing" }]} />
        </div>
      )}
      {seasons.length === 0 ? <p className="mt-4 text-sm text-muted">{app.name} doesn't list any episodes for this show yet.</p> : (
        <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
          {seasons.map((s) => {
            const want = s.episodes.filter(askable);
            const label = `${title} ${s.season === 0 ? "specials" : `season ${s.season}`}`;
            const shown = onlyGaps ? s.episodes.filter(hasGap) : s.episodes;
            if (onlyGaps && !shown.length) return null;
            const isOpen = onlyGaps || open.has(s.season);
            return (
              <li key={s.season}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5">
                  <button type="button" onClick={() => toggle(s.season)} aria-expanded={isOpen} className="flex min-w-0 flex-1 basis-full items-center gap-3 text-start sm:basis-0">
                    <ChevronDown className={cn("size-4 shrink-0 text-muted transition-transform", !isOpen && "-rotate-90 rtl:rotate-90")} />
                    <span className="w-20 shrink-0 text-sm font-medium">{s.season === 0 ? "Specials" : `Season ${s.season}`}</span>
                    <Bar value={s.episodes.length ? (100 * s.have) / s.episodes.length : 0} accent={s.missing ? "var(--color-warn)" : "var(--color-ok)"} label={`${label} on disk`} className="hidden max-w-48 lg:block" />
                    <SeasonLangs units={s.episodes.map(unitOfEpisode)} cov={cov.data} />
                    <SeasonCounts s={s} />
                  </button>
                  {!ro && want.length > 0 && (
                    <Button size="sm" variant="secondary" className="ms-auto" onClick={() => request({ label, episode_ids: want.map((e) => e.id), season: s.season }, want)} disabled={busy({ label })}
                      aria-label={`Get missing episodes of ${s.season === 0 ? "the specials" : `season ${s.season}`}`}>
                      <Search /> Get missing ({want.length})
                    </Button>
                  )}
                  {!ro && s.have > 0 && (
                    <Button size="icon-sm" variant="ghost" className={cn(!want.length && "ms-auto")} aria-label={`Delete the files of ${s.season === 0 ? "the specials" : `season ${s.season}`}`}
                      onClick={() => setDel({ of: label, episodeIds: s.episodes.filter((e) => e.has_file).map((e) => e.id) })}><Trash2 /></Button>
                  )}
                  {!ro && <ReleaseMenu want={wantSeason(s, title)} className={cn(!want.length && !s.have && "ms-auto")} onAsk={setRelease} />}
                </div>
                {isOpen && (
                  <ul className="border-t border-border/70 bg-bg-subtle/30" aria-label={s.season === 0 ? "Specials" : `Season ${s.season} episodes`}>
                    {shown.map((e) => <EpisodeRow key={e.id} e={e} app={app.name} title={title} canAsk={!ro} busy={busy({ label: code(e, title) })}
                      badges={<LangBadges unit={unitOfEpisode(e)} cov={cov.data} actions={actions} />}
                      onAsk={() => request({ label: code(e, title), episode_ids: [e.id] }, [e])}
                      onDelete={() => setDel({ of: code(e, title), episodeIds: [e.id] })} onRelease={setRelease} />)}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {confirm && (
        <ConfirmDialog open onOpenChange={(o) => !o && setConfirm(null)} title={`Ask ${app.name} for ${confirm.label}?`} confirmLabel="Get them"
          description={askText(app.name, confirm.eps, !copy.monitored)}
          diff={[
            { field: "Search now", from: "–", to: `${confirm.eps.filter((e) => e.aired).length} episode(s)` },
            ...(confirm.eps.some((e) => !e.monitored) ? [{ field: "Monitor episodes", from: "–", to: `${confirm.eps.filter((e) => !e.monitored).length} more` }] : []),
            ...(!copy.monitored ? [{ field: "Series monitored", from: "No", to: "Yes" }] : []),
          ]}
          busy={ask.isPending} onConfirm={() => { const { eps: _eps, ...a } = confirm; ask.mutate(a, { onSettled: () => setConfirm(null) }); }} />
      )}
      {del && <DeleteFilesDialog app={app} itemId={copy.item_id} title={title} {...del} onClose={() => setDel(null)} />}
      <ReleaseWindow app={app} itemId={copy.item_id} title={title} ask={release} onAsk={setRelease} />
      {upload && cov.data && actions.bazarr && <UploadSubtitlesDialog bazarr={actions.bazarr} cov={cov.data} kind="series" itemId={copy.item_id} title={title} videos={videos} onClose={() => setUpload(false)} />}
    </Card>
  );
}

const UploadButton = ({ onClick }: { onClick: () => void }) => <Button size="sm" variant="ghost" className="ms-auto" onClick={onClick}><Upload /> Upload subtitles</Button>;

/** An episode on disk still missing a subtitle language (or whose translation failed). */
const hasLangGap = (cov: Coverage | undefined, u: Unit) =>
  !!cov && u.hasFile && cov.languages.some((l) => ["missing", "failed"].includes(langState(cov.items[u.key], l.code).state));

const sum = (ss: Season[], k: "have" | "missing" | "downloading" | "upcoming") => ss.reduce((n, s) => n + s[k], 0);
const pad = (n: number) => String(n).padStart(2, "0");
const code = (e: Episode, title?: string) => `${title ? `${title} ` : ""}S${pad(e.season)}E${pad(e.episode)}`;

function SeasonCounts({ s }: { s: Season }) {
  return (
    <span className="ms-auto flex min-w-0 flex-wrap items-center justify-end gap-x-2 whitespace-nowrap text-xs tabular text-muted">
      <span><span className="font-medium text-fg">{s.have}</span>/{s.episodes.length}</span>
      {s.missing > 0 && <span className="text-warn">{s.missing} missing</span>}
      {s.downloading > 0 && <span className="text-sky-500">{s.downloading} downloading</span>}
      {s.upcoming > 0 && <span>{s.upcoming} upcoming</span>}
    </span>
  );
}

const episodeDownload = (d: NonNullable<Episode["download"]>, upgrade: boolean) => downloadLabel({
  attention: d.attention, waiting: d.state === "importPending" || ["queued", "paused", "delay"].includes(d.status ?? ""),
  importing: d.state === "importPending" || d.state === "importing" || (d.progress ?? 0) >= 100, progress: d.progress, upgrade, to: d.quality,
});

/** What can be done about the release of a season or an episode. A single file can be replaced, a season's are done one at a time. */
function ReleaseMenu({ want, className, onAsk }: { want: Wanted; className?: string; onAsk: (a: ReleaseAsk) => void }) {
  const picked = useRef<ReleaseAsk["do"] | null>(null); // its window opens once the menu is gone and the button has the focus again, to get it back afterwards
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild><Button size="icon-sm" variant="ghost" className={className} aria-label={`Actions for ${want.of}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
      <DropdownMenuContent onCloseAutoFocus={() => { const act = picked.current; picked.current = null; if (act) setTimeout(() => onAsk({ do: act, want })); }}>
        <DropdownMenuItem onSelect={() => { picked.current = "choose"; }}><TextSearch /> Choose a release…</DropdownMenuItem>
        {want.have === true && <DropdownMenuItem onSelect={() => { picked.current = "replace"; }}><FileX /> Replace a bad file…</DropdownMenuItem>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function EpisodeRow({ e, app, title, canAsk, busy, onAsk, onDelete, onRelease, badges }: { e: Episode; app: string; title: string; canAsk: boolean; busy: boolean; onAsk: () => void; onDelete: () => void; onRelease: (a: ReleaseAsk) => void; badges?: React.ReactNode }) {
  const st = episodeState(e);
  const date = e.air_date ? new Date(e.air_date).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : null;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 ps-4 text-sm sm:ps-10">
      <span className="w-10 shrink-0 font-mono text-xs text-faint">E{pad(e.episode)}</span>
      <span className="min-w-[9rem] flex-1">
        <span className="block truncate">{e.title || "TBA"}</span>
        <span className="block text-xs text-faint">{date ?? "No air date yet"}{!e.monitored && !e.has_file ? " · not monitored" : ""}</span>
      </span>
      {badges}
      {st === "have" && <span className="flex items-center gap-1.5 text-xs text-ok"><CircleCheck className="size-3.5" />{[e.quality, e.size ? formatBytes(e.size) : null].filter(Boolean).join(" · ") || "On disk"}</span>}
      {st === "have" && e.download && (
        <span className={cn("flex items-center gap-1.5 text-xs", e.download.attention ? "text-warn" : "text-sky-500")}><CircleArrowUp className="size-3.5" />
          {episodeDownload(e.download, true)}</span>
      )}
      {st === "downloading" && e.download && (
        <span className={cn("flex items-center gap-1.5 text-xs", e.download.attention ? "text-warn" : "text-sky-500")}>
          {e.download.attention ? <TriangleAlert className="size-3.5" /> : <Download className="size-3.5" />}
          {episodeDownload(e.download, false)}
        </span>
      )}
      {st === "missing" && <span className="flex items-center gap-1.5 text-xs text-warn"><CircleX className="size-3.5" />Missing</span>}
      {st === "upcoming" && <span className="flex items-center gap-1.5 text-xs text-muted"><CalendarClock className="size-3.5" />{e.monitored ? "Grabbed when it airs" : "Not aired yet"}</span>}
      {canAsk && (
        <span className="ms-auto flex items-center gap-x-3">
          {askable(e) && <Button size="sm" variant="ghost" onClick={onAsk} disabled={busy} aria-label={`Get ${code(e, title)}`}><Search /> Get</Button>}
          {e.has_file && <Button size="icon-sm" variant="ghost" onClick={onDelete} aria-label={`Delete the file of ${code(e, title)}`}><Trash2 /></Button>}
          <ReleaseMenu want={wantEpisode(e, title)} onAsk={onRelease} />
        </span>
      )}
      {e.download?.attention && <Reasons reasons={e.download.reasons} app={app} tone="warn" className="basis-full sm:ps-[3.25rem]" />}
    </li>
  );
}

/** The file on its way. On an upgrade it's right under the file it replaces, and laid out the same. */
function NewFile({ step }: { step: TimelineStep }) {
  const failed = step.state === "failed", swap = swapOf(step), Icon = failed ? TriangleAlert : swap ? CircleArrowUp : Download;
  const what = swap?.next ?? [step.queue?.quality, step.queue?.size ? formatBytes(step.queue.size) : null].filter(Boolean).join(" · ");
  return (
    <div className={cn("mt-2 flex items-start gap-3 rounded-xl border p-3 text-sm", !swap && "mt-3", failed ? "border-warn/30 bg-warn/5" : "border-sky-500/30 bg-sky-500/5")}>
      <Icon className={cn("mt-0.5 size-4 shrink-0", failed ? "text-warn" : "text-sky-500")} />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{[swap ? "New file" : "On its way", what].filter(Boolean).join(" · ")}</p>
        {step.release && <p className="mt-0.5 break-all font-mono text-xs text-muted">{step.release}</p>}
        <p className="mt-1 text-xs text-muted"><span className={failed ? "text-warn" : "text-sky-500"}>{downloadLabel({ ...step, attention: failed, waiting: step.state === "waiting", upgrade: false })}</span> · {swap ? "replaces the file above" : "in your library"} once it's imported</p>
        {step.state === "active" && !step.importing && step.progress != null && <Bar value={step.progress} accent="#0ea5e9" label="New file progress" className="mt-2" />}
      </div>
    </div>
  );
}

// ---- movies: the file, or what's missing ------------------------------------------------------------------------
interface MovieDetail {
  id: number; title: string; monitored: boolean; has_file: boolean; available?: boolean | null; size: number | null; file_quality?: string | null;
  file_resolution?: string | null; file_path?: string | null; in_cinemas?: string | null; digital_release?: string | null; physical_release?: string | null; profile?: string | null;
}

function MovieContents({ app, copy, title, showApp, coming }: { app: Integration; copy: ArrCopy; title: string; showApp: boolean; coming?: TimelineStep }) {
  const q = useApp<MovieDetail>(app.id, `library/${copy.item_id}`, { refetchMs: 60_000 });
  const ask = useGetMissing(app, copy.item_id, "movie");
  const [details, setDetails] = useState(false);
  const [del, setDel] = useState(false);
  const [release, setRelease] = useState<ReleaseAsk | null>(null);
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const cov = useCoverage("movie", app.id, copy.item_id);
  const actions = useCoverageActions(cov.data, "movie", copy.item_id, title);
  const unit: Unit = { key: "movie", label: title, hasFile: !!q.data?.has_file };
  const gaps = gapsOf([unit], cov.data);
  const [upload, setUpload] = useState(false);
  const videos = useMemo(() => [{ key: "movie", label: title, hasFile: !!q.data?.has_file, file: q.data?.file_path ?? null }], [title, q.data]);
  const ro = isReadOnly(app);
  const d = q.data;
  if (q.isLoading) return <Card className="space-y-3 p-5"><Skeleton className="h-6 w-48" /><Skeleton className="h-10" /></Card>;
  if (q.isError || !d) {
    return (
      <Card className="p-5">
        <Heading app={app} itemId={copy.item_id} title={title} showApp={showApp} />
        <p className="mt-2 flex items-center gap-2 text-sm text-muted"><TriangleAlert className="size-4 text-warn" /> Couldn't load it from {app.name}: {appErr(q.error)}
          <Button size="sm" variant="ghost" onClick={() => q.refetch()}><RefreshCw /> Retry</Button></p>
      </Card>
    );
  }
  const released = d.available !== false;
  const want: Wanted = { of: title, have: d.has_file };
  const when = [["In cinemas", d.in_cinemas], ["Digital", d.digital_release], ["Physical", d.physical_release]].filter(([, v]) => v) as [string, string][];
  const go = () => (d.monitored ? ask.mutate({ label: title }) : setConfirm(true));
  return (
    <Card className="p-5">
      <Heading app={app} itemId={copy.item_id} title={title} showApp={showApp}>
        {!ro && !d.has_file && !coming && (
          <Button size="sm" onClick={go} disabled={ask.isPending}>
            <Search /> {released ? "Search for it now" : "Monitor it"}
          </Button>
        )}
        {!ro && <Button size="sm" variant="ghost" onClick={() => setRelease({ do: "choose", want })}><TextSearch /> Choose a release</Button>}
        {!ro && d.has_file && <Button size="sm" variant="ghost" onClick={() => setRelease({ do: "replace", want })}><FileX /> Replace a bad file</Button>}
        {!ro && d.has_file && <Button size="sm" variant="ghost" onClick={() => setDel(true)}><Trash2 /> Delete file</Button>}
      </Heading>
      {d.has_file ? (
        <div className="mt-3 flex items-start gap-3 rounded-xl border border-ok/30 bg-ok/5 p-3 text-sm">
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" />
          <div className="min-w-0">
            <p className="font-medium">On disk{d.file_quality ? ` · ${d.file_quality}` : ""}{d.file_resolution ? ` · ${d.file_resolution}` : ""}{d.size ? ` · ${formatBytes(d.size)}` : ""}</p>
            {d.file_path && <p className="mt-0.5 break-all font-mono text-xs text-muted">{d.file_path}</p>}
          </div>
          <span className="ms-auto"><LangBadges unit={unit} cov={cov.data} actions={actions} /></span>
        </div>
      ) : coming ? <NewFile step={coming} /> : (
        <div className={cn("mt-3 flex items-start gap-3 rounded-xl border p-3 text-sm", released ? "border-warn/30 bg-warn/5" : "border-border bg-bg-subtle/40")}>
          {released ? <CircleX className="mt-0.5 size-4 shrink-0 text-warn" /> : <CalendarClock className="mt-0.5 size-4 shrink-0 text-muted" />}
          <div>
            <p className="font-medium">{released ? "Missing: no file yet" : "Not released yet"}</p>
            <p className="mt-0.5 text-muted">
              {released
                ? (d.monitored ? `${app.name} is watching for a release that fits the ${d.profile ?? "quality"} profile. Search now to look straight away.` : `It isn't monitored, so ${app.name} won't look for it on its own.`)
                : (d.monitored ? `${app.name} grabs it once it's released.` : `It isn't monitored, so ${app.name} won't grab it when it's released.`)}
            </p>
            {when.length > 0 && <p className="mt-1 text-xs text-faint">{when.map(([k, v]) => `${k}: ${new Date(v).toLocaleDateString()}`).join(" · ")}</p>}
          </div>
        </div>
      )}
      {d.has_file && coming?.upgrade && <NewFile step={coming} />}
      {d.has_file && <div className="mt-3"><WhatsMissing kind="movie" units={[unit]} gaps={gaps} cov={cov.data} actions={actions}>{actions.can.search && <UploadButton onClick={() => setUpload(true)} />}</WhatsMissing></div>}
      <p className="mt-3 text-xs text-faint">
        <button type="button" onClick={() => setDetails(true)} className="hover:text-fg hover:underline">Details and more actions</button>
      </p>
      {del && <DeleteFilesDialog app={app} itemId={copy.item_id} title={title} of={title} onClose={() => setDel(false)} />}
      <ReleaseWindow app={app} itemId={copy.item_id} title={title} ask={release} onAsk={setRelease} />
      {upload && cov.data && actions.bazarr && <UploadSubtitlesDialog bazarr={actions.bazarr} cov={cov.data} kind="movie" itemId={copy.item_id} title={title} videos={videos} onClose={() => setUpload(false)} />}
      {details && <ItemDrawer app={app} id={copy.item_id} onClose={() => { setDetails(false); refreshJourney(qc); }} />}
      {confirm && <GetMovieDialog app={app} itemId={copy.item_id} title={title} released={released} onClose={() => setConfirm(false)} />}
    </Card>
  );
}
