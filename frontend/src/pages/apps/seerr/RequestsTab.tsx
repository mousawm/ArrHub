import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, Check, ChevronLeft, ChevronRight, ExternalLink, GitCommitHorizontal, ImageOff, Inbox, X } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { timelineHref } from "@/lib/crossapp";
import { appErr, isReadOnly } from "@/lib/apps";
import { seasonsLabel, type SeerrRequest } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

const FILTERS = [["all", "All"], ["pending", "Pending"], ["approved", "Approved"], ["processing", "Processing"], ["available", "Available"], ["failed", "Failed"]] as const;
const REQ_TONE: Record<string, "ok" | "warn" | "err" | "info" | "muted"> = { pending: "warn", approved: "info", declined: "err", failed: "err", completed: "ok" };
const MEDIA_TONE: Record<string, "ok" | "warn" | "err" | "info" | "muted"> = { available: "ok", "partially available": "info", processing: "info", pending: "muted", unknown: "muted", blocklisted: "err", deleted: "err" };

interface Page { items: SeerrRequest[]; page: number; pages: number; total: number; counts: Record<string, number> }

export function RequestsTab({ app }: { app: Integration }) {
  const [filter, setFilter] = useState<(typeof FILTERS)[number][0]>("pending");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [pending, setPending] = useState<{ action: "approve" | "decline"; items: SeerrRequest[] } | null>(null);
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const q = useQuery({ queryKey: ["app", app.id, "requests", filter, page], refetchInterval: 30_000,
    queryFn: () => api<Page>(`/api/apps/${app.id}/requests?filter=${filter}&page=${page}`) });
  const act = useMutation({
    mutationFn: (v: { action: "approve" | "decline"; items: SeerrRequest[] }) =>
      api(`/api/apps/${app.id}/requests/action`, { method: "POST", json: { action: v.action, ids: v.items.map((i) => i.id), labels: v.items.map((i) => i.title ?? `#${i.id}`) } }),
    onSuccess: (_d, v) => {
      const what = v.items.length === 1 ? `"${v.items[0].title ?? `Request #${v.items[0].id}`}"` : `${v.items.length} requests`;
      toast.success(`${v.action === "approve" ? "Approved" : "Declined"} ${what}`, { description: v.action === "approve" ? "Seerr sends it to Sonarr/Radarr to search." : undefined });
      setPending(null); setSelected(new Set());
      qc.invalidateQueries({ queryKey: ["app", app.id, "requests"] });
    },
    onError: (e) => toast.error("Couldn't update the request", { description: appErr(e) }),
  });

  const data = q.data;
  const items = data?.items ?? [];
  const pendingItems = items.filter((i) => i.status === "pending");
  const selItems = items.filter((i) => selected.has(i.id));
  const open = (r: SeerrRequest) => `${app.native_url}/${r.type === "tv" ? "tv" : "movie"}/${r.tmdb_id}`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Request filter" className="flex flex-wrap rounded-xl border border-border bg-card p-0.5">
          {FILTERS.map(([k, l]) => {
            const n = data?.counts?.[k === "all" ? "total" : k];
            return (
              <button key={k} role="tab" aria-selected={filter === k} onClick={() => { setFilter(k); setPage(1); setSelected(new Set()); }}
                className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", filter === k ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
                {l}{n != null && <span className={cn("rounded-full px-1.5 text-[11px] tabular", k === "pending" && n ? "bg-warn/15 text-warn" : "bg-fg/[0.06] text-faint")}>{n}</span>}
              </button>
            );
          })}
        </div>
        {!ro && pendingItems.length > 1 && (
          <Button size="sm" className="ms-auto" onClick={() => setSelected(selected.size === pendingItems.length ? new Set() : new Set(pendingItems.map((i) => i.id)))}>
            {selected.size === pendingItems.length ? "Clear selection" : `Select all ${pendingItems.length} pending`}
          </Button>
        )}
      </div>

      {selItems.length > 0 && !ro && (
        <div className="sticky top-16 z-20 flex items-center gap-2 rounded-xl border border-border-strong bg-elevated px-4 py-2 shadow-lg">
          <span className="text-sm font-medium">{selItems.length} selected</span>
          <div className="ms-auto flex gap-2">
            <Button size="sm" variant="primary" onClick={() => setPending({ action: "approve", items: selItems })}><Check /> Approve</Button>
            <Button size="sm" variant="danger-outline" onClick={() => setPending({ action: "decline", items: selItems })}><X /> Decline</Button>
          </div>
        </div>
      )}

      {q.isLoading ? <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-48 rounded-2xl" />)}</div>
        : q.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load requests" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : items.length === 0 ? <EmptyState icon={Inbox} title={filter === "pending" ? "No requests waiting" : "No requests here"}>{filter === "pending" ? "You're all caught up." : "Try another filter."}</EmptyState>
        : (
          <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-label="Requests">
            {items.map((r) => <RequestCard key={r.id} app={app} r={r} ro={ro} selected={selected.has(r.id)} open={open(r)}
              onSelect={() => setSelected((s) => { const n = new Set(s); if (n.has(r.id)) n.delete(r.id); else n.add(r.id); return n; })}
              onAction={(action) => setPending({ action, items: [r] })} />)}
          </ul>
        )}

      {data && data.pages > 1 && (
        <div className="flex items-center justify-center gap-3 text-sm">
          <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} aria-label="Previous page"><ChevronLeft className="rtl:rotate-180" /></Button>
          <span className="tabular text-muted">Page {data.page} of {data.pages} · {data.total} requests</span>
          <Button size="sm" variant="ghost" disabled={page >= data.pages} onClick={() => setPage((p) => p + 1)} aria-label="Next page"><ChevronRight className="rtl:rotate-180" /></Button>
        </div>
      )}

      {pending && (
        <ConfirmDialog open onOpenChange={(o) => !o && setPending(null)} destructive={pending.action === "decline"} busy={act.isPending}
          title={`${pending.action === "approve" ? "Approve" : "Decline"} ${pending.items.length === 1 ? `"${pending.items[0].title ?? `request #${pending.items[0].id}`}"` : `${pending.items.length} requests`}?`}
          description={pending.action === "approve" ? "Seerr sends approved requests to Sonarr/Radarr, which start searching right away." : "The requester is notified. They can request it again later."}
          diff={pending.items.slice(0, 6).map((i) => ({ field: `${i.title ?? `#${i.id}`}${i.year ? ` (${i.year})` : ""}`, from: "Pending", to: pending.action === "approve" ? "Approved" : "Declined" }))}
          confirmLabel={pending.action === "approve" ? "Approve" : "Decline"} onConfirm={() => act.mutate(pending)}>
          {pending.items.length > 6 && <p className="text-xs text-muted">…and {pending.items.length - 6} more.</p>}
        </ConfirmDialog>
      )}
    </div>
  );
}

function RequestCard({ app, r, ro, selected, open, onSelect, onAction }: {
  app: Integration; r: SeerrRequest; ro: boolean; selected: boolean; open: string; onSelect: () => void; onAction: (a: "approve" | "decline") => void;
}) {
  const [failed, setFailed] = useState(false);
  const img = r.poster && !failed ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(r.poster)}` : null;
  return (
    <li>
      <Card className={cn("flex h-full gap-4 p-4", selected && "ring-1 ring-fg/30")}>
        <div className="aspect-[2/3] w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-bg-subtle">
          {img ? <img src={img} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint"><ImageOff className="size-4" /></div>}
        </div>
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-start gap-2">
            <h3 className="min-w-0 flex-1 truncate font-semibold" title={r.title}>{r.title ?? `Request #${r.id}`}{r.year && <span className="font-normal text-faint"> ({r.year})</span>}</h3>
            {!ro && r.status === "pending" && <input type="checkbox" aria-label={`Select ${r.title ?? r.id}`} checked={selected} onChange={onSelect} className="mt-1 size-4" />}
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Pill>{r.type === "tv" ? "Series" : "Movie"}{r.is4k ? " · 4K" : ""}</Pill>
            <Pill tone={REQ_TONE[r.status] ?? "muted"}>{r.status}</Pill>
            {r.status !== "pending" && r.status !== "declined" && <Pill tone={MEDIA_TONE[r.media_status] ?? "muted"}>{r.media_status}</Pill>}
          </div>
          {r.seasons.length > 0 && <p className="mt-1.5 text-xs text-muted">{seasonsLabel(r.seasons)}</p>}
          <p className="mt-1 text-xs text-faint">{r.requested_by ?? "Someone"} · {timeAgo(r.created_at)}{r.modified_by && r.status !== "pending" ? ` · ${r.status} by ${r.modified_by}` : ""}</p>
          <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-3">
            {!ro && r.status === "pending" && (
              <>
                <Button size="sm" variant="primary" onClick={() => onAction("approve")} aria-label={`Approve ${r.title ?? r.id}`}><Check /> Approve</Button>
                <Button size="sm" variant="ghost" onClick={() => onAction("decline")} aria-label={`Decline ${r.title ?? r.id}`}><X /> Decline</Button>
              </>
            )}
            <a href={open} target="_blank" rel="noreferrer" className="ms-auto inline-flex items-center gap-1 text-xs text-muted hover:text-fg"><ExternalLink className="size-3" />Seerr</a>
            <Link to={timelineHref({ type: r.type === "tv" ? "series" : "movie", title: r.title, tmdb: r.tmdb_id, tvdb: r.tvdb_id, year: r.year }) ?? "/timeline"}
              className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg" aria-label={`Media timeline for ${r.title ?? `request ${r.id}`}`}><GitCommitHorizontal className="size-3" />Timeline</Link>
          </div>
        </div>
      </Card>
    </li>
  );
}
