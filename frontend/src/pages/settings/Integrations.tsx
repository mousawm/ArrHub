import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, MoreHorizontal, Pencil, PlugZap, Plus, Search, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { qk, useCatalog, useLiveIntegrations, useRecheck } from "@/lib/queries";
import type { ConnectorMeta, Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { StatusPill } from "@/components/Status";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { IntegrationForm } from "./IntegrationForm";
import { timeAgo } from "@/lib/utils";

export function IntegrationsSettings() {
  const catalog = useCatalog();
  const { data: integrations, isLoading } = useLiveIntegrations();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState<ConnectorMeta | null>(null);
  const [filter, setFilter] = useState("");
  const qc = useQueryClient();
  const metaMap = useMemo(() => Object.fromEntries((catalog.data?.connectors ?? []).map((c) => [c.type, c])), [catalog.data]);
  const editId = params.get("edit");
  const editing = integrations?.find((i) => String(i.id) === editId);
  const showCatalog = params.get("add") === "1" || !integrations?.length;
  const names = (integrations ?? []).map((i) => i.name);
  // ?add=<type> (e.g. from the TRaSH setup page) opens that app's form directly.
  const addType = params.get("add");
  useEffect(() => {
    if (addType && addType !== "1" && metaMap[addType]) {
      setAdding(metaMap[addType]);
      setParams((p) => { p.delete("add"); return p; }, { replace: true });
    }
  }, [addType, metaMap, setParams]);

  const reorder = useMutation({
    mutationFn: (ids: number[]) => api("/api/integrations/reorder", { method: "POST", json: { ids } }),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.integrations }),
  });

  const onDragEnd = (e: DragEndEvent) => {
    if (!integrations || !e.over || e.active.id === e.over.id) return;
    const ids = integrations.map((i) => i.id);
    const prev = [...ids];
    const next = arrayMove(ids, ids.indexOf(Number(e.active.id)), ids.indexOf(Number(e.over.id)));
    qc.setQueryData<Integration[]>(qk.integrations, (old) => next.map((id, idx) => ({ ...old!.find((x) => x.id === id)!, sort_order: idx })));
    reorder.mutate(next, {
      onSuccess: () => toast.success("Order updated", { action: { label: "Undo", onClick: () => reorder.mutate(prev) } }),
    });
  };

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const sections = catalog.data?.sections ?? [];
  const connectors = (catalog.data?.connectors ?? []).filter((c) => !filter || `${c.name} ${c.description}`.toLowerCase().includes(filter.toLowerCase()));

  return (
    <div className="space-y-10">
      <section aria-labelledby="configured">
        <div className="mb-4 flex items-end justify-between gap-4">
          <div>
            <h2 id="configured" className="text-lg font-semibold tracking-tight">Your integrations</h2>
            <p className="text-sm text-muted">Drag to reorder: this sets the sidebar and Home order.</p>
          </div>
          {!!integrations?.length && <Button variant="primary" onClick={() => setParams({ add: "1" })}><Plus /> Add integration</Button>}
        </div>
        {isLoading ? (
          <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 rounded-2xl" />)}</div>
        ) : integrations?.length ? (
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={integrations.map((i) => i.id)} strategy={verticalListSortingStrategy}>
              <ul className="space-y-2">
                {integrations.map((i) => <Row key={i.id} app={i} meta={metaMap[i.type]} onEdit={() => setParams({ edit: String(i.id) })} />)}
              </ul>
            </SortableContext>
          </DndContext>
        ) : (
          <EmptyState icon={PlugZap} title="No apps added yet">Pick an app from the catalog below. You'll enter its IP, port and API key, test the connection, and it appears in the sidebar.</EmptyState>
        )}
      </section>

      {showCatalog && (
        <section aria-labelledby="catalog">
          <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 id="catalog" className="text-lg font-semibold tracking-tight">App catalog</h2>
              <p className="text-sm text-muted">Add as many instances of each app as you run, e.g. "Sonarr" and "Sonarr 4K".</p>
            </div>
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
              <Input placeholder="Filter apps" value={filter} onChange={(e) => setFilter(e.target.value)} className="ps-9" aria-label="Filter catalog" />
            </div>
          </div>
          <div className="space-y-6">
            {sections.map((s) => {
              const items = connectors.filter((c) => c.section === s.id);
              if (!items.length) return null;
              return (
                <div key={s.id}>
                  <h3 className="mb-2.5 text-[11px] font-medium uppercase tracking-wider text-faint">{s.label}</h3>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    {items.map((c) => {
                      const count = integrations?.filter((i) => i.type === c.type).length ?? 0;
                      return (
                        <Card key={c.type} className="flex flex-col p-4 transition-all hover:-translate-y-0.5 hover:border-border-strong">
                          <div className="flex items-start gap-3">
                            <AppIcon icon={c.icon} accent={c.accent} />
                            <div className="min-w-0 flex-1">
                              <p className="font-semibold tracking-tight">{c.name}</p>
                              <p className="mt-0.5 text-[13px] leading-snug text-muted">{c.description}</p>
                            </div>
                          </div>
                          <div className="mt-4 flex items-center justify-between">
                            <span className="text-xs text-faint tabular">:{c.default_port}{count ? ` · ${count} added` : ""}</span>
                            <Button size="sm" onClick={() => setAdding(c)} aria-label={`Add ${c.name}`}><Plus /> Add</Button>
                          </div>
                        </Card>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {adding && <IntegrationForm meta={adding} open={!!adding} onOpenChange={(o) => { if (!o) { setAdding(null); setParams({}); } }} takenNames={names} />}
      {editing && metaMap[editing.type] && (
        <IntegrationForm meta={metaMap[editing.type]} existing={editing} open onOpenChange={(o) => { if (!o) setParams({}); }} takenNames={names} />
      )}
    </div>
  );
}

function Row({ app, meta, onEdit }: { app: Integration; meta?: ConnectorMeta; onEdit: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: app.id });
  const qc = useQueryClient();
  const recheck = useRecheck();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => api(`/api/integrations/${app.id}`, { method: "PATCH", json: { enabled } }),
    onSuccess: (_d, enabled) => {
      qc.invalidateQueries({ queryKey: qk.integrations });
      toast.success(`${app.name} ${enabled ? "enabled" : "hidden"}`, {
        description: enabled ? "Visible in the sidebar and on Home." : "Hidden from the sidebar and Home. Settings are kept.",
        action: { label: "Undo", onClick: () => toggle.mutate(!enabled) },
      });
    },
    onError: (e) => toast.error("Couldn't update", { description: String(e) }),
  });
  const del = useMutation({
    mutationFn: () => api(`/api/integrations/${app.id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: qk.integrations }); toast.success(`${app.name} removed`); setConfirmDelete(false); },
    onError: (e) => toast.error("Couldn't remove", { description: String(e) }),
  });

  return (
    <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} className={isDragging ? "relative z-10" : undefined}>
      <Card className={`flex items-center gap-3 p-3 pe-4 ${isDragging ? "shadow-2xl ring-1 ring-border-strong" : ""} ${app.enabled ? "" : "opacity-60"}`}>
        <button className="cursor-grab touch-none rounded-lg p-1.5 text-faint hover:bg-fg/5 hover:text-fg active:cursor-grabbing" aria-label={`Reorder ${app.name}`} {...attributes} {...listeners}>
          <GripVertical className="size-4" />
        </button>
        <AppIcon icon={meta?.icon ?? ""} accent={app.accent} />
        <button onClick={onEdit} className="min-w-0 flex-1 text-start">
          <p className="truncate font-medium">{app.name}</p>
          <p className="truncate text-xs text-faint">{meta?.name} · {app.host}:{app.port}{app.url_base}{app.status.version ? ` · v${app.status.version}` : ""}</p>
        </button>
        <div className="hidden flex-col items-end gap-0.5 sm:flex">
          <StatusPill status={app.status} />
          {app.enabled && <span className="text-[11px] text-faint">{timeAgo(app.status.checked_at)}</span>}
        </div>
        <Switch checked={app.enabled} onCheckedChange={(v) => toggle.mutate(v)} aria-label={`${app.enabled ? "Disable" : "Enable"} ${app.name}`} />
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${app.name}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuItem onSelect={onEdit}><Pencil /> Edit</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => recheck.mutate(app.id, {
              onSuccess: (s) => s.state === "online" ? toast.success(`${app.name} is online`, { description: s.version ? `v${s.version} · ${s.latency_ms} ms` : undefined }) : toast.error(`${app.name}: ${s.message}`),
            })} disabled={!app.enabled}><PlugZap /> Test now</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => setConfirmDelete(true)} className="text-err [&_svg]:text-err"><Trash2 /> Remove</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </Card>
      <ConfirmDialog open={confirmDelete} onOpenChange={setConfirmDelete} destructive title={`Remove ${app.name}?`}
        description="Its connection settings and stored credentials will be deleted. It disappears from the sidebar and Home. This can't be undone."
        confirmText={app.name} confirmLabel="Remove integration" onConfirm={() => del.mutate()} busy={del.isPending} />
    </li>
  );
}
