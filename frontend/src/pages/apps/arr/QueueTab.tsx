import { Fragment, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, AlertTriangle, ArrowDownUp, Ban, ChevronRight, Download, Import, Inbox, MoreHorizontal, RefreshCw, Search, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp, useArrCommand } from "@/lib/apps";
import { useLiveIntegrations } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatBytes } from "@/lib/utils";

export interface QueueItem {
  id: number; release: string; media_title: string; label: string; media_id: number | null; quality: string | null; languages: string[];
  size: number | null; size_left: number | null; progress: number | null; time_left: string | null; eta: string | null;
  status: string; tracked_status: string; tracked_state: string; attention: boolean; messages: string[];
  protocol: string | null; client: string | null; download_id: string | null; indexer: string | null; output_path: string | null; added: string | null;
}

type Filter = "all" | "downloading" | "attention" | "importing" | "waiting";
type SortKey = "title" | "progress" | "size" | "time" | "status";

export function statusOf(i: QueueItem): { label: string; tone: "ok" | "warn" | "err" | "muted" | "info"; group: Filter } {
  if (i.tracked_state === "importBlocked") return { label: "Import blocked", tone: "err", group: "attention" };
  if (i.tracked_state === "failedPending" || i.status === "failed") return { label: "Failed", tone: "err", group: "attention" };
  if (i.tracked_status === "warning" || i.tracked_status === "error") return { label: i.tracked_state === "importPending" ? "Import pending" : "Warning", tone: "warn", group: "attention" };
  if (i.tracked_state === "importPending" || i.tracked_state === "importing" || i.status === "completed") return { label: "Importing", tone: "ok", group: "importing" };
  if (i.status === "downloading") return { label: "Downloading", tone: "info", group: "downloading" };
  if (i.status === "delay") return { label: "Delayed", tone: "muted", group: "waiting" };
  if (i.status === "paused") return { label: "Paused", tone: "muted", group: "waiting" };
  return { label: i.status ? i.status[0].toUpperCase() + i.status.slice(1) : "Queued", tone: "muted", group: "waiting" };
}

function seconds(t: string | null): number {
  if (!t) return Number.MAX_SAFE_INTEGER;
  const m = t.match(/^(?:(\d+)\.)?(\d+):(\d+):(\d+)/);
  return m ? (Number(m[1] ?? 0) * 86400 + Number(m[2]) * 3600 + Number(m[3]) * 60 + Number(m[4])) : Number.MAX_SAFE_INTEGER;
}

function prettyTime(t: string | null): string {
  const s = seconds(t);
  if (s === Number.MAX_SAFE_INTEGER) return "–";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${Math.max(m, s > 0 ? 1 : 0)}m`;
}

interface RemoveOpts { remove_from_client: boolean; blocklist: boolean; skip_redownload: boolean }

export function ArrQueueTab({ app }: { app: Integration }) {
  const q = useApp<{ total: number; items: QueueItem[] }>(app.id, "queue", { refetchMs: 5000 });
  const integrations = useLiveIntegrations();
  const qc = useQueryClient();
  const cmd = useArrCommand(app);
  const navigate = useNavigate();
  const importLink = (i: QueueItem) => `/app/${app.id}/manual-import?downloadId=${encodeURIComponent(i.download_id ?? "")}`;
  const ro = isReadOnly(app);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "time", dir: 1 });
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [removing, setRemoving] = useState<{ items: QueueItem[]; preset: Partial<RemoveOpts> } | null>(null);
  const [opts, setOpts] = useState<RemoveOpts>({ remove_from_client: true, blocklist: false, skip_redownload: false });

  const items = q.data?.items ?? [];
  const counts = useMemo(() => {
    const c: Record<Filter, number> = { all: items.length, downloading: 0, attention: 0, importing: 0, waiting: 0 };
    for (const i of items) c[statusOf(i).group]++;
    return c;
  }, [items]);
  const rows = useMemo(() => {
    const needle = search.toLowerCase();
    const r = items.filter((i) => (filter === "all" || statusOf(i).group === filter) && (!needle || `${i.media_title} ${i.label} ${i.release}`.toLowerCase().includes(needle)));
    const key = (i: QueueItem): number | string => ({ title: `${i.media_title} ${i.label}`.toLowerCase(), progress: i.progress ?? 0, size: i.size ?? 0, time: seconds(i.time_left), status: statusOf(i).label }[sort.key]);
    return [...r].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * sort.dir);
  }, [items, filter, search, sort]);

  const remove = useMutation({
    mutationFn: (v: { items: QueueItem[]; opts: RemoveOpts }) =>
      api(`/api/apps/${app.id}/queue/remove`, { method: "POST", json: { ids: v.items.map((i) => i.id), ...v.opts, labels: v.items.map((i) => `${i.media_title} ${i.label}`.trim()) } }),
    onSuccess: (_d, v) => {
      toast.success(`Removed ${v.items.length === 1 ? v.items[0].media_title : `${v.items.length} items`} from the queue`,
        { description: [v.opts.remove_from_client && "deleted from client", v.opts.blocklist && "release blocklisted", v.opts.blocklist && !v.opts.skip_redownload && "searching for another release"].filter(Boolean).join(" · ") });
      setSelected(new Set()); setRemoving(null);
      qc.invalidateQueries({ queryKey: ["app", app.id, "queue"] });
    },
    onError: (e) => toast.error("Couldn't remove", { description: appErr(e) }),
  });
  const grab = useMutation({
    mutationFn: (ids: number[]) => api(`/api/apps/${app.id}/queue/grab`, { method: "POST", json: { ids } }),
    onSuccess: () => { toast.success("Sent to download client"); qc.invalidateQueries({ queryKey: ["app", app.id, "queue"] }); },
    onError: (e) => toast.error("Couldn't grab", { description: appErr(e) }),
  });

  const clientLink = (i: QueueItem) => {
    const type = i.protocol === "usenet" ? "sabnzbd" : i.protocol === "torrent" ? "qbittorrent" : null;
    const match = (integrations.data ?? []).filter((x) => x.enabled && x.type === type);
    const exact = match.find((x) => x.name.toLowerCase() === (i.client ?? "").toLowerCase()) ?? (match.length === 1 ? match[0] : undefined);
    return exact ? `/app/${exact.id}/queue${i.download_id ? `?id=${encodeURIComponent(i.download_id)}` : ""}` : null;
  };
  const openRemove = (list: QueueItem[], preset: Partial<RemoveOpts> = {}) => {
    setOpts({ remove_from_client: true, blocklist: false, skip_redownload: false, ...preset });
    setRemoving({ items: list, preset });
  };
  const toggleSel = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const allSel = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const selItems = items.filter((i) => selected.has(i.id));

  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load the queue" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;

  const Th = ({ k, children, className }: { k?: SortKey; children: React.ReactNode; className?: string }) => (
    <th className={cn("px-3 py-2.5 text-start text-xs font-medium text-faint", className)} aria-sort={k && sort.key === k ? (sort.dir === 1 ? "ascending" : "descending") : undefined}>
      {k ? <button className="inline-flex items-center gap-1 hover:text-fg" onClick={() => setSort((s) => ({ key: k, dir: s.key === k ? (s.dir === 1 ? -1 : 1) : 1 }))}>{children}<ArrowDownUp className={cn("size-3", sort.key === k ? "text-fg" : "opacity-40")} /></button> : children}
    </th>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Queue filter" className="flex flex-wrap rounded-xl border border-border bg-card p-0.5">
          {([["all", "All"], ["downloading", "Downloading"], ["attention", "Needs attention"], ["importing", "Importing"], ["waiting", "Waiting"]] as [Filter, string][]).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={filter === k} onClick={() => setFilter(k)}
              className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", filter === k ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              {l}<span className={cn("rounded-full px-1.5 text-[11px] tabular", k === "attention" && counts.attention ? "bg-warn/15 text-warn" : "bg-fg/[0.06] text-faint")}>{counts[k]}</span>
            </button>
          ))}
        </div>
        <div className="relative ms-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search queue" aria-label="Search queue" className="h-8 ps-9" />
        </div>
        {!ro && <Button size="sm" variant="ghost" onClick={() => cmd.mutate({ action: "check_downloads", label: "Check finished downloads" })} disabled={cmd.isPending}><RefreshCw className={cn(cmd.isPending && "animate-spin")} /> Check downloads</Button>}
      </div>

      {selItems.length > 0 && !ro && (
        <div className="sticky top-16 z-20 flex items-center gap-2 rounded-xl border border-border-strong bg-elevated px-4 py-2 shadow-lg">
          <span className="text-sm font-medium">{selItems.length} selected</span>
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
          <div className="ms-auto flex gap-2">
            {selItems.some((i) => i.status === "delay") && <Button size="sm" onClick={() => grab.mutate(selItems.filter((i) => i.status === "delay").map((i) => i.id))}><Download /> Grab now</Button>}
            <Button size="sm" variant="secondary" onClick={() => openRemove(selItems, { blocklist: true })}><Ban /> Blocklist & search</Button>
            <Button size="sm" variant="danger-outline" onClick={() => openRemove(selItems)}><Trash2 /> Remove</Button>
          </div>
        </div>
      )}

      {rows.length === 0 ? (
        <EmptyState icon={Inbox} title={items.length ? "Nothing matches this filter" : "The queue is empty"}>{items.length ? "Try another filter or clear the search." : `${app.name} isn't downloading anything right now.`}</EmptyState>
      ) : (
        <Card className="overflow-hidden">
          <div className="max-h-[70vh] overflow-auto scrollbar-thin">
            <table className="w-full min-w-[820px] text-sm">
              <thead className="sticky top-0 z-10 bg-elevated shadow-[0_1px_0_var(--border)]">
                <tr>
                  {!ro && <th className="w-10 px-3 py-2.5"><input type="checkbox" aria-label="Select all" checked={allSel} onChange={() => setSelected(allSel ? new Set() : new Set(rows.map((r) => r.id)))} className="size-4 accent-current" /></th>}
                  <Th k="title">Title</Th><Th>Quality</Th><Th k="progress" className="w-48">Progress</Th><Th k="size">Size</Th><Th k="time">Time left</Th><Th k="status">Status</Th><Th>Client</Th><th className="w-10" />
                </tr>
              </thead>
              <tbody>
                {rows.map((i) => {
                  const st = statusOf(i);
                  const open = expanded.has(i.id);
                  const link = clientLink(i);
                  return (
                    <Fragment key={i.id}>
                      <tr className={cn("border-b border-border align-middle transition-colors hover:bg-fg/[0.02]", selected.has(i.id) && "bg-fg/[0.04]")}>
                        {!ro && <td className="px-3"><input type="checkbox" aria-label={`Select ${i.media_title}`} checked={selected.has(i.id)} onChange={() => toggleSel(i.id)} className="size-4" /></td>}
                        <td className="max-w-[22rem] px-3 py-2.5">
                          <button className="flex w-full items-start gap-1.5 text-start" onClick={() => setExpanded((s) => { const n = new Set(s); if (n.has(i.id)) n.delete(i.id); else n.add(i.id); return n; })} aria-expanded={open}>
                            <ChevronRight className={cn("mt-0.5 size-3.5 shrink-0 text-faint transition-transform", open && "rotate-90")} />
                            <span className="min-w-0">
                              <span className="block truncate font-medium">{i.media_title}{i.label && <span className="font-normal text-muted"> · {i.label}</span>}</span>
                              <span className="block truncate text-xs text-faint" title={i.release}>{i.release}</span>
                            </span>
                          </button>
                        </td>
                        <td className="px-3 text-xs text-muted">{i.quality ?? "–"}</td>
                        <td className="px-3"><div className="flex items-center gap-2"><Bar value={i.progress} accent={app.accent} label={`${i.media_title} progress`} /><span className="w-10 shrink-0 text-end text-xs tabular text-muted">{i.progress != null ? `${Math.round(i.progress)}%` : "–"}</span></div></td>
                        <td className="px-3 text-xs tabular text-muted">{formatBytes(i.size)}</td>
                        <td className="px-3 text-xs tabular text-muted">{prettyTime(i.time_left)}</td>
                        <td className="px-3"><Pill tone={st.tone}>{st.tone === "err" ? <AlertOctagon className="size-3" /> : st.tone === "warn" ? <AlertTriangle className="size-3" /> : null}{st.label}</Pill></td>
                        <td className="px-3 text-xs">{link ? <Link to={link} className="text-muted underline-offset-2 hover:text-fg hover:underline">{i.client}</Link> : <span className="text-muted">{i.client ?? "–"}</span>}</td>
                        <td className="px-2">
                          {!ro && (
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${i.media_title}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
                              <DropdownMenuContent>
                                {i.status === "delay" && <DropdownMenuItem onSelect={() => grab.mutate([i.id])}><Download /> Grab now</DropdownMenuItem>}
                                {i.download_id && st.group !== "waiting" && <DropdownMenuItem onSelect={() => navigate(importLink(i))}><Import /> Import manually…</DropdownMenuItem>}
                                <DropdownMenuItem onSelect={() => openRemove([i], { blocklist: true })}><Ban /> Blocklist & search again</DropdownMenuItem>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem onSelect={() => openRemove([i])} className="text-err [&_svg]:text-err"><Trash2 /> Remove…</DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          )}
                        </td>
                      </tr>
                      {open && (
                        <tr className="border-b border-border bg-bg-subtle/60">
                          <td colSpan={ro ? 8 : 9} className="px-10 py-3 text-xs">
                            {i.messages.length > 0 && <ul className="mb-2 space-y-1">{i.messages.map((m, k) => <li key={k} className={cn("flex gap-1.5", i.attention ? "text-warn" : "text-muted")}><AlertTriangle className="mt-px size-3 shrink-0" />{m}</li>)}</ul>}
                            {i.attention && i.download_id && !ro && <Button size="sm" className="mb-3" onClick={() => navigate(importLink(i))}><Import /> Import manually</Button>}
                            <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-muted sm:grid-cols-4">
                              <div><dt className="text-faint">Indexer</dt><dd>{i.indexer ?? "–"}</dd></div>
                              <div><dt className="text-faint">Protocol</dt><dd>{i.protocol ?? "–"}</dd></div>
                              <div><dt className="text-faint">Languages</dt><dd>{i.languages.join(", ") || "–"}</dd></div>
                              <div><dt className="text-faint">State</dt><dd>{i.tracked_state || i.status}</dd></div>
                              <div className="col-span-2 sm:col-span-4"><dt className="text-faint">Output path</dt><dd className="break-all font-mono">{i.output_path ?? "–"}</dd></div>
                              <div className="col-span-2 sm:col-span-4"><dt className="text-faint">Download ID</dt><dd className="break-all font-mono">{i.download_id ?? "–"}</dd></div>
                            </dl>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {removing && (
        <ConfirmDialog open onOpenChange={(o) => !o && setRemoving(null)} destructive busy={remove.isPending}
          title={removing.items.length === 1 ? `Remove "${removing.items[0].media_title}" from the queue?` : `Remove ${removing.items.length} items from the queue?`}
          description={<ul className="mt-1 max-h-28 space-y-0.5 overflow-auto text-xs">{removing.items.slice(0, 6).map((i) => <li key={i.id} className="truncate">• {i.release}</li>)}{removing.items.length > 6 && <li>…and {removing.items.length - 6} more</li>}</ul>}
          diff={[{ field: "In queue", from: `${removing.items.length} item${removing.items.length === 1 ? "" : "s"}`, to: "removed" },
            ...(opts.remove_from_client ? [{ field: "Download client", from: "kept", to: "deleted (with data)" }] : []),
            ...(opts.blocklist ? [{ field: "Release", from: "allowed", to: "blocklisted" }] : [])]}
          confirmText={removing.items.length === 1 ? removing.items[0].media_title : `remove ${removing.items.length}`}
          confirmLabel="Remove" onConfirm={() => remove.mutate({ items: removing.items, opts })}>
          <div className="space-y-3 rounded-xl border border-border p-3">
            <OptRow id="o-client" label="Remove from download client" help="Deletes the download and its files from the client." checked={opts.remove_from_client} onChange={(v) => setOpts((o) => ({ ...o, remove_from_client: v }))} />
            <OptRow id="o-block" label="Add release to blocklist" help="Prevents this exact release from being grabbed again." checked={opts.blocklist} onChange={(v) => setOpts((o) => ({ ...o, blocklist: v, skip_redownload: v ? o.skip_redownload : false }))} />
            {opts.blocklist && <OptRow id="o-skip" label="Don't search for a replacement" help="By default a blocklisted item triggers a new search." checked={opts.skip_redownload} onChange={(v) => setOpts((o) => ({ ...o, skip_redownload: v }))} />}
          </div>
        </ConfirmDialog>
      )}
    </div>
  );
}

function OptRow({ id, label, help, checked, onChange }: { id: string; label: string; help: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <div><Label htmlFor={id}>{label}</Label><p className="text-xs text-faint">{help}</p></div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
    </div>
  );
}
