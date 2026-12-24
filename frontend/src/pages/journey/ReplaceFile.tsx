import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr, followCommand, type CommandState } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { PlanFiles, refreshFiles, Stays, useFilePlan } from "./DeleteFiles";
import { Note } from "./DeleteTitle";
import { ReleasesDialog, type Wanted } from "./Releases";
import { FileName } from "./UploadSubtitles";

export interface Replaced {
  ok: boolean; file: string; release: string | null; deleted: boolean; blocked: boolean; monitored: boolean; searching: CommandState | null;
  errors: { step: "delete" | "monitor" | "block" | "search"; error: string }[];
}

/** What's asked for: pick a release by hand, or replace the file there is. */
export interface ReleaseAsk { do: "choose" | "replace"; want: Wanted }

/** The window for what's asked for, wherever that was: the title's page and the Manage panel open the same ones. */
export function ReleaseWindow({ app, itemId, title, ask, onAsk }: { app: Integration; itemId: number; title: string; ask: ReleaseAsk | null; onAsk: (a: ReleaseAsk | null) => void }) {
  if (!ask) return null;
  const { want } = ask, close = () => onAsk(null);
  return ask.do === "choose" ? <ReleasesDialog app={app} itemId={itemId} title={title} want={want} onClose={close} />
    : <ReplaceFileDialog app={app} itemId={itemId} of={want.of} episodeId={want.episode_id} onClose={close} onChoose={() => onAsk({ do: "choose", want: { ...want, have: false } })} />;
}

/** Get another file instead of a bad one: it's deleted, the release it came from is blocked, and the app searches again. `of` reads like "Bleach S01E02". */
export function ReplaceFileDialog({ app, itemId, of, episodeId, onClose, onChoose }: { app: Integration; itemId: number; of: string; episodeId?: number; onClose: () => void; onChoose: () => void }) {
  const qc = useQueryClient();
  const { url, body, plan } = useFilePlan(app, itemId, episodeId != null ? [episodeId] : undefined);
  const p = plan.data, release = p?.files[0]?.release ?? null;
  const replace = useMutation({
    mutationFn: (key: string) => api<Replaced>(`${url}/replace`, { method: "POST", json: { ...body, key, block: !!release, label: of } }),
    onSuccess: (o) => { refreshFiles(qc, app); if (!o.deleted) void plan.refetch(); },
    onError: (e) => { toast.error("Nothing was deleted", { description: appErr(e) }); void plan.refetch(); refreshFiles(qc, app); },
  });
  const out = replace.data, done = out?.ok ? out : null;
  const follow = (o: Replaced) => { if (o.searching) void followCommand(app, o.searching, `Search for ${of}`).then(() => refreshFiles(qc, app)); };
  const close = () => {
    if (done) {
      toast.success(`Deleted the file of ${of}`, { description: done.release ? `${done.release} is blocked, and ${app.name} searches for another one.` : `${app.name} searches for a new one.` });
      follow(done);
    }
    onClose();
  };

  // The file is gone, but not everything after that worked: say what's left to do instead of offering the same thing again.
  if (out?.deleted && !out.ok) {
    const failed = (step: Replaced["errors"][number]["step"]) => out.errors.find((e) => e.step === step)?.error.replace(/([^.!?…])$/, "$1.");
    const leave = () => { follow(out); onClose(); };
    return (
      <ConfirmDialog open wide onOpenChange={(o) => !o && leave()} title={`The file of ${of} is deleted, but not everything worked`} cancelLabel="Close" confirmLabel="Choose a release" onConfirm={() => { follow(out); onChoose(); }}
        description={out.searching ? `${app.name} is searching for a new one.` : `${app.name} isn't searching for a new one. You can pick a release yourself.`}>
        <div className="flex flex-col gap-2">
          {failed("block") && <Note>{out.release} couldn't be blocked, so {out.searching ? `${app.name} could download the same one again` : "no search was started: it could find the same one again"}. {failed("block")}</Note>}
          {failed("search") && <Note>The search didn't start: {failed("search")}</Note>}
          {failed("monitor") && <Note>Monitoring couldn't be turned on, so {app.name} may not keep looking: {failed("monitor")}</Note>}
        </div>
      </ConfirmDialog>
    );
  }

  const show = app.type === "sonarr", titleOff = show && !!p && !p.title_monitored;
  const watch = [
    p && p.unmonitored > 0 && `${!show ? "This movie isn't" : p.files[0]?.episodes.length > 1 ? "Not every episode in it is" : "This episode isn't"} monitored. That's turned on${titleOff ? "" : `, so ${app.name} keeps looking if it finds nothing now`}.`,
    titleOff && `The show itself isn't monitored, so ${app.name} searches now but doesn't keep looking after that.`,
  ].filter(Boolean).join(" ");
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && !replace.isPending && close()} destructive wide done={done ? "Searching" : undefined} busy={replace.isPending || plan.isFetching || !p || !!p.blocked}
      title={`Replace the file of ${of}?`} confirmLabel={!p || release ? "Replace the file" : "Delete and search"} onConfirm={() => p && replace.mutate(p.key)}
      description={replace.isPending ? "Deleting it, then starting the search. This can take a minute…" : p?.blocked ? null : !p ? `${app.name} deletes it and searches for another one.`
        : `${app.name} ${p.recycle_bin ? "moves this file to its recycle bin" : "deletes this file"}, ${release ? "blocks the release it came from and searches for another one" : "then searches again"}.${done || p.recycle_bin ? "" : " This can't be undone."}`}>
      {plan.isLoading ? <div role="status" aria-label="Looking for the file"><Skeleton className="h-12 rounded-xl" /></div>
        : plan.isError || !p ? <Note>{appErr(plan.error)}</Note>
        : p.blocked ? <Note>{p.blocked}</Note> : (
        <div className="flex max-h-[55vh] flex-col gap-4 overflow-y-auto scrollbar-thin">
          {out?.errors.map((e) => <Note key={e.step}>The file couldn't be deleted, so nothing else was done: {e.error}</Note>)}
          <PlanFiles files={p.files} />
          {release ? (
            <section>
              <h3 className="mb-1.5 text-xs font-medium text-faint">Won't be downloaded again</h3>
              <div className="rounded-xl border border-border px-3 py-2 text-sm">
                <p className="[overflow-wrap:anywhere]"><FileName name={release.name} /></p>
                {release.indexer && <p className="mt-0.5 text-xs text-muted">from {release.indexer}</p>}
              </div>
              {release.others > 0 && <p className="mt-1.5 text-xs text-muted">It also brought {release.others} other episode{release.others === 1 ? "" : "s"}. {release.others === 1 ? "That file stays" : "Those files stay"}.</p>}
            </section>
          ) : <Note>{app.name} has no record of which release this file came from, so nothing can be blocked: the search may bring the same one back. If it does, use Choose a release.</Note>}
          {p.coming && <Note>A new file is already on its way, and {app.name} will still import it.</Note>}
          {watch && <p className="text-xs text-muted">{watch}</p>}
          <Stays downloads={p.downloads} />
        </div>
      )}
    </ConfirmDialog>
  );
}
