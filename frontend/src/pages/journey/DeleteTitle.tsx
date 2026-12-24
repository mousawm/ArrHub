import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { AppRef, MediaRef } from "@/lib/crossapp";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { AppIcon } from "@/components/AppIcon";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { cn, formatBytes } from "@/lib/utils";

interface Found { key: string; what: "download" | "library" | "request" | "media"; app: AppRef; title: string; detail: string; size: number | null; keep: string | null; recycle_bin?: string | null }
interface Plan { title: string | null; year: number | null; key: string; blocked: string | null; items: Found[]; follows: { app: AppRef; note: string }[] }
interface Outcome { ok: boolean; results: (Found & { ok: boolean; error: string | null })[]; kept: Found[] }

/** Delete a title from every app that has it. Shows what that is first, and only deletes what it showed. */
export function DeleteTitle({ r, title, onDeleted }: { r: MediaRef; title: string; onDeleted: () => void }) {
  const [open, setOpen] = useState(false);
  if (!(r.tmdb || r.tvdb || r.imdb)) return null; // a name alone could be another title's
  return (
    <>
      <Button variant="danger-outline" size="sm" onClick={() => setOpen(true)}><Trash2 /> Delete</Button>
      {open && <DeleteDialog r={r} title={title} onClose={() => setOpen(false)} onDeleted={onDeleted} />}
    </>
  );
}

export function DeleteDialog({ r, title, onClose, onDeleted }: { r: MediaRef; title: string; onClose: () => void; onDeleted?: () => void }) {
  const qc = useQueryClient();
  const [exclude, setExclude] = useState(true);
  const body = { type: r.type, tmdb: r.tmdb ?? null, tvdb: r.tvdb ?? null, imdb: r.imdb ?? null, title: r.title ?? title, year: r.year ?? null };
  const plan = useQuery({
    queryKey: ["title-removal", body],
    queryFn: () => api<Plan>("/api/titles/removal", { method: "POST", json: body }),
    staleTime: 0, gcTime: 0, retry: false, refetchOnWindowFocus: false,
  });
  const remove = useMutation({
    mutationFn: (key: string) => api<Outcome>("/api/titles/remove", { method: "POST", json: { ...body, key, exclude } }),
    onSuccess: (o) => {
      if (!o.ok) { void plan.refetch(); refresh(); }
    },
    onError: (e) => { toast.error("Nothing was deleted", { description: appErr(e) }); void plan.refetch(); refresh(); },
  });
  const refresh = () => { for (const k of ["timeline", "journeys", "journey-library", "app", "activity"]) void qc.invalidateQueries({ queryKey: [k] }); };
  const done = remove.data?.ok ? remove.data : null;
  const close = () => {
    if (done) { // the page behind is only refreshed now: without the title it could take this dialog away too early
      toast.success(`Deleted "${title}"`, { description: done.kept.length ? `Kept: ${done.kept.map((k) => `${k.title} in ${k.app.name}`).join(", ")}` : [...new Set(done.results.map((x) => x.app.name))].join(" · ") });
      refresh();
    }
    onClose();
    if (done) onDeleted?.();
  };
  const p = plan.data, failed = remove.data?.results.filter((x) => !x.ok) ?? [];
  const go = p?.items.filter((i) => !i.keep) ?? [], stay = p?.items.filter((i) => i.keep) ?? [];
  const library = go.filter((i) => i.what === "library");
  const bin = library.length > 0 && library.every((i) => i.recycle_bin);
  const arr = library[0]?.app.name;
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && !remove.isPending && close()} destructive wide done={done ? "Deleted" : undefined} busy={remove.isPending || plan.isFetching || !p || !!p.blocked}
      title={`Delete "${title}" everywhere?`} confirmLabel="Delete everywhere" onConfirm={() => p && remove.mutate(p.key)}
      description={remove.isPending ? "Deleting. Big files can take a minute or two…" : done || p?.blocked ? null
        : bin ? `${arr} moves its files to its recycle bin. Everything else can't be undone.` : "This deletes the files from your disks. It can't be undone."}>
      {plan.isLoading ? <div className="space-y-2" role="status" aria-label="Looking through your apps"><Skeleton className="h-12 rounded-xl" /><Skeleton className="h-12 rounded-xl" /></div>
        : plan.isError || !p ? <Note>{appErr(plan.error)}</Note> : (
        <div className="flex max-h-[55vh] flex-col gap-4 overflow-y-auto scrollbar-thin">
          {failed.length > 0 && <Note>{failed.map((x) => <span key={x.key} className="block">{x.app.name}, {x.title}: {x.error}</span>)}</Note>}
          {p.blocked && <Note>{p.blocked}</Note>}
          {p.items.length > 0 && (
            // only the lists scroll: what's below them stays in view
            <div className={cn("space-y-4 overflow-y-auto scrollbar-thin", p.items.length > 2 ? "min-h-28" : "shrink-0")}>
              {go.length > 0 && !p.blocked && <Rows label="Will be deleted" items={go} />}
              {stay.length > 0 && <Rows label="Stays" items={stay} />}
            </div>
          )}
          {p.follows.length > 0 && !p.blocked && <p className="text-xs text-muted">{[...new Map(p.follows.map((f) => [f.app.id, f])).values()].map((f) => `${f.app.name} ${f.note}.`).join(" ")}</p>}
          {library.length > 0 && !p.blocked && (
            <div className="flex items-start justify-between gap-3 rounded-xl border border-border p-3">
              <div><Label htmlFor="del-exclude">Keep import lists from adding it again</Label><p className="text-xs text-faint">Puts it on {arr}'s exclusion list. You can still request or add it yourself.</p></div>
              <Switch id="del-exclude" checked={exclude} disabled={remove.isPending || !!done} onCheckedChange={setExclude} />
            </div>
          )}
        </div>
      )}
    </ConfirmDialog>
  );
}

function Rows({ label, items }: { label: string; items: Found[] }) {
  const meta = useConnectorMap();
  const integrations = useIntegrations().data ?? [];
  return (
    <section>
      <h3 className="mb-1.5 text-xs font-medium text-faint">{label}</h3>
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border" aria-label={label}>
        {items.map((i) => (
          <li key={i.key} className="flex items-start gap-3 px-3 py-2 text-sm">
            <AppIcon icon={meta[i.app.type]?.icon ?? ""} accent={integrations.find((a) => a.id === i.app.id)?.accent ?? ""} size="sm" />
            <div className="min-w-0 flex-1">
              <p className="break-words font-medium">{i.title} <span className="whitespace-nowrap font-normal text-faint">{i.app.name}</span></p>
              {i.detail && <p className="break-all text-xs text-muted">{i.detail}</p>}
              {i.keep && <p className="text-xs text-warn">{i.keep}</p>}
            </div>
            {i.size != null && <span className="shrink-0 text-xs text-muted tabular">{formatBytes(i.size)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export const Note = ({ children }: { children: React.ReactNode }) => (
  <div role="alert" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-sm"><TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" /><div className="min-w-0 break-words">{children}</div></div>
);
