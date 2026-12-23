import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, rectSortingStrategy, sortableKeyboardCoordinates, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowRight, Brain, Check, LayoutGrid, Plus, Radar, RotateCcw, SlidersHorizontal } from "lucide-react";
import { useBrainBrief } from "@/lib/brain";
import { useConnectorMap, useLiveIntegrations } from "@/lib/queries";
import { DEFAULT_HOME_SETTINGS, EMPTY_LAYOUT, resolveLayout, useAlertCount, useHome, usePref, utc,
  type HomeLayout, type HomeSettings, type LayoutItem, type WidgetSize } from "@/lib/home";
import type { Integration } from "@/lib/types";
import { SummaryStrip } from "@/components/SummaryStrip";
import { ActivityFeed } from "@/components/ActivityFeed";
import { NeedsAttention } from "@/components/NeedsAttention";
import { WidgetFrame } from "@/components/widgets/WidgetFrame";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes, timeAgo } from "@/lib/utils";

const SPAN: Record<WidgetSize, string> = { s: "col-span-1", m: "col-span-1 md:col-span-2", l: "col-span-1 md:col-span-2 xl:col-span-4" };

export function HomePage() {
  const integrations = useLiveIntegrations();
  const settings = usePref<HomeSettings>("home_settings", DEFAULT_HOME_SETTINGS);
  const layoutPref = usePref<HomeLayout>("home_layout", EMPTY_LAYOUT);
  const home = useHome(settings.value.refresh_seconds);
  const problems = useAlertCount().data?.apps;
  const metaMap = useConnectorMap();
  const [editing, setEditing] = useState(false);

  const apps = useMemo(() => (integrations.data ?? []).filter((i) => i.enabled).sort((a, b) => a.sort_order - b.sort_order || a.id - b.id), [integrations.data]);
  const byId = useMemo(() => Object.fromEntries(apps.map((a) => [a.id, a])), [apps]);
  const items = resolveLayout(apps.map((a) => a.id), layoutPref.value, settings.value.default_size);
  const visible = items.filter((i) => editing || !i.hidden);
  const hiddenCount = items.filter((i) => i.hidden).length;

  const saveLayout = (next: LayoutItem[]) => {
    layoutPref.save({
      order: next.map((i) => i.id),
      sizes: Object.fromEntries(next.filter((i) => i.size !== settings.value.default_size).map((i) => [String(i.id), i.size])),
      hidden: next.filter((i) => i.hidden).map((i) => i.id),
    });
  };
  const update = (id: number, patch: Partial<LayoutItem>) => saveLayout(items.map((i) => (i.id === id ? { ...i, ...patch } : i)));
  const resetLayout = () => {
    const prev = layoutPref.value;
    layoutPref.save(EMPTY_LAYOUT);
    toast.success("Layout reset", { description: "Widgets follow the sidebar order again.", action: { label: "Undo", onClick: () => layoutPref.save(prev) } });
  };

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const ids = items.map((i) => i.id);
    saveLayout(arrayMove(items, ids.indexOf(Number(e.active.id)), ids.indexOf(Number(e.over.id))));
  };

  if (integrations.isLoading) return <HomeSkeleton />;
  if (apps.length === 0) {
    return (
      <div className="space-y-6">
        <Title />
        <EmptyState icon={LayoutGrid} title="Your control center is empty, for now"
          action={<div className="flex flex-wrap justify-center gap-2"><Button variant="primary" asChild><Link to="/connections"><Radar /> Find my apps</Link></Button><Button asChild><Link to="/settings/integrations?add=1"><Plus /> Add your first app</Link></Button></div>}>
          Add Sonarr, Radarr, your download client, Plex or Jellyfin, and Proxmox. Each app you add shows up here and in the sidebar with live status.
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <Title updated={home.data?.generated_at} />
        <div className="flex items-center gap-2">
          {editing ? (
            <>
              <Button variant="ghost" size="sm" onClick={resetLayout}><RotateCcw /> Reset layout</Button>
              <Button variant="primary" size="sm" onClick={() => setEditing(false)}><Check /> Done</Button>
            </>
          ) : (
            <Button variant="secondary" size="sm" onClick={() => setEditing(true)}><SlidersHorizontal /> Customize</Button>
          )}
        </div>
      </div>

      <SummaryStrip strip={home.data?.strip} hidden={settings.value.strip_hidden} loading={home.isLoading} />

      {!editing && <NeedsAttention items={home.data?.attention ?? []} />}

      {!editing && <BrainStrip />}

      {editing && (
        <p className="rounded-xl border border-dashed border-border-strong px-4 py-2.5 text-sm text-muted">
          Drag widgets to reorder, choose a size (S/M/L), or hide them. Changes save automatically to your account.
        </p>
      )}

      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={visible.map((i) => i.id)} strategy={rectSortingStrategy} disabled={!editing}>
          <section aria-label="App widgets" className="grid grid-flow-row-dense grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
            {visible.map((item) => byId[item.id] && (
              <SortableWidget key={item.id} item={item} app={byId[item.id]} warnings={problems?.[item.id]} editing={editing} metaIcon={metaMap[byId[item.id].type]}
                data={home.data?.widgets[String(item.id)]} onSize={(size) => update(item.id, { size })} onToggleHidden={() => update(item.id, { hidden: !item.hidden })} />
            ))}
          </section>
        </SortableContext>
      </DndContext>
      {!editing && hiddenCount > 0 && (
        <p className="text-center text-xs text-faint">{hiddenCount} hidden widget{hiddenCount === 1 ? "" : "s"} · <button className="underline underline-offset-2 hover:text-fg" onClick={() => setEditing(true)}>Customize</button></p>
      )}

      <ActivityFeed />
    </div>
  );
}

function SortableWidget({ item, app, warnings, editing, metaIcon, data, onSize, onToggleHidden }: {
  item: LayoutItem; app: Integration; warnings?: number; editing: boolean; metaIcon: Parameters<typeof WidgetFrame>[0]["meta"];
  data: Parameters<typeof WidgetFrame>[0]["data"]; onSize: (s: WidgetSize) => void; onToggleHidden: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id, disabled: !editing });
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} className={cn(SPAN[item.size], isDragging && "z-10 opacity-90")}>
      <WidgetFrame app={app} meta={metaIcon} data={data} item={item} warnings={warnings} editing={editing} onSize={onSize} onToggleHidden={onToggleHidden}
        drag={editing ? { attributes, listeners } : undefined} />
    </div>
  );
}

/** One line about the Brain: what waits for you, and what it did for you lately. */
function BrainStrip() {
  const b = useBrainBrief().data;
  if (!b || !b.enabled || !b.available) return null;
  const did = [b.actions ? `${b.actions} thing${b.actions === 1 ? "" : "s"} done` : null, b.freed ? `${formatBytes(b.freed)} of finished downloads removed` : null].filter(Boolean).join(", ");
  return (
    <Link to="/brain" className="flex items-center gap-3 rounded-2xl border border-border bg-card px-5 py-3.5 shadow-[var(--shadow-card)] transition-colors hover:border-border-strong">
      <Brain aria-hidden className="size-5 shrink-0 text-muted" />
      <span className="min-w-0 flex-1 text-sm">
        <span className="font-medium">{b.waiting ? `The Brain has ${b.waiting} suggestion${b.waiting === 1 ? "" : "s"} for you` : b.auto ? "The Brain is keeping things tidy" : "The Brain is watching your apps"}</span>
        <span className="block text-xs text-muted">{did ? `${did} in the last ${b.days} days` : `${b.auto} automatic, ${b.ask} ask first`}</span>
      </span>
      <ArrowRight className="size-4 shrink-0 text-faint rtl:rotate-180" />
    </Link>
  );
}

function Title({ updated }: { updated?: string }) {
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">{greet}</h1>
      <p className="mt-1 text-sm text-muted">Here's the state of your stack{updated ? ` · updated ${timeAgo(utc(updated))}` : ""}.</p>
    </div>
  );
}

function HomeSkeleton() {
  return (
    <div className="space-y-6" aria-busy>
      <Skeleton className="h-8 w-48" />
      <SummaryStrip hidden={[]} loading />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-52 rounded-2xl" />)}</div>
    </div>
  );
}
