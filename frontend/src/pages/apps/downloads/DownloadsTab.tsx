import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import { toast } from "sonner";
import { AlertOctagon, ArrowDown, ArrowDownUp, ArrowUp, ChevronRight, Gauge, Inbox, MoreHorizontal, Pause, Play, RefreshCw, Radio, Search, Snail, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import { GROUPS, GROUP_TONE, deleteConfirmText, filterItems, groupCounts, isPaused, parseHms, type DownloadItem, type DownloadsData } from "@/lib/downloads";
import { useHome } from "@/lib/home";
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
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatBytes, formatEta, formatSpeed } from "@/lib/utils";
import { SpeedChart, type SpeedPoint } from "./SpeedChart";

type SortKey = "name" | "size" | "progress" | "dl" | "ul" | "eta" | "ratio" | "added";

export function DownloadsTab({ app }: { app: Integration }) {
  const q = useApp<DownloadsData>(app.id, "downloads", { refetchMs: 2500 });
  const home = useHome(0);
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const isQb = app.type === "qbittorrent";
  const [params, setParams] = useSearchParams();
  const [group, setGroup] = useState("all");
  const [category, setCategory] = useState("all");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: isQb ? "added" : "name", dir: isQb ? -1 : 1 });
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [highlight, setHighlight] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<DownloadItem[] | null>(null);
  const [deleteFiles, setDeleteFiles] = useState(false);
  const [points, setPoints] = useState<SpeedPoint[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Live speed series: seeded from the poller's history, then extended by each fetch.
  useEffect(() => {
    const seed = home.data?.widgets[String(app.id)]?.history;
    if (seed?.length && points.length === 0) setPoints(seed.map((p) => ({ t: p.t, dl: p.dl, ul: p.ul })));
  }, [home.data, app.id, points.length]);
  useEffect(() => {
    if (!q.data) return;
    const pt = { t: Math.floor(q.dataUpdatedAt / 1000), dl: q.data.speed.dl ?? 0, ul: q.data.speed.ul ?? 0 };
    setPoints((p) => (p.length && p[p.length - 1].t === pt.t ? p : [...p, pt].slice(-180)));
  }, [q.data, q.dataUpdatedAt]);

  const data = q.data;
  const items = data?.items ?? [];
  const counts = useMemo(() => groupCounts(items), [items]);
  const rows = useMemo(() => {
    const key = (i: DownloadItem): number | string => ({
      name: i.name.toLowerCase(), size: i.size ?? 0, progress: i.progress, dl: i.dl_speed ?? 0, ul: i.ul_speed ?? 0,
      eta: i.eta ?? parseHms(i.time_left) ?? Number.MAX_SAFE_INTEGER, ratio: i.ratio ?? 0, added: i.added ?? "",
    }[sort.key]);
    return [...filterItems(items, group, category, search)].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * sort.dir);
  }, [items, group, category, search, sort]);

  const virt = useVirtualizer({ count: rows.length, getScrollElement: () => scrollRef.current, estimateSize: () => 58, overscan: 8, getItemKey: (i) => rows[i].id });

  // Deep link from Sonarr/Radarr queue: ?id=<hash|nzo_id>
  const target = params.get("id");
  useEffect(() => {
    if (!target || !items.length) return;
    const t = target.toLowerCase();
    const hit = items.find((i) => i.id.toLowerCase() === t);
    if (!hit) { toast.message("That download is no longer in the client", { description: target }); setParams((p) => { p.delete("id"); return p; }, { replace: true }); return; }
    setGroup("all"); setCategory("all"); setSearch("");
    setHighlight(hit.id); setExpanded((s) => new Set(s).add(hit.id));
    setParams((p) => { p.delete("id"); return p; }, { replace: true });
  }, [target, items, setParams]);
  useEffect(() => {
    if (!highlight) return;
    const timer = setTimeout(() => setHighlight(null), 6000);
    return () => clearTimeout(timer);
  }, [highlight]);
  useEffect(() => {
    if (!highlight) return;
    const idx = rows.findIndex((r) => r.id === highlight);
    if (idx >= 0) virt.scrollToIndex(idx, { align: "center" });
  }, [highlight, rows, virt]);

  const invalidate = () => qc.invalidateQueries({ queryKey: ["app", app.id, "downloads"] });
  const act = useMutation({
    mutationFn: (v: { action: string; ids: string[]; delete_files?: boolean; labels?: string[] }) =>
      api(`/api/apps/${app.id}/downloads/action`, { method: "POST", json: { delete_files: false, labels: [], ...v } }),
    onSettled: invalidate,
  });
  const client = useMutation({
    mutationFn: (v: { action: string; value?: number | string }) => api<{ alt_speed?: boolean }>(`/api/apps/${app.id}/client`, { method: "POST", json: v }),
    onSettled: invalidate,
  });

  /** D2: reversible state changes apply instantly with Undo. */
  const pauseResume = (list: DownloadItem[], action: "pause" | "resume") => {
    const ids = list.map((i) => i.id);
    const what = list.length === 1 ? `"${list[0].name}"` : `${list.length} downloads`;
    act.mutate({ action, ids, labels: list.map((i) => i.name) }, {
      onSuccess: () => toast.success(`${action === "pause" ? "Paused" : "Resumed"} ${what}`, {
        action: { label: "Undo", onClick: () => act.mutate({ action: action === "pause" ? "resume" : "pause", ids }) } }),
      onError: (e) => toast.error(`Couldn't ${action}`, { description: appErr(e) }),
    });
    setSelected(new Set());
  };
  const simple = (list: DownloadItem[], action: "recheck" | "reannounce") =>
    act.mutate({ action, ids: list.map((i) => i.id), labels: list.map((i) => i.name) }, {
      onSuccess: () => toast.success(`${action === "recheck" ? "Recheck" : "Reannounce"} started for ${list.length} torrent${list.length === 1 ? "" : "s"}`),
      onError: (e) => toast.error(`Couldn't ${action}`, { description: appErr(e) }),
    });
  const runClient = (action: string, value: number | undefined, undo: { action: string; value?: number } | null, msg: string) =>
    client.mutate({ action, value }, {
      onSuccess: () => toast.success(msg, undo ? { action: { label: "Undo", onClick: () => client.mutate(undo) } } : undefined),
      onError: (e) => toast.error("Couldn't update the client", { description: appErr(e) }),
    });
  const confirmDelete = () => {
    if (!deleting) return;
    act.mutate({ action: "delete", ids: deleting.map((i) => i.id), delete_files: deleteFiles, labels: deleting.map((i) => i.name) }, {
      onSuccess: () => { toast.success(`Removed ${deleting.length === 1 ? `"${deleting[0].name}"` : `${deleting.length} downloads`}`, { description: deleteFiles ? "Files deleted from disk" : "Files kept on disk" }); setDeleting(null); setSelected(new Set()); },
      onError: (e) => toast.error("Couldn't remove", { description: appErr(e) }),
    });
  };

  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-56 rounded-2xl" /><Skeleton className="h-80 rounded-2xl" /></div>;
  if (q.isError || !data) return <EmptyState icon={AlertOctagon} title="Couldn't load downloads" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;

  const selItems = items.filter((i) => selected.has(i.id));
  const allSel = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const groups = GROUPS[data.client];
  const cols = isQb ? "grid-cols-[2.25rem_minmax(16rem,1fr)_5.5rem_10rem_8.5rem_6rem_6rem_5rem_4rem_5.5rem_2.5rem]" : "grid-cols-[2.25rem_minmax(16rem,1fr)_7rem_5.5rem_10rem_7.5rem_6rem_2.5rem]";
  const Th = ({ k, children, end }: { k?: SortKey; children?: React.ReactNode; end?: boolean }) => (
    <div role="columnheader" className={cn("px-2 py-2.5 text-xs font-medium text-faint", end && "text-end")} aria-sort={k && sort.key === k ? (sort.dir === 1 ? "ascending" : "descending") : undefined}>
      {k ? <button className="inline-flex items-center gap-1 hover:text-fg" onClick={() => setSort((s) => ({ key: k, dir: s.key === k ? (s.dir === 1 ? -1 : 1) : (k === "name" ? 1 : -1) }))}>{children}<ArrowDownUp className={cn("size-3", sort.key === k ? "text-fg" : "opacity-40")} /></button> : children}
    </div>
  );

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <div className="flex flex-wrap items-end gap-6">
            <div><p className="text-xs text-faint">Download</p><p className="flex items-center gap-1 text-2xl font-semibold tracking-tight tabular"><ArrowDown className="size-5 text-ok" />{formatSpeed(data.speed.dl)}</p>
              <p className="text-[11px] text-faint">{data.speed.dl_limit ? `Limit ${formatSpeed(data.speed.dl_limit)}` : "No limit"}</p></div>
            {isQb && <div><p className="text-xs text-faint">Upload</p><p className="flex items-center gap-1 text-xl font-semibold tracking-tight text-muted tabular"><ArrowUp className="size-4" />{formatSpeed(data.speed.ul)}</p>
              <p className="text-[11px] text-faint">{data.speed.ul_limit ? `Limit ${formatSpeed(data.speed.ul_limit)}` : "No limit"}</p></div>}
            {!isQb && data.time_left && <div><p className="text-xs text-faint">Time left</p><p className="text-xl font-semibold tabular">{data.time_left}</p><p className="text-[11px] text-faint">{data.size_left} left{data.disk_free ? ` · ${data.disk_free} GB free` : ""}</p></div>}
            <div className="ms-auto flex gap-1.5">
              {data.alt_speed && <Pill tone="info"><Snail className="size-3" />Alternative speed</Pill>}
              {data.paused && <Pill tone="warn"><Pause className="size-3" />Paused</Pill>}
              {data.speed_limit_pct && <Pill tone="info"><Gauge className="size-3" />Limited to {data.speed_limit_pct}%</Pill>}
            </div>
          </div>
          <div className="mt-3"><SpeedChart points={points} accent={app.accent} showUpload={isQb} /></div>
        </Card>
        <Card className="space-y-4 p-5">
          <h2 className="text-sm font-semibold">Client controls</h2>
          {ro ? <p className="text-sm text-muted">Read-only mode: controls are hidden.</p> : isQb ? (
            <>
              <div className="flex items-start justify-between gap-3">
                <div><Label htmlFor="alt">Alternative speed limits</Label><p className="text-xs text-faint">Use the slower limits set in qBittorrent.</p></div>
                <Switch id="alt" checked={!!data.alt_speed} disabled={client.isPending} onCheckedChange={(v) => runClient("toggle_alt_speed", undefined, { action: "toggle_alt_speed" }, v ? "Alternative speed limits on" : "Alternative speed limits off")} />
              </div>
              <div className="flex gap-2">
                <Button size="sm" className="flex-1" onClick={() => runClient("pause_all", undefined, { action: "resume_all" }, "All torrents paused")}><Pause /> Pause all</Button>
                <Button size="sm" className="flex-1" onClick={() => runClient("resume_all", undefined, { action: "pause_all" }, "All torrents resumed")}><Play /> Resume all</Button>
              </div>
            </>
          ) : (
            <>
              <div className="flex items-start justify-between gap-3">
                <div><Label htmlFor="sabrun">Downloading</Label><p className="text-xs text-faint">Pause or resume the whole SABnzbd queue.</p></div>
                <Switch id="sabrun" checked={!data.paused} disabled={client.isPending} onCheckedChange={(v) => runClient(v ? "resume_all" : "pause_all", undefined, { action: v ? "pause_all" : "resume_all" }, v ? "Queue resumed" : "Queue paused")} />
              </div>
              <div>
                <Label>Speed limit</Label>
                <div role="radiogroup" aria-label="Speed limit" className="mt-1.5 grid grid-cols-4 gap-1 rounded-xl border border-border p-0.5">
                  {[100, 75, 50, 25].map((pct) => {
                    const cur = data.speed_limit_pct ?? 100;
                    return (
                      <button key={pct} role="radio" aria-checked={cur === pct} disabled={client.isPending}
                        onClick={() => cur !== pct && runClient("set_speed_limit", pct, { action: "set_speed_limit", value: cur }, pct === 100 ? "Speed limit removed" : `Speed limited to ${pct}%`)}
                        className={cn("rounded-lg py-1.5 text-sm", cur === pct ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>{pct === 100 ? "Off" : `${pct}%`}</button>
                    );
                  })}
                </div>
                <p className="mt-1 text-[11px] text-faint">Percent of the maximum line speed set in SABnzbd.</p>
              </div>
            </>
          )}
          <dl className="grid grid-cols-2 gap-3 border-t border-border pt-4 text-sm">
            {groups.filter((g) => g.id !== "all").slice(0, 4).map((g) => <div key={g.id}><dt className="text-xs text-faint">{g.label}</dt><dd className="font-semibold tabular">{counts[g.id] ?? 0}</dd></div>)}
          </dl>
        </Card>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Status filter" className="flex flex-wrap rounded-xl border border-border bg-card p-0.5">
          {groups.map((g) => (
            <button key={g.id} role="tab" aria-selected={group === g.id} onClick={() => setGroup(g.id)}
              className={cn("flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm", group === g.id ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              {g.label}<span className={cn("rounded-full px-1.5 text-[11px] tabular", g.id === "error" && counts.error ? "bg-err/15 text-err" : g.id === "stalled" && counts.stalled ? "bg-warn/15 text-warn" : "bg-fg/[0.06] text-faint")}>{counts[g.id] ?? 0}</span>
            </button>
          ))}
        </div>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm">
          <option value="all">All categories</option>
          {[...new Set([...data.categories, ...items.map((i) => i.category).filter(Boolean)])].sort().map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <div className="relative ms-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={`Search ${isQb ? "torrents" : "queue"}`} aria-label="Search downloads" className="h-8 ps-9" />
        </div>
      </div>

      {selItems.length > 0 && !ro && (
        <div className="sticky top-16 z-20 flex flex-wrap items-center gap-2 rounded-xl border border-border-strong bg-elevated px-4 py-2 shadow-lg">
          <span className="text-sm font-medium">{selItems.length} selected</span>
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
          <div className="ms-auto flex flex-wrap gap-2">
            <Button size="sm" onClick={() => pauseResume(selItems, "pause")}><Pause /> Pause</Button>
            <Button size="sm" onClick={() => pauseResume(selItems, "resume")}><Play /> Resume</Button>
            {isQb && <Button size="sm" onClick={() => simple(selItems, "recheck")}><RefreshCw /> Recheck</Button>}
            <Button size="sm" variant="danger-outline" onClick={() => { setDeleteFiles(false); setDeleting(selItems); }}><Trash2 /> Remove</Button>
          </div>
        </div>
      )}

      {rows.length === 0 ? (
        <EmptyState icon={Inbox} title={items.length ? "Nothing matches these filters" : isQb ? "No torrents" : "The queue is empty"}>
          {items.length ? "Try another status or category, or clear the search." : `${app.name} has nothing ${isQb ? "loaded" : "queued"} right now.`}
        </EmptyState>
      ) : (
        <Card className="overflow-hidden">
          <div ref={scrollRef} className="max-h-[70vh] overflow-auto scrollbar-thin" role="table" aria-label="Downloads" aria-rowcount={rows.length}>
            <div className={cn("sticky top-0 z-10 grid min-w-[1000px] items-center bg-elevated shadow-[0_1px_0_var(--border)]", cols)} role="row">
              <div className="px-2 py-2.5">{!ro && <input type="checkbox" aria-label="Select all" checked={allSel} onChange={() => setSelected(allSel ? new Set() : new Set(rows.map((r) => r.id)))} className="size-4" />}</div>
              <Th k="name">Name</Th>
              {!isQb && <Th>Category</Th>}
              <Th k="size" end>Size</Th><Th k="progress">Progress</Th><Th>Status</Th>
              {isQb ? <><Th k="dl" end>Down</Th><Th k="ul" end>Up</Th><Th k="eta" end>ETA</Th><Th k="ratio" end>Ratio</Th><Th end>Seeds / Peers</Th></> : <Th k="eta" end>Time left</Th>}
              <div />
            </div>
            <div className="relative min-w-[1000px]" style={{ height: virt.getTotalSize() }}>
              {virt.getVirtualItems().map((v) => {
                const i = rows[v.index];
                const open = expanded.has(i.id);
                const paused = isPaused(i);
                return (
                  <div key={v.key} ref={virt.measureElement} data-index={v.index} role="row"
                    className={cn("absolute inset-x-0 border-b border-border transition-colors", selected.has(i.id) && "bg-fg/[0.04]", highlight === i.id && "bg-sky-500/10 ring-1 ring-inset ring-sky-500/50")}
                    style={{ transform: `translateY(${v.start}px)` }}>
                    <div className={cn("grid items-center text-sm", cols)}>
                      <div className="px-2">{!ro && <input type="checkbox" aria-label={`Select ${i.name}`} checked={selected.has(i.id)} onChange={() => setSelected((s) => { const n = new Set(s); if (n.has(i.id)) n.delete(i.id); else n.add(i.id); return n; })} className="size-4" />}</div>
                      <div className="min-w-0 px-2 py-2" role="cell">
                        <button className="flex w-full min-w-0 items-start gap-1.5 text-start" onClick={() => setExpanded((s) => { const n = new Set(s); if (n.has(i.id)) n.delete(i.id); else n.add(i.id); return n; })} aria-expanded={open}>
                          <ChevronRight className={cn("mt-0.5 size-3.5 shrink-0 text-faint transition-transform", open && "rotate-90")} />
                          <span className="min-w-0">
                            <span className="block truncate font-medium" title={i.name}>{i.name}</span>
                            <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-faint">
                              {isQb && i.category && <span>{i.category}</span>}
                              {i.owner && <Link to={`/app/${i.owner.integration_id}/queue`} onClick={(e) => e.stopPropagation()} className="rounded bg-fg/[0.06] px-1 text-muted hover:text-fg" title={i.owner.guessed ? "Guessed from the category name" : "From the app's download client settings"}>{i.owner.name}{i.owner.guessed ? "?" : ""}</Link>}
                              {i.tags.map((t) => <span key={t} className="rounded border border-border px-1">{t}</span>)}
                            </span>
                          </span>
                        </button>
                      </div>
                      {!isQb && <div className="truncate px-2 text-xs text-muted" role="cell">{i.category || "–"}</div>}
                      <div className="px-2 text-end text-xs tabular text-muted" role="cell">{formatBytes(i.size)}</div>
                      <div className="px-2" role="cell"><div className="flex items-center gap-2"><Bar value={i.progress} accent={i.group === "error" ? "var(--color-err)" : app.accent} label={`${i.name} progress`} /><span className="w-10 shrink-0 text-end text-xs tabular text-muted">{Math.floor(i.progress)}%</span></div></div>
                      <div className="px-2" role="cell"><Pill tone={GROUP_TONE[i.group] ?? "muted"}>{i.label}</Pill></div>
                      {isQb ? (
                        <>
                          <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.dl_speed ? formatSpeed(i.dl_speed) : "–"}</div>
                          <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.ul_speed ? formatSpeed(i.ul_speed) : "–"}</div>
                          <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.progress >= 100 ? "–" : formatEta(i.eta)}</div>
                          <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.ratio?.toFixed(2)}</div>
                          <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.seeds ?? 0} ({i.seeds_total ?? 0}) / {i.peers ?? 0} ({i.peers_total ?? 0})</div>
                        </>
                      ) : <div className="px-2 text-end text-xs tabular text-muted" role="cell">{i.time_left && i.time_left !== "0:00:00" && i.group !== "paused" ? i.time_left : "–"}</div>}
                      <div className="px-1" role="cell">
                        {!ro && (
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${i.name}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
                            <DropdownMenuContent>
                              {paused ? <DropdownMenuItem onSelect={() => pauseResume([i], "resume")}><Play /> Resume</DropdownMenuItem> : <DropdownMenuItem onSelect={() => pauseResume([i], "pause")}><Pause /> Pause</DropdownMenuItem>}
                              {isQb && <DropdownMenuItem onSelect={() => simple([i], "recheck")}><RefreshCw /> Force recheck</DropdownMenuItem>}
                              {isQb && <DropdownMenuItem onSelect={() => simple([i], "reannounce")}><Radio /> Reannounce</DropdownMenuItem>}
                              <DropdownMenuSeparator />
                              <DropdownMenuItem onSelect={() => { setDeleteFiles(false); setDeleting([i]); }} className="text-err [&_svg]:text-err"><Trash2 /> Remove…</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        )}
                      </div>
                    </div>
                    {!!i.reasons?.length && <div className="px-2 pb-2 ps-[3.9rem]"><Reasons reasons={i.reasons} app={app.name} brief={!open} tone={i.group === "error" ? "err" : "warn"} className="max-w-3xl max-sm:max-w-[15rem]" /></div>}
                    {open && !!i.in_line?.length && <div className="px-2 pb-2 ps-[3.9rem]"><Reasons reasons={i.in_line} app={app.name} tone="muted" className="max-w-3xl max-sm:max-w-[15rem]" /></div>}
                    {open && (
                      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 bg-bg-subtle/60 px-12 py-3 text-xs text-muted sm:grid-cols-4">
                        {isQb ? (
                          <>
                            <div><dt className="text-faint">Added</dt><dd>{i.added ? new Date(i.added).toLocaleString() : "–"}</dd></div>
                            <div><dt className="text-faint">Completed</dt><dd>{i.completed ? new Date(i.completed).toLocaleString() : "–"}</dd></div>
                            <div><dt className="text-faint">Tracker</dt><dd>{i.tracker ?? "–"}</dd></div>
                            <div><dt className="text-faint">Left</dt><dd>{formatBytes(i.size_left)}</dd></div>
                            <div className="col-span-2 sm:col-span-4"><dt className="text-faint">Save path</dt><dd className="break-all font-mono">{i.save_path ?? "–"}</dd></div>
                          </>
                        ) : (
                          <>
                            <div><dt className="text-faint">Priority</dt><dd>{i.priority ?? "–"}</dd></div>
                            <div><dt className="text-faint">Age</dt><dd>{i.age ?? "–"}</dd></div>
                            <div><dt className="text-faint">Left</dt><dd>{formatBytes(i.size_left)}</dd></div>
                            <div><dt className="text-faint">State</dt><dd>{i.state}</dd></div>
                          </>
                        )}
                        <div className="col-span-2 sm:col-span-4"><dt className="text-faint">{isQb ? "Hash" : "Job ID"}</dt><dd className="break-all font-mono">{i.id}</dd></div>
                      </dl>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </Card>
      )}

      {deleting && (
        <ConfirmDialog open onOpenChange={(o) => !o && setDeleting(null)} destructive busy={act.isPending}
          title={deleting.length === 1 ? `Remove "${deleting[0].name}"?` : `Remove ${deleting.length} downloads?`}
          description={<ul className="mt-1 max-h-28 space-y-0.5 overflow-auto text-xs">{deleting.slice(0, 6).map((i) => <li key={i.id} className="truncate">• {i.name}</li>)}{deleting.length > 6 && <li>…and {deleting.length - 6} more</li>}</ul>}
          diff={[{ field: `In ${app.name}`, from: `${deleting.length} item${deleting.length === 1 ? "" : "s"}`, to: "removed" },
            { field: "Files on disk", from: "present", to: deleteFiles ? "deleted" : "kept" }]}
          confirmText={deleteConfirmText(deleting.length, deleteFiles)} confirmLabel="Remove" onConfirm={confirmDelete}>
          <div className="flex items-start justify-between gap-3 rounded-xl border border-border p-3">
            <div><Label htmlFor="delfiles">Also delete downloaded files</Label><p className="text-xs text-faint">{isQb ? "Seeding stops and the data is removed from disk." : "Partially downloaded files are removed."} If Sonarr/Radarr hasn't imported it yet, it will be lost.</p></div>
            <Switch id="delfiles" checked={deleteFiles} onCheckedChange={setDeleteFiles} />
          </div>
        </ConfirmDialog>
      )}
    </div>
  );
}
