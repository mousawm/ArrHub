import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Bookmark, BookmarkX, ExternalLink, FolderSearch, GitCommitHorizontal, RefreshCw, Search } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { timelineHref } from "@/lib/crossapp";
import { appErr, imageUrl, isReadOnly, nativeItemUrl, useApp, useArrCommand } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill } from "@/components/widgets/primitives";
import { formatBytes } from "@/lib/utils";
import type { LibraryItem } from "./LibraryTab";

interface Detail extends LibraryItem {
  overview?: string; path?: string; genres?: string[]; runtime?: number; rating?: number | null; file_path?: string | null;
  season_stats?: { season: number; episodes: number; have: number; missing: number; monitored: number }[];
  in_cinemas?: string | null; digital_release?: string | null; next_airing?: string | null;
}

export function ItemDrawer({ app, id, onClose }: { app: Integration; id: number; onClose: () => void }) {
  const q = useApp<Detail>(app.id, `library/${id}`);
  const qc = useQueryClient();
  const cmd = useArrCommand(app);
  const ro = isReadOnly(app);
  const [confirmMon, setConfirmMon] = useState(false);
  const [pendingCmd, setPendingCmd] = useState<{ action: string; label: string; help: string } | null>(null);
  const d = q.data;
  const isSeries = app.type === "sonarr";

  const monitor = useMutation({
    mutationFn: (monitored: boolean) => api(`/api/apps/${app.id}/library/monitor`, { method: "POST", json: { ids: [id], monitored, labels: [d?.title ?? ""] } }),
    onSuccess: (_r, monitored) => {
      qc.invalidateQueries({ queryKey: ["app", app.id] });
      setConfirmMon(false);
      toast.success(`${d?.title} is ${monitored ? "now monitored" : "no longer monitored"}`, { action: { label: "Undo", onClick: () => monitor.mutate(!monitored) } });
    },
    onError: (e) => toast.error("Couldn't update", { description: appErr(e) }),
  });

  const itemCmds = [
    { action: "search", label: `Search ${isSeries ? "series" : "movie"}`, help: `Search indexers for ${isSeries ? "all monitored episodes of this series" : "this movie"}.`, Icon: Search },
    { action: "refresh", label: "Refresh & scan", help: "Refresh metadata and rescan the folder on disk.", Icon: RefreshCw },
    { action: "rescan", label: "Rescan disk", help: "Rescan the folder for added or removed files.", Icon: FolderSearch },
  ];

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent side="end" title={d ? `${d.title}${d.year ? ` (${d.year})` : ""}` : "Loading…"} description={d ? [d.profile, isSeries ? d.network : d.studio, d.runtime ? `${d.runtime} min` : null].filter(Boolean).join(" · ") : undefined}>
        <div className="flex-1 overflow-y-auto px-6 pb-6 pt-4 scrollbar-thin">
          {q.isLoading || !d ? <div className="space-y-3"><Skeleton className="h-48" /><Skeleton className="h-24" /></div> : (
            <div className="space-y-6">
              <div className="flex gap-4">
                <div className="aspect-[2/3] w-28 shrink-0 overflow-hidden rounded-xl border border-border bg-bg-subtle">
                  {d.poster && <img src={imageUrl(app, d.poster) ?? ""} alt="" className="h-full w-full object-cover" />}
                </div>
                <div className="min-w-0 space-y-2">
                  <div className="flex flex-wrap gap-1.5">
                    {d.monitored ? <Pill tone="ok"><Bookmark className="size-3 fill-current" />Monitored</Pill> : <Pill><BookmarkX className="size-3" />Not monitored</Pill>}
                    {d.status && <Pill>{d.status}</Pill>}
                    {!isSeries && (d.has_file ? <Pill tone="ok">{d.file_quality ?? "Downloaded"}</Pill> : d.missing ? <Pill tone="warn">Missing</Pill> : null)}
                    {isSeries && d.missing > 0 && <Pill tone="warn">{d.missing} missing</Pill>}
                  </div>
                  {d.genres?.length ? <p className="text-xs text-faint">{d.genres.slice(0, 4).join(" · ")}</p> : null}
                  <p className="line-clamp-5 text-[13px] leading-relaxed text-muted">{d.overview || "No overview."}</p>
                </div>
              </div>

              {!ro && (
                <div className="flex flex-wrap gap-2">
                  {itemCmds.map((c) => <Button key={c.action} size="sm" variant={c.action === "search" ? "primary" : "secondary"} onClick={() => setPendingCmd(c)}><c.Icon /> {c.label}</Button>)}
                  <Button size="sm" variant="ghost" onClick={() => setConfirmMon(true)}>{d.monitored ? <><BookmarkX /> Unmonitor</> : <><Bookmark /> Monitor</>}</Button>
                </div>
              )}

              {isSeries && d.season_stats && (
                <section>
                  <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-faint">Seasons</h3>
                  <ul className="space-y-2">
                    {d.season_stats.map((s) => (
                      <li key={s.season} className="flex items-center gap-3 text-sm">
                        <span className="w-20 shrink-0 font-medium">{s.season === 0 ? "Specials" : `Season ${s.season}`}</span>
                        <Bar value={s.episodes ? (100 * s.have) / s.episodes : 0} accent={s.missing ? "var(--color-warn)" : app.accent} label={`Season ${s.season}`} />
                        <span className="w-24 shrink-0 text-end text-xs tabular text-muted">{s.have}/{s.episodes}{s.missing ? <span className="text-warn"> · {s.missing} missing</span> : ""}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section>
                <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-faint">Details</h3>
                <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5 text-[13px]">
                  <dt className="text-faint">Path</dt><dd className="break-all font-mono text-xs">{d.path ?? "–"}</dd>
                  {!isSeries && <><dt className="text-faint">File</dt><dd className="break-all font-mono text-xs">{d.file_path ?? "–"}</dd></>}
                  <dt className="text-faint">Size on disk</dt><dd>{formatBytes(d.size)}</dd>
                  <dt className="text-faint">Quality profile</dt><dd>{d.profile ?? "–"}</dd>
                  {d.rating ? <><dt className="text-faint">Rating</dt><dd>{d.rating.toFixed(1)}</dd></> : null}
                  {d.next_airing && <><dt className="text-faint">Next airing</dt><dd>{new Date(d.next_airing).toLocaleString()}</dd></>}
                  {d.digital_release && <><dt className="text-faint">Digital release</dt><dd>{new Date(d.digital_release).toLocaleDateString()}</dd></>}
                </dl>
              </section>

              <section className="flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" asChild><a href={nativeItemUrl(app, d)} target="_blank" rel="noreferrer"><ExternalLink /> Open in {isSeries ? "Sonarr" : "Radarr"}</a></Button>
                {d.tmdb_id ? <Button size="sm" variant="ghost" asChild><a href={`https://www.themoviedb.org/${isSeries ? "tv" : "movie"}/${d.tmdb_id}`} target="_blank" rel="noreferrer">TMDB</a></Button> : null}
                {d.imdb_id ? <Button size="sm" variant="ghost" asChild><a href={`https://www.imdb.com/title/${d.imdb_id}`} target="_blank" rel="noreferrer">IMDb</a></Button> : null}
                {d.tvdb_id ? <Button size="sm" variant="ghost" asChild><a href={`https://thetvdb.com/?tab=series&id=${d.tvdb_id}`} target="_blank" rel="noreferrer">TVDB</a></Button> : null}
              </section>
              <Link to={timelineHref({ type: isSeries ? "series" : "movie", title: d.title, tmdb: d.tmdb_id, tvdb: d.tvdb_id, imdb: d.imdb_id, year: d.year })!}
                className="flex items-center gap-2 rounded-xl border border-border px-3 py-2.5 text-sm hover:bg-fg/[0.03]">
                <GitCommitHorizontal className="size-4 text-muted" /> <span className="flex-1"><span className="font-medium">Media timeline</span>
                <span className="block text-xs text-faint">Request → grab → download → import → subtitles → playback, across your apps</span></span>
              </Link>            </div>
          )}
        </div>
        {d && confirmMon && (
          <ConfirmDialog open onOpenChange={setConfirmMon} title={`${d.monitored ? "Stop monitoring" : "Monitor"} ${d.title}?`}
            description={d.monitored ? "It won't be searched for or upgraded automatically." : "It will be searched for and upgraded automatically."}
            diff={[{ field: "Monitored", from: d.monitored ? "Yes" : "No", to: d.monitored ? "No" : "Yes" }]}
            confirmLabel={d.monitored ? "Unmonitor" : "Monitor"} busy={monitor.isPending} onConfirm={() => monitor.mutate(!d.monitored)} />
        )}
        {d && pendingCmd && (
          <ConfirmDialog open onOpenChange={(o) => !o && setPendingCmd(null)} title={`${pendingCmd.label}: ${d.title}?`} description={pendingCmd.help}
            diff={[{ field: "Command", from: "idle", to: "queued" }]} confirmLabel="Run"
            onConfirm={() => { cmd.mutate({ action: pendingCmd.action, ids: [id], label: `${pendingCmd.label} (${d.title})` }); setPendingCmd(null); }} />
        )}
      </DialogContent>
    </Dialog>
  );
}
