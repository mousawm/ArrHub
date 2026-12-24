import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr, followCommand, useApp } from "@/lib/apps";
import { episodeState, missingSummary, refreshJourney, seasonsOf, type Episode, type MissingResult } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Note } from "./DeleteTitle";

export type Kind = "movie" | "series";
export interface Ask { label: string; episode_ids?: number[]; season?: number }

/** Ask Sonarr/Radarr for what a title is missing: it's monitored, and searched for now when it's out. */
export function useGetMissing(app: Integration, itemId: number, kind: Kind) {
  const qc = useQueryClient();
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["app", app.id] }); refreshJourney(qc); };
  return useMutation({
    mutationFn: (a: Ask) => api<MissingResult>(`/api/apps/${app.id}/library/${itemId}/missing`, { method: "POST", json: a }),
    onSuccess: (r, a) => {
      toast.success(`Asked ${app.name} for ${a.label}`, { description: missingSummary(r, app.name, kind) });
      refresh();
      if (r.command) void followCommand(app, r.command, `Search for ${a.label}`).then(refresh);
    },
    onError: (e, a) => toast.error(`Couldn't ask for ${a.label}`, { description: appErr(e) }),
  });
}

export function askText(arr: string, eps: Episode[], seriesOff: boolean): string {
  const aired = eps.filter((e) => e.aired).length, later = eps.length - aired;
  const parts = [`${arr} will monitor ${eps.length === 1 ? "this episode" : `these ${eps.length} episodes`}${seriesOff ? " and turn monitoring on for the series" : ""}`];
  if (aired) parts.push(`then search your indexers now for the ${aired === 1 ? "one that has" : `${aired} that have`} aired`);
  const out = parts.join(", ") + ".";
  return later ? `${out} ${later === 1 ? "The one that hasn't aired yet is" : `The ${later} that haven't aired yet are`} grabbed once ${later === 1 ? "it airs" : "they air"}.` : out;
}

/** A movie nobody is looking for: monitor it, and search for it when it's out. */
export function GetMovieDialog({ app, itemId, title, released, onClose }: { app: Integration; itemId: number; title: string; released: boolean; onClose: () => void }) {
  const ask = useGetMissing(app, itemId, "movie");
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} title={`Ask ${app.name} for ${title}?`} confirmLabel={released ? "Monitor and search" : "Monitor"}
      description={released ? `${app.name} will monitor it and search your indexers now.` : `${app.name} will monitor it and grab it once it's released.`}
      diff={[{ field: "Monitored", from: "No", to: "Yes" }, ...(released ? [{ field: "Search now", from: "–", to: "Yes" }] : [])]}
      busy={ask.isPending} onConfirm={() => ask.mutate({ label: title }, { onSettled: onClose })} />
  );
}

export const seasonName = (n: number) => (n === 0 ? "Specials" : `Season ${n}`);
const episodes = (n: number) => `${n} episode${n === 1 ? "" : "s"}`;

/** Pick seasons of a show to get. `off`: the episodes nobody is looking for, where nothing is picked yet. Otherwise the missing ones, all picked. */
export function GetEpisodesDialog({ app, itemId, title, monitored, off, onClose }: { app: Integration; itemId: number; title: string; monitored: boolean; off: boolean; onClose: () => void }) {
  const q = useApp<Episode[]>(app.id, `library/${itemId}/episodes`);
  const ask = useGetMissing(app, itemId, "series");
  const [choice, setChoice] = useState<number[] | null>(off ? [] : null); // null: every season
  const rows = useMemo(() => seasonsOf(Array.isArray(q.data) ? q.data : []).map((s) => ({
    season: s.season, eps: s.episodes.filter((e) => episodeState(e) === "missing" && (off ? s.season > 0 && !(monitored && e.monitored) : e.monitored)),
  })).filter((s) => s.eps.length), [q.data, off, monitored]);
  const picked = rows.filter((r) => !choice || choice.includes(r.season)), eps = picked.flatMap((r) => r.eps);
  const pick = (season: number, on: boolean) => setChoice([...picked.map((r) => r.season).filter((s) => s !== season), ...(on ? [season] : [])]);
  const label = picked.length === 1 ? `${title} ${seasonName(picked[0].season).toLowerCase()}` : `${episodes(eps.length)} of ${title}`;
  const row = "flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-fg/[0.03]";
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} title={off ? `Which seasons of ${title} do you want?` : `Ask ${app.name} for what ${title} is missing?`}
      confirmLabel={eps.length ? `Get ${episodes(eps.length)}` : "Get them"} busy={ask.isPending || !eps.length}
      description={eps.length ? askText(app.name, eps, !monitored) : rows.length ? `${off ? `${app.name} isn't looking for these episodes. ` : ""}Pick the seasons you want.` : null}
      onConfirm={() => ask.mutate({ label, episode_ids: eps.map((e) => e.id), ...(picked.length === 1 ? { season: picked[0].season } : {}) }, { onSettled: onClose })}>
      {q.isLoading ? <div className="space-y-2" role="status" aria-label="Loading the episodes"><Skeleton className="h-10 rounded-xl" /><Skeleton className="h-10 rounded-xl" /></div>
        : q.isError ? <Note>{appErr(q.error)}</Note>
        : !rows.length ? <p className="text-sm text-muted">Nothing is missing here any more.</p> : (
        <ul className="max-h-[45vh] divide-y divide-border overflow-y-auto rounded-xl border border-border scrollbar-thin" aria-label="Seasons">
          {rows.length > 1 && (
            <li><label className={row}><input type="checkbox" className="size-4" checked={picked.length === rows.length} onChange={(e) => setChoice(e.target.checked ? null : [])} />
              <span className="flex-1 font-medium">All seasons</span><span className="text-xs text-muted tabular">{episodes(rows.reduce((n, r) => n + r.eps.length, 0))}</span></label></li>
          )}
          {rows.map((r) => (
            <li key={r.season}><label className={row}><input type="checkbox" className="size-4" checked={picked.includes(r)} onChange={(e) => pick(r.season, e.target.checked)} />
              <span className="flex-1">{seasonName(r.season)}</span><span className="text-xs text-muted tabular">{episodes(r.eps.length)}</span></label></li>
          ))}
        </ul>
      )}
    </ConfirmDialog>
  );
}
