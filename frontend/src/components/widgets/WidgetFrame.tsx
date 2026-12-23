import { useNavigate } from "react-router-dom";
import { Cpu, Eye, EyeOff, GripVertical, MemoryStick } from "lucide-react";
import type { DraggableAttributes, DraggableSyntheticListeners } from "@dnd-kit/core";
import type { ConnectorMeta, Integration } from "@/lib/types";
import type { LayoutItem, WidgetData, WidgetSize } from "@/lib/home";
import { utc } from "@/lib/home";
import { useRecheck } from "@/lib/queries";
import { AppIcon } from "../AppIcon";
import { StatusDot, StatusPill } from "../Status";
import { ConnectionError } from "../States";
import { Card } from "../ui/card";
import { Skeleton } from "../ui/skeleton";
import { cn, formatBytes, timeAgo } from "@/lib/utils";
import { BODIES } from "./bodies";

export interface DragHandle { attributes: DraggableAttributes; listeners: DraggableSyntheticListeners }

export function WidgetFrame({ app, meta, data, item, warnings, editing, onSize, onToggleHidden, drag }: {
  app: Integration; meta?: ConnectorMeta; data?: WidgetData; item: LayoutItem; warnings?: number; editing?: boolean;
  onSize?: (s: WidgetSize) => void; onToggleHidden?: () => void; drag?: DragHandle;
}) {
  const navigate = useNavigate();
  const recheck = useRecheck();
  const s = app.status;
  const bad = s.state === "error" || s.state === "offline";
  const Body = BODIES[app.type];
  // Clicks on a link or button inside the card (e.g. "Sync now", "Retry") go to that control,
  // not to the app page.
  const open = (e: React.SyntheticEvent) => {
    const hit = (e.target as HTMLElement).closest("a,button,[role=button],input,select");
    if (!editing && (!hit || hit === e.currentTarget)) navigate(`/app/${app.id}`);
  };
  const lxc = data?.lxc;

  return (
    <Card
      role={editing ? undefined : "link"}
      tabIndex={editing ? -1 : 0}
      aria-label={editing ? undefined : `Open ${app.name} (${s.state})`}
      onClick={open}
      onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) open(e); }}
      className={cn("@container group relative flex h-full flex-col overflow-hidden p-5 transition-all duration-200",
        !editing && "cursor-pointer hover:-translate-y-0.5 hover:border-border-strong",
        editing && "ring-1 ring-dashed ring-border-strong", item.hidden && "opacity-50")}
    >
      <span aria-hidden className="absolute inset-x-0 top-0 h-px opacity-70" style={{ background: `linear-gradient(90deg, transparent, ${app.accent}, transparent)` }} />
      <header className="flex items-start gap-3">
        {editing && drag && (
          <button className="-ms-2 cursor-grab touch-none rounded-lg p-1 text-faint hover:bg-fg/5 hover:text-fg active:cursor-grabbing" aria-label={`Move ${app.name} widget`} {...drag.attributes} {...drag.listeners}>
            <GripVertical className="size-4" />
          </button>
        )}
        <AppIcon icon={meta?.icon ?? ""} accent={app.accent} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2"><h2 className="truncate text-[15px] font-semibold tracking-tight">{app.name}</h2><StatusDot state={s.state} warnings={warnings} /></div>
          <p className="truncate text-xs text-faint">{meta?.name}{s.version ? ` · v${s.version}` : ""}{s.latency_ms != null && !bad ? ` · ${s.latency_ms} ms` : ""}</p>
        </div>
        {editing ? (
          <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
            <div role="radiogroup" aria-label={`${app.name} widget size`} className="flex rounded-lg border border-border p-0.5">
              {(["s", "m", "l"] as WidgetSize[]).map((sz) => (
                <button key={sz} role="radio" aria-checked={item.size === sz} onClick={() => onSize?.(sz)}
                  className={cn("rounded-md px-2 py-0.5 text-xs font-medium uppercase", item.size === sz ? "bg-fg text-bg" : "text-muted hover:text-fg")}>{sz}</button>
              ))}
            </div>
            <button onClick={onToggleHidden} className="rounded-lg p-1.5 text-muted hover:bg-fg/5 hover:text-fg" aria-label={item.hidden ? `Show ${app.name}` : `Hide ${app.name}`}>
              {item.hidden ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
            </button>
          </div>
        ) : bad ? <StatusPill status={s} /> : null}
      </header>

      <div className="mt-4 flex-1">
        {bad ? (
          <ConnectionError compact kind={s.error_kind} message={s.message} hint={s.hint} integrationId={app.id} onRetry={() => recheck.mutate(app.id)} retrying={recheck.isPending} />
        ) : s.state === "pending" || !data?.summary ? (
          data?.summary_error ? (
            <p className="rounded-lg border border-warn/20 bg-warn/[0.06] p-3 text-xs text-muted"><strong className="text-warn">Connected, but stats failed:</strong> {data.summary_error}</p>
          ) : (
            <div className="space-y-3" aria-busy><div className="grid grid-cols-4 gap-3">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10" />)}</div><Skeleton className="h-4 w-2/3" /></div>
          )
        ) : Body ? <Body app={app} data={data} size={item.size} /> : null}
      </div>

      <footer className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px] text-faint">
        <span>Updated {timeAgo(utc(s.checked_at))}</span>
        {data?.summary?._partial?.length ? <span className="min-w-0 break-words text-warn">· Some stats are missing: {data.summary._partial.join("; ")}</span> : null}
        {lxc && (
          <span className="ms-auto flex items-center gap-2 rounded-md bg-fg/[0.05] px-1.5 py-0.5 tabular" title={`Proxmox ${lxc.type} ${lxc.vmid} (${lxc.name}) · ${lxc.status}`}>
            <span className="font-medium text-muted">{lxc.type.toUpperCase()} {lxc.vmid}</span>
            <span className="flex items-center gap-0.5"><Cpu className="size-3" />{lxc.cpu}%</span>
            <span className="flex items-center gap-0.5"><MemoryStick className="size-3" />{formatBytes(lxc.mem, 0)}</span>
          </span>
        )}
      </footer>
    </Card>
  );
}
