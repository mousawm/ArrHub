import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, BookOpen, Clapperboard, Film, FolderSync, Image, Library as LibraryIcon, Loader2, Music, RefreshCw, Tv } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import type { Library, RecentItem } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Poster } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatNumber, timeAgo } from "@/lib/utils";

const ICON: Record<string, typeof Film> = { movie: Film, movies: Film, show: Tv, tvshows: Tv, artist: Music, music: Music, books: BookOpen, photo: Image, photos: Image, homevideos: Clapperboard };
const KIND: Record<string, string> = { movie: "Movies", movies: "Movies", show: "TV shows", tvshows: "TV shows", artist: "Music", music: "Music", books: "Books", photo: "Photos", photos: "Photos", homevideos: "Home videos", mixed: "Mixed" };

export function LibrariesTab({ app }: { app: Integration }) {
  const q = useApp<Library[]>(app.id, "libraries", { refetchMs: 60_000 });
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const [selected, setSelected] = useState<string | null>(null);
  const [force, setForce] = useState<Library | null>(null);
  useEffect(() => { if (!selected && q.data?.length) setSelected(q.data[0].id); }, [q.data, selected]);
  const recent = useQuery({ queryKey: ["app", app.id, "lib-recent", selected], enabled: !!selected,
    queryFn: () => api<RecentItem[]>(`/api/apps/${app.id}/libraries/${encodeURIComponent(selected!)}/recent`) });

  const scan = useMutation({
    mutationFn: (v: { library_id: string | null; force: boolean; label: string }) => api(`/api/apps/${app.id}/libraries/scan`, { method: "POST", json: v }),
    onSuccess: (_d, v) => { toast.success(v.force ? `Refreshing all metadata in ${v.label}` : `Scanning ${v.label}`, { description: "Runs in the background on the server." }); qc.invalidateQueries({ queryKey: ["app", app.id, "libraries"] }); },
    onError: (e) => toast.error("Couldn't start the scan", { description: appErr(e) }),
  });

  if (q.isLoading) return <div className="grid gap-4 md:grid-cols-3"><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-40 rounded-2xl" /></div>;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load libraries" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const libs = q.data ?? [];
  const sel = libs.find((l) => l.id === selected);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted">{libs.length} {libs.length === 1 ? "library" : "libraries"} · {formatNumber(libs.reduce((a, l) => a + (l.count ?? 0), 0))} items</p>
        {!ro && <Button size="sm" onClick={() => scan.mutate({ library_id: null, force: false, label: "all libraries" })} disabled={scan.isPending}><FolderSync /> Scan all libraries</Button>}
      </div>
      {libs.length === 0 ? <EmptyState icon={LibraryIcon} title="No libraries">Add a library in {app.name} and it appears here.</EmptyState> : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Libraries">
          {libs.map((l) => {
            const Icon = ICON[l.type] ?? LibraryIcon;
            return (
              <li key={l.id}>
                <Card className={cn("flex h-full flex-col p-4 transition-all hover:border-border-strong", selected === l.id && "ring-1 ring-fg/30")}>
                  <button type="button" onClick={() => setSelected(l.id)} aria-pressed={selected === l.id} aria-label={`Show ${l.name}`} className="text-start">
                    <div className="flex items-start gap-3">
                      <span className="grid size-9 place-items-center rounded-xl border border-border bg-bg-subtle" style={{ color: app.accent }}><Icon className="size-4" /></span>
                      <div className="min-w-0 flex-1">
                        <h3 className="truncate font-semibold">{l.name}</h3>
                        <p className="text-xs text-faint">{KIND[l.type] ?? l.type}{l.refreshing && <span className="ms-1 inline-flex items-center gap-1 text-sky-500"><Loader2 className="size-3 animate-spin" />scanning</span>}</p>
                      </div>
                    </div>
                    <p className="mt-3 text-2xl font-semibold tracking-tight tabular">{formatNumber(l.count)}</p>
                    <p className="text-xs text-faint">{l.episodes != null ? `${formatNumber(l.episodes)} episodes` : "items"}{l.scanned_at ? ` · scanned ${timeAgo(new Date(Number(l.scanned_at) * 1000).toISOString())}` : ""}</p>
                    {l.locations.length > 0 && <p className="mt-2 truncate font-mono text-[11px] text-faint" title={l.locations.join("\n")}>{l.locations[0]}{l.locations.length > 1 ? ` +${l.locations.length - 1}` : ""}</p>}
                  </button>
                  {!ro && (
                    <div className="mt-auto flex gap-1.5 pt-3">
                      <Button size="sm" variant="secondary" onClick={() => scan.mutate({ library_id: l.id, force: false, label: l.name })} aria-label={`Scan ${l.name}`}><RefreshCw /> Scan</Button>
                      <Button size="sm" variant="ghost" onClick={() => setForce(l)} aria-label={`Refresh all metadata in ${l.name}`}>Refresh metadata</Button>
                    </div>
                  )}
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {sel && (
        <Card className="p-5">
          <h2 className="text-sm font-semibold">Recently added to {sel.name}</h2>
          {recent.isLoading ? <Skeleton className="mt-3 h-40" /> : recent.data?.length ? (
            <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))] gap-3">
              {recent.data.map((r, i) => <Poster key={`${r.id}-${i}`} src={r.image ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(r.image)}` : null} title={r.title} subtitle={r.subtitle} />)}
            </div>
          ) : <p className="mt-3 text-sm text-faint">Nothing added recently.</p>}
        </Card>
      )}
      {force && (
        <ConfirmDialog open onOpenChange={(o) => !o && setForce(null)} title={`Refresh all metadata in ${force.name}?`}
          description={`${app.name} re-downloads metadata and artwork for every item. It can take a long time and use a lot of API calls on large libraries.`}
          diff={[{ field: "Metadata", from: "cached", to: "re-fetched" }]} confirmLabel="Refresh metadata"
          onConfirm={() => { scan.mutate({ library_id: force.id, force: true, label: force.name }); setForce(null); }} />
      )}
    </div>
  );
}
