import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, CheckCircle2, History, MoreHorizontal, RotateCcw, Search, Trash2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import { deleteConfirmText, type HistoryItem } from "@/lib/downloads";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Reasons } from "@/components/Reasons";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatBytes, timeAgo } from "@/lib/utils";

export function HistoryTab({ app }: { app: Integration }) {
  const q = useApp<{ items: HistoryItem[]; day_size?: string; week_size?: string; total_size?: string }>(app.id, "history", { refetchMs: 15_000 });
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const [filter, setFilter] = useState<"all" | "completed" | "failed">("all");
  const [search, setSearch] = useState("");
  const [retrying, setRetrying] = useState<HistoryItem | null>(null);
  const [deleting, setDeleting] = useState<HistoryItem | null>(null);
  const [deleteFiles, setDeleteFiles] = useState(false);
  const act = useMutation({
    mutationFn: (v: { action: string; ids: string[]; delete_files?: boolean; labels: string[] }) => api(`/api/apps/${app.id}/downloads/action`, { method: "POST", json: v }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["app", app.id] }),
  });
  const rows = useMemo(() => (q.data?.items ?? []).filter((i) => (filter === "all" || i.status.toLowerCase() === filter)
    && (!search || `${i.name} ${i.category}`.toLowerCase().includes(search.toLowerCase()))), [q.data, filter, search]);

  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load history" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const failed = (q.data?.items ?? []).filter((i) => i.status === "Failed").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="History filter" className="flex rounded-xl border border-border bg-card p-0.5">
          {([["all", "All"], ["completed", "Completed"], ["failed", "Failed"]] as const).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={filter === k} onClick={() => setFilter(k)} className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", filter === k ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              {l}{k === "failed" && failed > 0 && <span className="rounded-full bg-err/15 px-1.5 text-[11px] text-err tabular">{failed}</span>}
            </button>
          ))}
        </div>
        <span className="text-xs text-faint">Today {q.data?.day_size ?? "–"} · This week {q.data?.week_size ?? "–"} · Total {q.data?.total_size ?? "–"}</span>
        <div className="relative ms-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search history" aria-label="Search history" className="h-8 ps-9" />
        </div>
      </div>
      {rows.length === 0 ? <EmptyState icon={History} title="No history here">Finished and failed downloads appear here.</EmptyState> : (
        <Card className="divide-y divide-border overflow-hidden">
          {rows.map((i) => (
            <div key={i.id} className="flex items-start gap-3 px-5 py-3">
              {i.status === "Failed" ? <XCircle className="mt-0.5 size-4 shrink-0 text-err" /> : i.status === "Completed" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : <History className="mt-0.5 size-4 shrink-0 text-faint" />}
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium" title={i.name}>{i.name}</p>
                {i.reasons?.length ? <Reasons reasons={i.reasons} app={app.name} className="my-0.5" /> : i.fail_message ? <p className="text-xs text-err">{i.fail_message}</p> : null}
                <p className="text-xs text-faint">{[i.category || null, formatBytes(i.size), i.completed ? timeAgo(i.completed) : null, i.download_time ? `took ${Math.round(i.download_time / 60)} min` : null].filter(Boolean).join(" · ")}</p>
              </div>
              <Pill tone={i.status === "Failed" ? "err" : i.status === "Completed" ? "ok" : "info"}>{i.status}</Pill>
              {!ro && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${i.name}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
                  <DropdownMenuContent>
                    {i.status === "Failed" && <DropdownMenuItem onSelect={() => setRetrying(i)}><RotateCcw /> Retry download</DropdownMenuItem>}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => { setDeleteFiles(false); setDeleting(i); }} className="text-err [&_svg]:text-err"><Trash2 /> Delete from history…</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
          ))}
        </Card>
      )}
      {retrying && (
        <ConfirmDialog open onOpenChange={(o) => !o && setRetrying(null)} title={`Retry "${retrying.name}"?`} description="SABnzbd re-queues the job and downloads the missing parts again."
          diff={[{ field: "Status", from: "Failed", to: "Queued" }]} confirmLabel="Retry" busy={act.isPending}
          onConfirm={() => act.mutate({ action: "retry", ids: [retrying.id], labels: [retrying.name] }, {
            onSuccess: () => { toast.success("Retry queued", { description: retrying.name }); setRetrying(null); },
            onError: (e) => toast.error("Couldn't retry", { description: appErr(e) }),
          })} />
      )}
      {deleting && (
        <ConfirmDialog open onOpenChange={(o) => !o && setDeleting(null)} destructive title={`Delete "${deleting.name}" from history?`}
          diff={[{ field: "History entry", from: "present", to: "deleted" }, { field: "Files on disk", from: "present", to: deleteFiles ? "deleted" : "kept" }]}
          confirmText={deleteConfirmText(1, deleteFiles)} confirmLabel="Delete" busy={act.isPending}
          onConfirm={() => act.mutate({ action: "history_delete", ids: [deleting.id], delete_files: deleteFiles, labels: [deleting.name] }, {
            onSuccess: () => { toast.success("Deleted from history"); setDeleting(null); },
            onError: (e) => toast.error("Couldn't delete", { description: appErr(e) }),
          })}>
          <div className="flex items-start justify-between gap-3 rounded-xl border border-border p-3">
            <div><Label htmlFor="hdel">Also delete files</Label><p className="text-xs text-faint">Removes the downloaded files for this job.</p></div>
            <Switch id="hdel" checked={deleteFiles} onCheckedChange={setDeleteFiles} />
          </div>
        </ConfirmDialog>
      )}
    </div>
  );
}
