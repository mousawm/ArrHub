import { useMemo, useState } from "react";
import { appErr, useApp } from "@/lib/apps";
import { episodeRanges, gapsOf, seasonsOf, useCoverage, videoOfEpisode, type Episode } from "@/lib/journey";
import { appErrorLines } from "@/lib/reasons";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useCoverageActions } from "./Coverage";
import { Note } from "./DeleteTitle";
import type { Kind } from "./GetMissing";
import { UploadSubtitlesDialog } from "./UploadSubtitles";

interface Props { app: Integration; itemId: number; kind: Kind; title: string; onClose: () => void }
const MOST = 100; // searches Bazarr is asked for at once, per language

/** What a title has on disk and which subtitles come with it, for a window that opens without the title's own page behind it. */
function useSubtitles({ app, itemId, kind, title }: Omit<Props, "onClose">) {
  const files = useApp<Episode[] | { has_file: boolean; file_path?: string | null }>(app.id, kind === "series" ? `library/${itemId}/episodes` : `library/${itemId}`);
  const cov = useCoverage(kind, app.id, itemId);
  const actions = useCoverageActions(cov.data, kind, itemId, title);
  const videos = useMemo(() => {
    if (!files.data) return null;
    return Array.isArray(files.data) ? seasonsOf(files.data).flatMap((s) => s.episodes.map(videoOfEpisode))
      : [{ key: "movie", label: title, hasFile: files.data.has_file, file: files.data.file_path ?? null }];
  }, [files.data, title]);
  const said = cov.data?.errors.filter((e) => e.type === "bazarr") ?? [];
  const error = files.isError ? appErr(files.error) : cov.isError ? appErr(cov.error) : said.length ? appErrorLines(said).map((l) => `${l.name}: ${l.text}`).join(" ")
    : cov.data && !actions.bazarr ? "No Bazarr could be asked about it." : null;
  return { videos, cov: cov.data, actions, error, loading: !error && (!videos || !cov.data) };
}

/** Ask Bazarr for the subtitles a title misses, in the languages that are picked. */
export function FindSubtitlesDialog({ onClose, ...about }: Props) {
  const { videos, cov, actions, error, loading } = useSubtitles(about);
  const [skip, setSkip] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const { kind, title } = about;
  const gaps = useMemo(() => gapsOf(videos ?? [], cov).filter((g) => g.kind === "subs"), [videos, cov]);
  const picked = gaps.filter((g) => !skip.includes(g.lang.code));
  const more = Math.max(0, ...picked.map((g) => g.units.length)) > MOST;
  const search = async () => {
    setBusy(true);
    try {
      for (const g of picked) await actions.runAsync({ kind: "search", lang: g.lang.code, units: g.units.slice(0, MOST) });
    } catch { /* the toast says what went wrong */ }
    onClose();
  };
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && !busy && onClose()} title={`Find subtitles for ${title}?`} confirmLabel="Search" busy={busy || loading || !picked.length} onConfirm={() => void search()}
      description={gaps.length ? `${actions.names.bazarr} searches your subtitle providers and downloads what it finds.${more ? ` It's asked for the first ${MOST} episodes now; do this again for the rest.` : ""}` : null}>
      {loading ? <div className="space-y-2" role="status" aria-label="Looking for what's missing"><Skeleton className="h-10 rounded-xl" /><Skeleton className="h-10 rounded-xl" /></div>
        : error ? <Note>{error}</Note>
        : !gaps.length ? <p className="text-sm text-muted">No subtitles are missing any more.</p> : (
        <ul className="max-h-[45vh] divide-y divide-border overflow-y-auto rounded-xl border border-border scrollbar-thin" aria-label="Languages">
          {gaps.map((g) => (
            <li key={g.lang.code}>
              <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-fg/[0.03]">
                <input type="checkbox" className="size-4 shrink-0" checked={!skip.includes(g.lang.code)} onChange={(e) => setSkip(e.target.checked ? skip.filter((c) => c !== g.lang.code) : [...skip, g.lang.code])} />
                <span className="min-w-0 flex-1">{g.lang.name}{kind === "series" && <span className="block truncate font-mono text-[11px] text-faint" title={episodeRanges(g.units, 999)}>{episodeRanges(g.units)}</span>}</span>
                {kind === "series" && <span className="shrink-0 text-xs text-muted tabular">{g.units.length} episode{g.units.length === 1 ? "" : "s"}</span>}
              </label>
            </li>
          ))}
        </ul>
      )}
    </ConfirmDialog>
  );
}

/** The upload window for a title that isn't open: its videos are looked up first. */
export function UploadSubtitlesFor({ onClose, ...about }: Props) {
  const { videos, cov, actions, error } = useSubtitles(about);
  if (!error && videos && cov && actions.bazarr) {
    return <UploadSubtitlesDialog bazarr={actions.bazarr} cov={cov} kind={about.kind} itemId={about.itemId} title={about.title} videos={videos} onClose={onClose} />;
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl" title={`Upload subtitles for ${about.title}`}>
        <div className="p-6">{error ? <Note>{error}</Note> : <div role="status" aria-label="Looking up its videos"><Skeleton className="h-24 rounded-xl" /></div>}</div>
      </DialogContent>
    </Dialog>
  );
}
