import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, Box, ChevronDown, CircleStop, Lock, Monitor, Play, Power, RotateCw, Search, ServerCog, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import { formatUptime, guestLabel, type Guest, type GuestList, type PowerAction, type RrdPoint, type Timeframe, usePower } from "@/lib/proxmox";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Combobox } from "@/components/ui/combobox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatBytes } from "@/lib/utils";
import { PowerDialog } from "./PowerDialog";
import { TimeframePicker, UsageCharts } from "./UsageCharts";

type Filter = "all" | "running" | "stopped" | "lxc" | "qemu";

export function StatusBadge({ status }: { status: string }) {
  if (status === "running") return <Pill tone="ok"><Play className="size-3" />Running</Pill>;
  if (status === "stopped") return <Pill><CircleStop className="size-3" />Stopped</Pill>;
  return <Pill tone="warn">{status}</Pill>;
}

export function GuestsTab({ app }: { app: Integration }) {
  const q = useApp<GuestList>(app.id, "guests", { refetchMs: 10_000 });
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [pending, setPending] = useState<{ guest: Guest; action: PowerAction } | null>(null);
  const power = usePower(app.id);
  const items = useMemo(() => (q.data?.items ?? []).filter((g) => !g.template).filter((g) =>
    (filter === "all" || g.status === filter || g.type === filter) &&
    (!search || `${g.vmid} ${g.name ?? ""} ${g.tags.join(" ")} ${g.apps.map((a) => a.name).join(" ")}`.toLowerCase().includes(search.toLowerCase()))), [q.data, filter, search]);

  if (q.isLoading) return <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16 rounded-2xl" />)}</div>;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't list containers and VMs" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const all = q.data.items.filter((g) => !g.template);
  const canPower = q.data.power_enabled && !isReadOnly(app);
  const count = (f: Filter) => all.filter((g) => f === "all" || g.status === f || g.type === f).length;

  return (
    <div className="space-y-4">
      <PowerNotice app={app} enabled={canPower} />
      <ArrhubPicker app={app} guests={all} current={q.data.arrhub_vmid} />
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Filter guests" className="flex flex-wrap gap-1.5">
          {([["all", "All"], ["running", "Running"], ["stopped", "Stopped"], ["lxc", "Containers"], ["qemu", "VMs"]] as [Filter, string][]).map(([id, label]) => (
            <button key={id} role="tab" aria-selected={filter === id} onClick={() => setFilter(id)}
              className={cn("rounded-full border px-3 py-1 text-sm", filter === id ? "border-fg/30 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
              {label} <span className="tabular text-faint">{count(id)}</span>
            </button>
          ))}
        </div>
        <div className="relative ms-auto w-full sm:w-64">
          <Search className="pointer-events-none absolute start-2.5 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input aria-label="Search guests" placeholder="ID, name, tag or app…" value={search} onChange={(e) => setSearch(e.target.value)} className="ps-8" />
        </div>
      </div>

      {items.length === 0 ? <EmptyState icon={Box} title="No guests match">Try another filter.</EmptyState> : (
        <Card className="overflow-hidden">
          <ul aria-label="Containers and VMs" className="divide-y divide-border">
            {items.map((g) => (
              <GuestRow key={g.vmid} app={app} g={g} expanded={open === g.vmid} onToggle={() => setOpen(open === g.vmid ? null : g.vmid)}
                canPower={canPower} busy={power.isPending && power.variables?.guest.vmid === g.vmid} onPower={(action) => setPending({ guest: g, action })} />
            ))}
          </ul>
        </Card>
      )}
      {pending && (
        <PowerDialog guest={pending.guest} action={pending.action} isArrhub={pending.guest.is_arrhub} apps={pending.guest.apps} busy={power.isPending}
          onClose={() => setPending(null)} onConfirm={() => { power.mutate({ guest: pending.guest, action: pending.action }); setPending(null); }} />
      )}
    </div>
  );
}

function GuestRow({ app, g, expanded, onToggle, canPower, busy, onPower }: {
  app: Integration; g: Guest; expanded: boolean; onToggle: () => void; canPower: boolean; busy: boolean; onPower: (a: PowerAction) => void;
}) {
  const running = g.status === "running";
  const Icon = g.type === "lxc" ? Box : Monitor;
  return (
    <li data-vmid={g.vmid}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-5">
        <button onClick={onToggle} aria-expanded={expanded} aria-label={`Usage charts for ${guestLabel(g)}`} className="flex min-w-0 flex-1 items-center gap-3 text-start">
          <ChevronDown className={cn("size-4 shrink-0 text-faint transition-transform", expanded && "rotate-180")} />
          <Icon className="size-4 shrink-0 text-muted" aria-hidden />
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <span className="font-medium tabular">{g.vmid}</span>
              <span className="truncate font-medium">{g.name ?? "(unnamed)"}</span>
              <StatusBadge status={g.status} />
              {g.is_arrhub && <Pill tone="info"><ShieldCheck className="size-3" />ArrHub runs here</Pill>}
              {g.lock && <Pill tone="warn"><Lock className="size-3" />{g.lock}</Pill>}
            </span>
            <span className="mt-0.5 block truncate text-xs text-faint">
              {g.type === "lxc" ? "Container" : "VM"} · {g.node}{g.tags.length ? ` · ${g.tags.join(", ")}` : ""}{running ? ` · up ${formatUptime(g.uptime)}` : ""}
            </span>
          </span>
        </button>
        {g.apps.length > 0 && (
          <span className="flex flex-wrap gap-1">{g.apps.map((a) => <Link key={a.id} to={`/app/${a.id}`} className="rounded-md border border-border px-1.5 py-0.5 text-xs hover:bg-fg/5">{a.name}</Link>)}</span>
        )}
        <div className="grid w-full grid-cols-3 gap-3 text-xs sm:w-auto sm:grid-cols-[5rem_8rem_7rem]">
          <span className="tabular" title="CPU"><span className="text-faint">CPU </span>{running ? `${g.cpu}%` : "–"}{g.cpus ? <span className="text-faint"> /{g.cpus}</span> : null}</span>
          <span title="Memory">
            <span className="tabular"><span className="text-faint">RAM </span>{running ? `${formatBytes(g.mem, 0)}` : "–"}<span className="text-faint"> /{formatBytes(g.maxmem, 0)}</span></span>
            {running && <Bar value={g.mem_pct} auto label={`${g.name} memory`} className="mt-1" />}
          </span>
          <span className="tabular" title="Disk"><span className="text-faint">Disk </span>{g.maxdisk ? (g.disk_pct != null && g.type === "lxc" ? `${g.disk_pct}%` : formatBytes(g.maxdisk, 0)) : "–"}</span>
        </div>
        {canPower && (
          <div className="flex gap-1">
            {running ? (
              <>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => onPower("reboot")} aria-label={`Reboot ${guestLabel(g)}`}><RotateCw /> Reboot</Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => onPower("shutdown")} aria-label={`Shut down ${guestLabel(g)}`}><Power /> Shut down</Button>
              </>
            ) : g.status === "stopped" ? (
              <Button size="sm" variant="secondary" disabled={busy} onClick={() => onPower("start")} aria-label={`Start ${guestLabel(g)}`}><Play /> Start</Button>
            ) : null}
          </div>
        )}
      </div>
      {expanded && <GuestCharts app={app} g={g} />}
    </li>
  );
}

function GuestCharts({ app, g }: { app: Integration; g: Guest }) {
  const [tf, setTf] = useState<Timeframe>("hour");
  const q = useApp<{ points: RrdPoint[] }>(app.id, `guests/${g.vmid}/rrd?timeframe=${tf}`, { refetchMs: 60_000 });
  return (
    <div className="border-t border-border bg-bg-subtle/50 px-4 py-4 sm:px-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted">Network since boot: in {formatBytes(g.netin)} · out {formatBytes(g.netout)}</p>
        <TimeframePicker value={tf} onChange={setTf} />
      </div>
      {q.isLoading ? <Skeleton className="h-36" /> : q.isError ? <p className="text-sm text-err">{appErr(q.error)}</p> : <UsageCharts points={q.data?.points ?? []} timeframe={tf} compact />}
    </div>
  );
}

function PowerNotice({ app, enabled }: { app: Integration; enabled: boolean }) {
  if (enabled) return null;
  return (
    <p className="flex flex-wrap items-center gap-2 rounded-xl border border-border px-4 py-2.5 text-sm text-muted">
      <ServerCog className="size-4 text-faint" />
      {isReadOnly(app) ? "This integration is read-only, so power actions are hidden." : "Start / shut down / reboot are off (the safe default)."}
      <Link to={`/settings/integrations?edit=${app.id}`} className="text-fg underline underline-offset-2">Change in Settings</Link>
      <span className="text-xs text-faint">Needs VM.PowerMgmt on the API token.</span>
    </p>
  );
}

function ArrhubPicker({ app, guests, current }: { app: Integration; guests: Guest[]; current: string | null }) {
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (vmid: string | null) => api("/api/settings/arrhub-guest", { method: "PUT", json: vmid ? { integration_id: app.id, vmid } : {} }),
    onSuccess: (_d, vmid) => { toast.success(vmid ? `ArrHub's container set to ${vmid}` : "Cleared ArrHub's container"); qc.invalidateQueries({ queryKey: ["app", app.id, "guests"] }); },
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }),
  });
  const options = [{ value: "", label: "Not set" }, ...guests.map((g) => ({ value: String(g.vmid), label: guestLabel(g) }))];
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-muted">ArrHub itself runs in</span>
      <Combobox label="ArrHub's own container" options={options} value={[current ?? ""]} onChange={(v) => save.mutate(v[0] || null)} className="w-60" />
      <span className="text-xs text-faint">Used to warn you before an action takes ArrHub offline.</span>
    </div>
  );
}
