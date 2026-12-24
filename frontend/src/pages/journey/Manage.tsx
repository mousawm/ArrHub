import { useId, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FileX, Loader2, RefreshCw, RotateCcw, TextSearch, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr, nativeItemUrl, useApp } from "@/lib/apps";
import { refreshJourney, seasonsOf, type Episode } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { formatBytes } from "@/lib/utils";
import { ItemCommands } from "@/pages/apps/arr/ItemCommands";
import { seasonName } from "./GetMissing";
import { wantEpisode, wantSeason, type Wanted } from "./Releases";
import { ReleaseWindow, type ReleaseAsk } from "./ReplaceFile";

/** `on` is the season's own switch in Sonarr, `monitored` how many of its episodes have theirs on. */
export interface ManagedSeason { season: number; on: boolean; episodes: number; have: number; monitored: number }
export interface Managed {
  id: number; title: string; year: number | null; monitored: boolean; profile_id: number | null; profiles: { id: number; name: string }[]; season_list: ManagedSeason[];
  path?: string | null; size?: number | null; network?: string | null; studio?: string | null; runtime?: number | null; slug?: string | null; tmdb_id?: number | null;
  has_file?: boolean; file_quality?: string | null;
}
/** Only what was touched. A season that's set gets all its episodes set. */
interface Draft { profile?: number; monitored?: boolean; seasons: Record<number, boolean> }
const NOTHING: Draft = { seasons: {} };

const isOn = (s: ManagedSeason) => s.on || s.monitored > 0;
const isPart = (s: ManagedSeason) => isOn(s) && !(s.on && s.monitored === s.episodes);
const partText = (s: ManagedSeason) => (s.monitored < s.episodes ? `${s.episodes - s.monitored} not monitored` : "new episodes not monitored");

interface Changes { count: number; rows: DiffRow[]; body: { profile_id?: number; monitored?: boolean; seasons?: Record<number, boolean> } }
/** What the draft changes compared with what's there now: to show, and to send. */
function changesOf(m: Managed, d: Draft): Changes {
  const rows: DiffRow[] = [], body: Changes["body"] = {};
  const profile = (id: number | null) => m.profiles.find((p) => p.id === id)?.name ?? "Unknown";
  if (d.profile !== undefined && d.profile !== m.profile_id) {
    rows.push({ field: "Quality profile", from: profile(m.profile_id), to: profile(d.profile) });
    body.profile_id = d.profile;
  }
  if (d.monitored !== undefined && d.monitored !== m.monitored) {
    rows.push({ field: "Monitored", from: m.monitored ? "Yes" : "No", to: d.monitored ? "Yes" : "No" });
    body.monitored = d.monitored;
  }
  let count = rows.length;
  const runs: { first: number; last: number; from: string; to: string }[] = []; // seasons in a row that change the same way are one line
  for (const s of m.season_list) {
    const want = d.seasons[s.season], prev = runs.at(-1);
    if (want === undefined || (want === isOn(s) && !(want && isPart(s)))) continue;
    const from = isPart(s) ? `Partly: ${partText(s)}` : isOn(s) ? "Monitored" : "Not monitored", to = want ? "Monitored" : "Not monitored";
    if (prev && prev.last === s.season - 1 && prev.from === from && prev.to === to) prev.last = s.season;
    else runs.push({ first: s.season, last: s.season, from, to });
    (body.seasons ??= {})[s.season] = want;
    count++;
  }
  rows.push(...runs.map((r) => ({ field: r.first === r.last ? seasonName(r.first) : `Seasons ${r.first}–${r.last}`, from: r.from, to: r.to })));
  return { count, rows, body };
}

/** A side panel to change how Sonarr or Radarr looks after one title. Nothing changes until it's saved. */
export function ManagePanel({ app, itemId, title, onClose }: { app: Integration; itemId: number; title: string; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useApp<Managed>(app.id, `library/${itemId}/manage`);
  const [draft, setDraft] = useState(NOTHING);
  const [ask, setAsk] = useState<"save" | "leave" | null>(null);
  const m = q.data, { count, rows, body }: Changes = m ? changesOf(m, draft) : { count: 0, rows: [], body: {} };
  const save = useMutation({
    mutationFn: () => api<{ warning: string | null }>(`/api/apps/${app.id}/library/${itemId}/manage`, { method: "POST", json: { ...body, label: title } }),
    onMutate: () => setAsk(null),
    onSuccess: (r) => (r.warning ? toast.warning(`${title} is only partly saved`, { description: r.warning }) : toast.success(`Saved the changes to ${title}`)),
    onError: (e) => toast.error(`Couldn't save the changes to ${title}`, { description: appErr(e) }),
    onSettled: async (r) => {
      refreshJourney(qc);
      await qc.invalidateQueries({ queryKey: ["app", app.id] });
      if (r && !r.warning) setDraft(NOTHING); // what didn't work stays there to try again
    },
  });
  const changes = `${count} change${count === 1 ? "" : "s"}`;
  const about = m && [app.name, m.network || m.studio, m.runtime ? `${m.runtime} min` : null, m.size ? `${formatBytes(m.size)} on disk` : null].filter(Boolean).join(" · ");
  return (
    <Dialog open onOpenChange={(o) => { if (!o) { if (count && !save.isPending) setAsk("leave"); else onClose(); } }}>
      <DialogContent side="end" title={<>Manage {title}{m?.year ? <span className="font-normal text-faint"> ({m.year})</span> : null}</>} description={about}>
        {q.isError && !m ? (
          <div className="p-6"><EmptyState icon={TriangleAlert} title="Couldn't load this title" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState></div>
        ) : !m ? (
          <div className="space-y-4 p-6" role="status" aria-label="Loading"><Skeleton className="h-16 rounded-xl" /><Skeleton className="h-10 rounded-xl" /><Skeleton className="h-40 rounded-xl" /></div>
        ) : (
          <>
            <Settings app={app} m={m} draft={draft} setDraft={setDraft} busy={save.isPending} changed={count > 0} />
            <div className="sticky bottom-0 flex items-center gap-3 border-t border-border bg-elevated/95 px-6 py-4 backdrop-blur">
              <span className="flex-1 text-xs text-muted" role="status">{count ? `${changes} not saved yet` : "No changes"}</span>
              {count > 0 && <Button variant="ghost" disabled={save.isPending} onClick={() => setDraft(NOTHING)}><RotateCcw /> Discard</Button>}
              <Button variant="primary" disabled={!count || save.isPending} onClick={() => setAsk("save")}>{save.isPending && <Loader2 className="animate-spin" />} Save changes</Button>
            </div>
          </>
        )}
        <ConfirmDialog open={ask === "save"} onOpenChange={(o) => !o && setAsk(null)} title={`Save ${changes} to ${title}?`} diff={rows} confirmLabel="Save changes" onConfirm={() => save.mutate()}
          description={body.monitored || Object.values(body.seasons ?? {}).some(Boolean)
            ? `${app.name} picks up new releases from now on. It doesn't search for older ones by itself: use Search once this is saved.`
            : "Your files stay, and nothing is searched for."} />
        <ConfirmDialog open={ask === "leave"} onOpenChange={(o) => !o && setAsk(null)} title="Close without saving?" description={`${changes} to ${title} ${count === 1 ? "isn't" : "aren't"} saved yet.`}
          confirmLabel="Close without saving" destructive hold={false} onConfirm={onClose} />
      </DialogContent>
    </Dialog>
  );
}

function Settings({ app, m, draft, setDraft, busy, changed }: { app: Integration; m: Managed; draft: Draft; setDraft: (d: Draft) => void; busy: boolean; changed: boolean }) {
  const id = useId();
  const isSeries = app.type === "sonarr";
  const monitored = draft.monitored ?? m.monitored;
  const known = m.profiles.some((p) => p.id === m.profile_id);
  const set = (s: ManagedSeason, on: boolean) => {
    const seasons = { ...draft.seasons };
    if (on === isOn(s)) delete seasons[s.season]; else seasons[s.season] = on; // back to how it was isn't a change
    setDraft({ ...draft, seasons });
  };
  const left = m.season_list.filter((s) => s.season > 0 && (draft.seasons[s.season] ?? (isOn(s) && !isPart(s))) === false); // regular seasons that aren't, or won't be, monitored in full
  return (
    <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5 scrollbar-thin">
      <div className="space-y-1.5">
        <Label htmlFor={`${id}-profile`}>Quality profile</Label>
        <Select id={`${id}-profile`} aria-describedby={`${id}-profile-help`} disabled={busy} value={draft.profile ?? (known ? m.profile_id! : "")} onChange={(e) => setDraft({ ...draft, profile: Number(e.target.value) })}>
          {!known && <option value="" disabled>Unknown</option>}
          {m.profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select>
        <p id={`${id}-profile-help`} className="text-xs text-faint">Used for new downloads. A file you have is only replaced when the profile asks for a better one.</p>
      </div>

      <div className="flex items-start justify-between gap-4">
        <div>
          <Label htmlFor={`${id}-monitored`}>Monitored</Label>
          <p id={`${id}-monitored-help`} className="mt-0.5 text-xs text-faint">{app.name} looks for {isSeries ? "missing episodes" : "it"} and for better versions.</p>
        </div>
        <Switch id={`${id}-monitored`} aria-describedby={`${id}-monitored-help`} disabled={busy} checked={monitored} onCheckedChange={(v) => setDraft({ ...draft, monitored: v })} />
      </div>

      {m.season_list.length > 0 && (
        <section aria-labelledby={`${id}-seasons`}>
          <div className="flex min-h-8 items-center justify-between gap-3">
            <h3 id={`${id}-seasons`} className="text-sm font-semibold">Seasons to monitor</h3>
            {left.length > 1 && <Button size="sm" variant="ghost" disabled={busy} onClick={() => setDraft({ ...draft, seasons: { ...draft.seasons, ...Object.fromEntries(left.map((s) => [s.season, true])) } })}>Monitor every season</Button>}
          </div>
          {!monitored && <p className="mt-0.5 text-xs text-muted">{app.name} looks for none of them while the show itself isn't monitored.</p>}
          <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
            {m.season_list.map((s) => {
              const want = draft.seasons[s.season], name = seasonName(s.season), at = `${id}-${s.season}`;
              return (
                <li key={s.season} className="flex items-center gap-3 px-3">
                  <label htmlFor={at} className="flex min-w-0 flex-1 cursor-pointer flex-wrap items-baseline gap-x-3 py-2.5">
                    <span className="w-20 shrink-0 text-sm font-medium">{name}</span>
                    <span id={`${at}-about`} className="text-xs text-muted tabular">
                      {s.episodes ? `${s.have}/${s.episodes} on disk` : "No episodes yet"}{want === undefined && isPart(s) && <span className="text-amber-700 dark:text-warn"> · {partText(s)}</span>}
                    </span>
                  </label>
                  {want === undefined && isPart(s) && (
                    <Button size="sm" variant="ghost" disabled={busy} aria-label={`Monitor all of ${name}`} onClick={() => setDraft({ ...draft, seasons: { ...draft.seasons, [s.season]: true } })}>Monitor all</Button>
                  )}
                  <Switch id={at} aria-label={`${name} monitored`} aria-describedby={`${at}-about`} disabled={busy} checked={want ?? isOn(s)} onCheckedChange={(v) => set(s, v)} />
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <section aria-labelledby={`${id}-now`}>
        <h3 id={`${id}-now`} className="mb-2 text-sm font-semibold">Do now</h3>
        <ItemCommands app={app} id={m.id} title={m.title} />
        {changed && <p className="mt-2 text-xs text-muted">Save first: a search only covers what's saved.</p>}
      </section>

      <ReleaseSection app={app} m={m} />

      <section className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
        <p className="min-w-0 flex-1 basis-48 break-all font-mono text-xs text-muted"><span className="sr-only">Folder: </span>{m.path ?? "–"}</p>
        <Button size="sm" variant="ghost" className="-ms-3 sm:ms-0" asChild><a href={nativeItemUrl(app, m)} target="_blank" rel="noreferrer"><ExternalLink /> Open in {app.name}</a></Button>
      </section>
    </div>
  );
}

/** Pick a release by hand, or replace a bad file. For a show that's about one season or one episode, so that's asked first. */
function ReleaseSection({ app, m }: { app: Integration; m: Managed }) {
  const id = useId(), show = app.type === "sonarr";
  const q = useApp<Episode[]>(app.id, `library/${m.id}/episodes`, { enabled: show });
  const seasons = useMemo(() => seasonsOf(Array.isArray(q.data) ? q.data : []), [q.data]);
  const [season, setSeason] = useState<number | null>(null);
  const [episode, setEpisode] = useState<number | null>(null);
  const [ask, setAsk] = useState<ReleaseAsk | null>(null);
  const s = seasons.length === 1 ? seasons[0] : seasons.find((x) => x.season === season), e = s?.episodes.find((x) => x.id === episode);
  const want: Wanted | null = !show ? { of: m.title, have: !!m.has_file } : e ? wantEpisode(e, m.title) : s ? wantSeason(s, m.title) : null;
  const file = show ? e : { has_file: !!m.has_file, quality: m.file_quality, size: m.size }; // the one that could be replaced
  const about = file ? (file.has_file ? [file.quality, file.size ? formatBytes(file.size) : null].filter(Boolean).join(" · ") || "On disk" : "No file yet")
    : s ? `${s.have} of ${s.episodes.length} episodes on disk. To replace a file, pick its episode.` : q.isError ? `Couldn't load the episodes: ${appErr(q.error)}` : "Pick a season, or one episode in it.";
  if (show && q.data && !seasons.length) return null; // nothing to look for yet
  return (
    <section aria-labelledby={`${id}-release`}>
      <h3 id={`${id}-release`} className="text-sm font-semibold">Release</h3>
      <p id={`${id}-about`} className="mt-0.5 text-xs text-faint">{about}</p>
      {show && (
        <div className="mt-2 grid grid-cols-2 gap-2">
          <Select aria-label="Season" disabled={!seasons.length} value={s?.season ?? ""} onChange={(ev) => { setSeason(Number(ev.target.value)); setEpisode(null); }}>
            <option value="" disabled>Which season?</option>
            {seasons.map((x) => <option key={x.season} value={x.season}>{seasonName(x.season)}</option>)}
          </Select>
          <Select aria-label="Episode" disabled={!s} value={episode ?? ""} onChange={(ev) => setEpisode(ev.target.value ? Number(ev.target.value) : null)}>
            <option value="">{s?.season === 0 ? "All specials" : "Whole season"}</option>
            {s?.episodes.map((x) => <option key={x.id} value={x.id}>E{String(x.episode).padStart(2, "0")} · {x.title || "TBA"}</option>)}
          </Select>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" disabled={!want} aria-describedby={`${id}-about`} onClick={() => setAsk({ do: "choose", want: want! })}><TextSearch /> Choose a release</Button>
        <Button size="sm" disabled={!file?.has_file} aria-describedby={`${id}-about`} onClick={() => setAsk({ do: "replace", want: want! })}><FileX /> Replace a bad file</Button>
      </div>
      <ReleaseWindow app={app} itemId={m.id} title={m.title} ask={ask} onAsk={setAsk} />
    </section>
  );
}
