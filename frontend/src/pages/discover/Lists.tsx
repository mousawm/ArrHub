import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckCircle2, History, LayoutGrid, ListPlus, Loader2, MoreHorizontal, Pencil, Plus, RefreshCw, Trash2, TriangleAlert, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { DEFAULT_LIST, discoverKey, listsKey, missingKey, titleKey, useLists, type ListMode, type ListOptions, type ListPreview, type ListsState, type SyncedList, type SyncResult, type Verdict } from "@/lib/discover";
import { utc } from "@/lib/home";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Chip } from "@/components/ui/chip";
import { Select } from "@/components/ui/select";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { cn, timeAgo } from "@/lib/utils";
import { KeyForm } from "./Settings";
import { AppErrors } from "@/components/Reasons";
import { Art, KindIcon } from "./shared";

const VERDICT: Record<Verdict, { label: string; tone: "ok" | "info" | "muted" | "warn" }> = {
  next: { label: "Requested first", tone: "info" }, later: { label: "Later sync", tone: "muted" }, have: { label: "In your apps", tone: "ok" },
  handled: { label: "Stays removed", tone: "muted" }, skip: { label: "Left out", tone: "warn" },
};
const every = (h: number) => (h === 24 ? "day" : h === 168 ? "week" : h === 1 ? "hour" : `${h} hours`);

export const filtersText = (l: ListOptions) =>
  `${l.media !== "both" ? ` · ${l.media === "movie" ? "movies" : "shows"} only` : ""}${l.min_rating ? ` · rated ${l.min_rating}+` : ""}${l.min_year ? ` · from ${l.min_year}` : ""}`;

/** Discover → Lists: lists that request their new titles automatically, and lists to pick from by hand. */
export function ListsTab() {
  const q = useLists();
  const [edit, setEdit] = useState<SyncedList | "new" | null>(null);
  if (q.isLoading) return <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20 rounded-2xl" />)}</div>;
  if (q.isError || !q.data) return <EmptyState icon={TriangleAlert} title="Couldn't load your lists" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <p className="max-w-2xl text-sm text-muted">Let a list request its new titles automatically, a few at a time, or pick what you want from it yourself. An automatic list never brings back a title you removed.</p>
        {d.lists.length > 0 && <Button variant="primary" onClick={() => setEdit("new")}><Plus /> Add list</Button>}
      </div>
      {d.lists.length === 0 ? (
        <EmptyState icon={ListPlus} title="No lists yet" action={<Button variant="primary" onClick={() => setEdit("new")}><Plus /> Add list</Button>}>
          Follow a Trakt list or watchlist, a TMDB list, or a chart like “Popular movies”. It can request new titles automatically, or wait for you to pick.
        </EmptyState>
      ) : <ul className="space-y-2">{d.lists.map((l) => <ListRow key={l.id} l={l} d={d} onEdit={() => setEdit(l)} />)}</ul>}
      {edit && <ListForm key={edit === "new" ? "new" : edit.id} d={d} existing={edit === "new" ? undefined : edit} onClose={() => setEdit(null)} />}
    </div>
  );
}

function ListRow({ l, d, onEdit }: { l: SyncedList; d: ListsState; onEdit: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const browse = () => navigate(`/discover/lists/${l.id}`);
  const [remove, setRemove] = useState(false);
  const refresh = () => { void qc.invalidateQueries({ queryKey: listsKey }); void qc.invalidateQueries({ queryKey: ["brain"] }); };
  const sync = useMutation({
    mutationFn: () => api<SyncResult>(`/api/lists/${l.id}/sync`, { method: "POST" }),
    onSuccess: (r) => {
      if (!r.ok) toast.error(`${l.name} couldn't sync`, { description: r.error ?? undefined });
      else toast.success(r.requested.length ? `Requested ${r.requested.length} title${r.requested.length === 1 ? "" : "s"} from ${l.name}` : `${l.name}: nothing new`, { description: r.requested.slice(0, 5).join(", ") || undefined });
    },
    onError: (e) => toast.error(`${l.name} couldn't sync`, { description: appErr(e) }),
    onSettled: refresh,
  });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api(`/api/lists/${l.id}`, { method: "PUT", json: { ...l, mode: undefined, enabled } }) /* the mode stays whatever it is by now */,
    onSuccess: (_, on) => { refresh(); toast.success(`${l.name} ${on ? "syncs again" : "paused"}`, { action: { label: "Undo", onClick: () => toggle.mutate(!on) } }); },
    onError: (e) => toast.error("Couldn't update the list", { description: appErr(e) }),
  });
  const del = useMutation({
    mutationFn: () => api(`/api/lists/${l.id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success(`${l.name} removed`); setRemove(false); },
    onError: (e) => toast.error("Couldn't remove the list", { description: appErr(e) }),
  });
  const busy = l.syncing || sync.isPending;
  const manual = l.mode === "manual";
  const needsKey = missingKey(l, d);
  const from = l.kind.startsWith("trakt") ? "Trakt" : "TMDB";
  return (
    <li>
      <Card className={cn("flex flex-wrap items-center gap-3 p-4", !manual && !l.enabled && "opacity-60")}>
        <button type="button" onClick={manual ? browse : onEdit} className="min-w-0 flex-1 basis-64 text-start">
          <span className="flex items-center gap-2"><span className="truncate font-medium">{l.name}</span><Pill>{from}</Pill></span>
          <span className="mt-0.5 block text-xs text-muted">{manual ? `You choose what to request${filtersText(l)}` : `Up to ${l.limit} new every ${every(l.every_hours)}${filtersText(l)} · ${l.handled.requested ?? 0} requested so far`}</span>
          {!manual && <span className={cn("mt-1 flex items-center gap-1.5 text-xs", l.last && !l.last.ok ? "text-err" : "text-faint")}>
            {busy ? <><Loader2 className="size-3.5 animate-spin" />Syncing…</> : !l.last ? <><History className="size-3.5" />Not synced yet</> : l.last.ok
              ? <><CheckCircle2 className="size-3.5 text-ok" />Synced {timeAgo(utc(l.last.at))}{l.last.requested.length ? `, ${l.last.requested.length} requested` : ", nothing new"}{l.last.failed.length ? `, ${l.last.failed.length} failed` : ""}</>
              : <><XCircle className="size-3.5 shrink-0" />{l.last.error}</>}
          </span>}
          {needsKey && <span className="mt-1 flex items-center gap-1.5 text-xs text-warn"><TriangleAlert className="size-3.5" />Needs a {from === "Trakt" ? "Trakt client ID" : "TMDB key"}</span>}
        </button>
        {manual ? <Button size="sm" variant="secondary" onClick={browse} aria-label={`Pick titles from ${l.name}`}><LayoutGrid /> Pick titles</Button> : <>
          <Button size="sm" variant="secondary" onClick={() => sync.mutate()} disabled={busy}><RefreshCw className={cn(busy && "animate-spin")} /> Sync now</Button>
          <Switch checked={l.enabled} onCheckedChange={(v) => toggle.mutate(v)} aria-label={`${l.enabled ? "Pause" : "Resume"} ${l.name}`} />
        </>}
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${l.name}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
          <DropdownMenuContent>
            {!manual && <DropdownMenuItem onSelect={browse}><LayoutGrid /> See its titles</DropdownMenuItem>}
            <DropdownMenuItem onSelect={onEdit}><Pencil /> Edit</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => setRemove(true)} className="text-err [&_svg]:text-err"><Trash2 /> Remove</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </Card>
      <ConfirmDialog open={remove} onOpenChange={setRemove} destructive title={`Remove ${l.name}?`} confirmLabel="Remove list" onConfirm={() => del.mutate()} busy={del.isPending}
        description={manual ? "Everything you requested from it stays in your library." : "It stops syncing. Everything it already requested stays in your library."} />
    </li>
  );
}

export function ListForm({ d, existing, onClose }: { d: ListsState; existing?: SyncedList; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [source, setSource] = useState("");
  const [mode, setMode] = useState<ListMode>(existing?.mode ?? "auto");
  const manual = mode === "manual";
  const open = useRef(true);
  useEffect(() => { open.current = true; return () => { open.current = false; }; }, []);
  const [name, setName] = useState(existing?.name ?? "");
  const [o, setO] = useState<ListOptions>(existing ? { media: existing.media, limit: existing.limit, every_hours: existing.every_hours, min_rating: existing.min_rating, min_year: existing.min_year } : DEFAULT_LIST);
  const set = (p: Partial<ListOptions>) => { setO({ ...o, ...p }); preview.reset(); };
  const validLimit = o.limit >= 1 && o.limit <= 100;
  const pickMode = (m: ListMode) => {
    setMode(m);
    if (m === "manual" && !validLimit) setO({ ...o, limit: existing?.limit ?? DEFAULT_LIST.limit }); // its field is hidden now, so it can't be corrected there
  };
  const preview = useMutation({ mutationFn: (src: string) => api<ListPreview>("/api/lists/preview", { method: "POST", json: { source: src, ...o } }), onSuccess: (r) => { if (!name) setName(r.name); } });
  const save = useMutation({
    mutationFn: () => existing ? api<{ id: string }>(`/api/lists/${existing.id}`, { method: "PUT", json: { ...o, mode, name: name.trim(), enabled: existing.enabled } }) : api<{ id: string }>("/api/lists", { method: "POST", json: { source, mode, name: name.trim(), ...o } }),
    onSuccess: async (r) => {
      toast.success(existing ? "List saved" : `${name || "List"} added`, { description: existing ? undefined : manual ? "Request what you like from it." : "The first sync is running." });
      void qc.invalidateQueries({ queryKey: [...discoverKey, "list"] });
      await qc.invalidateQueries({ queryKey: listsKey });
      if (!open.current) return; // closed while it was saving: stay wherever they went
      onClose();
      if (!existing && manual) navigate(`/discover/lists/${r.id}`);
    },
    onError: (e) => toast.error("Couldn't save the list", { description: appErr(e) }),
  });
  const pick = (src: string, label: string) => { setSource(src); setName(label); preview.reset(); preview.mutate(src); };
  const trakt = /trakt/i.test(source);
  const problem = Object.values(d.targets).find((t) => t.problem)?.problem;
  const p = preview.data;
  const validNumbers = validLimit && o.min_rating >= 0 && o.min_rating <= 10;
  return (
    <Dialog open onOpenChange={(x) => { if (!x) onClose(); }}>
      <DialogContent side="end" title={existing ? `Edit ${existing.name}` : "Add a list"} description={existing ? undefined : "Paste a link, or pick a ready-made chart."}>
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-6 scrollbar-thin">
          {!existing && (
            <div className="space-y-3">
              <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (source.trim()) preview.mutate(source.trim()); }}>
                <Label htmlFor="list-src">Link to a list</Label>
                <div className="flex gap-2">
                  <Input id="list-src" value={source} onChange={(e) => { setSource(e.target.value); setName(""); preview.reset(); }} placeholder="https://trakt.tv/users/…/lists/…" autoFocus invalid={preview.isError} inputMode="url" />
                  <Button type="submit" disabled={!source.trim() || preview.isPending}>{preview.isPending && <Loader2 className="animate-spin" />} Preview</Button>
                </div>
                {preview.isError ? <p className="text-xs text-err" role="alert">{appErr(preview.error)}</p> : <p className="text-xs text-faint">Trakt lists, watchlists and charts, or TMDB lists. They must be public.</p>}
              </form>
              {trakt && !d.keys.trakt && <Card className="p-4"><KeyForm name="trakt" /></Card>}
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Ready-made charts">
                {d.suggestions.filter((s) => s.from === "TMDB" || d.keys.trakt).map((s) => (
                  <Chip key={s.source} on={source === s.source} onClick={() => pick(s.source, s.label)}>{s.label}</Chip>
                ))}
              </div>
            </div>
          )}
          <div>
            <Label asChild><span>New titles</span></Label>
            <Segmented className="mt-1.5 w-fit" label="New titles" value={mode} onChange={pickMode} options={[{ value: "auto", label: "Request automatically" }, { value: "manual", label: "I'll pick" }]} />
            <p className="mt-1.5 text-xs text-faint">{manual ? "You browse the list and request what you want. Nothing is downloaded on its own." : "ArrHub requests every new title that passes the filters, a few per sync."}</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="list-name">Name</Label><Input id="list-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder={existing ? "" : "Taken from the list"} /></div>
            {!manual && <><div className="space-y-1.5"><Label htmlFor="list-limit">New titles per sync</Label><Input id="list-limit" type="number" min={1} max={100} value={o.limit} onChange={(e) => set({ limit: Number(e.target.value) })} className="tabular" /></div>
            <div className="space-y-1.5"><Label htmlFor="list-every">Sync every</Label>
              <Select id="list-every" value={o.every_hours} onChange={(e) => set({ every_hours: Number(e.target.value) })}>
                {[...new Set([1, 6, 12, 24, 168, o.every_hours])].sort((a, b) => a - b).map((h) => <option key={h} value={h}>{every(h).replace(/^./, (c) => c.toUpperCase())}</option>)}</Select></div></>}
            <div className="space-y-1.5"><Label htmlFor="list-media">Include</Label>
              <Select id="list-media" value={o.media} onChange={(e) => set({ media: e.target.value as ListOptions["media"] })}><option value="both">Movies and shows</option><option value="movie">Movies only</option><option value="series">Shows only</option></Select></div>
            <div className="space-y-1.5"><Label htmlFor="list-rating">Rated at least</Label><Input id="list-rating" type="number" min={0} max={10} step={0.5} value={o.min_rating} onChange={(e) => set({ min_rating: Number(e.target.value) })} className="tabular" /><p className="text-xs text-faint">Out of 10. 0 takes everything.</p></div>
            <div className="space-y-1.5"><Label htmlFor="list-year">Released from</Label><Input id="list-year" type="number" min={1870} max={2200} placeholder="Any year" value={o.min_year ?? ""} onChange={(e) => set({ min_year: Number(e.target.value) || null })} className="tabular" /></div>
          </div>
          {problem && <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs"><TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" /><span>{problem}. <Link to="/connections" className="underline underline-offset-2">Connections</Link></span></p>}
          {preview.isPending && <Skeleton className="h-60 rounded-2xl" />}
          {p && <Preview p={p} limit={o.limit} manual={manual} />}
        </div>
        <div className="flex items-center justify-end gap-3 border-t border-border px-6 py-4">
          <p className="min-w-0 flex-1 text-xs text-muted">{!existing && !p ? "Preview the list to continue." : ""}</p>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending || !validNumbers || (existing ? !name.trim() : !p)}>
            {save.isPending && <Loader2 className="animate-spin" />}{existing ? "Save" : !manual && p?.counts.next ? `Add and request ${p.counts.next}` : "Add list"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Preview({ p, limit, manual }: { p: ListPreview; limit: number; manual: boolean }) {
  const c = p.counts;
  const open = c.next + c.later + c.handled; // when you pick yourself, nothing is put off or kept away
  return (
    <section aria-labelledby="list-preview" className="space-y-3">
      <div>
        <h3 id="list-preview" className="text-sm font-semibold">{manual ? `${p.items.length} title${p.items.length === 1 ? "" : "s"} on this list` : `What happens with ${p.items.length} titles`}</h3>
        <p className="mt-0.5 text-xs text-muted">{(manual ? [open && `${open} to pick from`, c.have && `${c.have} already in your apps`, c.skip && `${c.skip} left out`] : [c.next && `${c.next} requested now`, c.later && `${c.later} later, ${limit} per sync`, c.have && `${c.have} already in your apps`, c.skip && `${c.skip} left out`, c.handled && `${c.handled} stay removed`]).filter(Boolean).join(" · ") || "This list is empty."}</p>
      </div>
      <AppErrors errors={p.errors} what={manual ? "you may already have some of these." : "the first sync waits until it answers."} />
      <ul className="divide-y divide-border">
        {p.items.slice(0, 40).map((t, i) => (
          <li key={`${titleKey(t)}-${i}`} className="flex items-center gap-3 py-2">
            <span className="aspect-[2/3] w-8 shrink-0 overflow-hidden rounded border border-border bg-bg-subtle [&_svg]:size-3.5"><Art src={t.poster} type={t.type} /></span>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{t.title}</span>
              <span className="flex items-center gap-1 text-xs text-faint"><KindIcon type={t.type} className="size-3" />{t.year ?? "Year unknown"}{t.verdict === "skip" && t.note ? ` · ${t.note}` : ""}</span></span>
            {(!manual || t.verdict === "have" || t.verdict === "skip") && <Pill tone={VERDICT[t.verdict].tone}>{VERDICT[t.verdict].label}</Pill>}
          </li>
        ))}
      </ul>
      {p.items.length > 40 && <p className="text-xs text-faint">And {p.items.length - 40} more.</p>}
    </section>
  );
}
