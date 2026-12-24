import { useState } from "react";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { AppRef } from "@/lib/crossapp";
import { refreshJourney } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { cn, formatBytes } from "@/lib/utils";
import { Note } from "./DeleteTitle";

export interface Plan {
  key: string; blocked: string | null; recycle_bin: string | null; monitored: number; unmonitored: number; title_monitored: boolean; coming: boolean;
  /** `release`: what the file was downloaded as, and how many other episodes that brought. Null when it can't be told. */
  files: { id: number; name: string; size: number | null; episodes: string[]; release: { name: string; indexer: string | null; others: number } | null }[];
  downloads: { app: AppRef; title: string }[];
}
interface Outcome { ok: boolean; deleted: string[]; unmonitored: number; failed: { name: string; error: string }[] }

/** Which files would go, looked up again every time it's asked. Without episode ids it's every file of the title. */
export function useFilePlan(app: Integration, itemId: number, episodeIds?: number[]) {
  const url = `/api/apps/${app.id}/library/${itemId}/files`, body = episodeIds ? { episode_ids: episodeIds } : {};
  const plan = useQuery({
    queryKey: ["file-removal", app.id, itemId, body],
    queryFn: () => api<Plan>(`${url}/plan`, { method: "POST", json: body }),
    staleTime: 0, gcTime: 0, retry: false, refetchOnWindowFocus: false,
  });
  return { url, body, plan };
}

/** After files went, or something else was asked for: everything that shows what's on disk or on its way. */
export function refreshFiles(qc: QueryClient, app: Integration) {
  for (const k of [["app", app.id], ["journey-coverage"], ["activity"]]) void qc.invalidateQueries({ queryKey: k });
  refreshJourney(qc);
}

/** Delete files and leave the title in the library. Without episode ids it's every file of the title. `of` reads like "season 2". */
export function DeleteFilesDialog({ app, itemId, title, of, episodeIds, onClose }: { app: Integration; itemId: number; title: string; of: string; episodeIds?: number[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [stop, setStop] = useState(true);
  const { url, body, plan } = useFilePlan(app, itemId, episodeIds);
  const remove = useMutation({
    mutationFn: (key: string) => api<Outcome>(`${url}/delete`, { method: "POST", json: { ...body, key, unmonitor: stop, label: of } }),
    onSuccess: (o) => {
      if (!o.ok) { void plan.refetch(); refresh(); }
    },
    onError: (e) => { toast.error("Nothing was deleted", { description: appErr(e) }); void plan.refetch(); refresh(); },
  });
  const refresh = () => refreshFiles(qc, app);
  const done = remove.data?.ok ? remove.data : null;
  const close = () => {
    if (done) {
      toast.success(done.deleted.length === 1 ? `Deleted the file of ${of}` : `Deleted ${done.deleted.length} files of ${of}`, { description: `${title} stays in ${app.name}${done.unmonitored ? ", which won't download it again on its own" : ""}.` });
      refresh();
    }
    onClose();
  };
  const p = plan.data, n = p?.files.length ?? 0, one = n === 1, failed = remove.data?.failed ?? [];
  const eps = p?.files.reduce((s, f) => s + f.episodes.length, 0) ?? 0;
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && !remove.isPending && close()} destructive wide done={done ? "Deleted" : undefined} busy={remove.isPending || plan.isFetching || !p || !!p.blocked}
      title={`Delete only the ${!p || one ? "file" : "files"} of ${of}?`} confirmLabel={!p || one ? "Delete the file" : `Delete ${n} files`} onConfirm={() => p && remove.mutate(p.key)}
      description={remove.isPending ? "Deleting. Big files can take a minute or two…" : p?.blocked ? null
        : `${title} stays in ${app.name}. ${done ? "" : p?.recycle_bin ? `${app.name} moves ${one ? "the file" : "the files"} to its recycle bin.` : "This can't be undone."}`}>
      {plan.isLoading ? <div role="status" aria-label="Looking for the files"><Skeleton className="h-12 rounded-xl" /></div>
        : plan.isError || !p ? <Note>{appErr(plan.error)}</Note> : (
        <div className="flex max-h-[55vh] flex-col gap-4 overflow-y-auto scrollbar-thin">
          {failed.length > 0 && <Note>{failed.map((f) => <span key={f.name} className="block break-all">{f.name}: {f.error}</span>)}</Note>}
          {p.blocked && <Note>{p.blocked}</Note>}
          {n > 0 && !p.blocked && <PlanFiles files={p.files} />}
          {!p.blocked && p.coming && <Note>A new file is already on its way, and {app.name} will still import it.</Note>}
          {!p.blocked && <Stays downloads={p.downloads} />}
          {!p.blocked && p.monitored > 0 && (
            <div className="flex items-start justify-between gap-3 rounded-xl border border-border p-3">
              <div><Label htmlFor="del-stop">Keep {app.name} from downloading it again</Label><p className="text-xs text-faint">Turns monitoring off for {!eps ? "this movie" : eps === 1 ? "this episode" : `these ${eps} episodes`}. You can still ask for it later.</p></div>
              <Switch id="del-stop" checked={stop} disabled={remove.isPending || !!done} onCheckedChange={setStop} />
            </div>
          )}
        </div>
      )}
    </ConfirmDialog>
  );
}

/** The files that go. Only this list scrolls: what's around it stays in view, however many files there are. */
export function PlanFiles({ files }: { files: Plan["files"] }) {
  const size = files.reduce((s, f) => s + (f.size ?? 0), 0);
  return (
    <section className={cn("flex flex-col", files.length > 2 && "min-h-28")}>
      <h3 className="mb-1.5 text-xs font-medium text-faint">Will be deleted{size > 0 && ` · ${formatBytes(size)}`}</h3>
      <ul className="min-h-0 divide-y divide-border overflow-y-auto rounded-xl border border-border scrollbar-thin" aria-label="Will be deleted">
        {files.map((f) => (
          <li key={f.id} className="flex items-start gap-3 px-3 py-2 text-sm">
            <div className="min-w-0 flex-1">
              {f.episodes.length > 0 && <p className="font-medium">{f.episodes.join(", ")}</p>}
              <p className="break-all text-xs text-muted">{f.name}</p>
            </div>
            {f.size != null && <span className="shrink-0 text-xs text-muted tabular">{formatBytes(f.size)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The downloads the files came from aren't touched. */
export function Stays({ downloads: d }: { downloads: Plan["downloads"] }) {
  if (!d.length) return null;
  const apps = [...new Set(d.map((x) => x.app.name))].join(" and ");
  return (
    <p className="break-words text-xs text-muted">
      {d.length === 1 ? `The download "${d[0].title}" stays in ${apps}.` : `${d.length} downloads of it stay in ${apps}.`} Until you remove {d.length === 1 ? "it" : "them"} there too, the disk space may not be freed.
    </p>
  );
}
