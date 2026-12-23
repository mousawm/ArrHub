import { useState } from "react";
import { AlertOctagon, AlertTriangle, ArrowUpCircle, ChevronRight, ExternalLink, HardDrive, Info } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import { appErr, isReadOnly, useApp, type CommandState } from "@/lib/apps";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { Integration } from "@/lib/types";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { cn, formatBytes, timeAgo } from "@/lib/utils";

interface Health { type: string; source: string; message: string; wiki_url?: string }
interface Log { time: string; level: string; logger: string; message: string; exception: string }
interface UpdateInfo { available: string | null; installed: string | null; can_install?: boolean; blocked_reason?: string | null }
interface InstallResult { command: CommandState; from_version: string | null; to_version: string | null }
interface StatusData {
  system: Record<string, string | boolean | null>; health: Health[] | null;
  disks: { path: string; label: string; free: number; total: number }[] | null;
  root_folders: { path: string; free: number; total: number }[]; logs: Log[];
  update: UpdateInfo; _partial: string[] | null;
}

/** Lines that say the same, apart from dates and numbers, together: newest first, like the log. */
export function groupLogs(logs: Log[]): Log[][] {
  const by = new Map<string, Log[]>();
  for (const l of logs) {
    const key = `${l.level}|${l.logger}|${l.message.replace(/\d+/g, "#")}`;
    by.set(key, [...(by.get(key) ?? []), l]);
  }
  return [...by.values()];
}

/** A line of the log, with the older ones that say the same behind it. */
export function LogLine({ l, older = [] }: { l: Log; older?: Log[] }) {
  const [open, setOpen] = useState(false);
  const more = !!l.exception || older.length > 0;
  const Icon = l.level === "error" || l.level === "fatal" ? AlertOctagon : l.level === "warn" ? AlertTriangle : Info;
  const tone = l.level === "error" || l.level === "fatal" ? "text-err" : l.level === "warn" ? "text-warn" : "text-faint";
  return (
    <li className="py-2">
      <button className="flex w-full items-start gap-2 text-start" onClick={() => setOpen((o) => !o)} aria-expanded={open} disabled={!more}>
        <Icon className={cn("mt-0.5 size-3.5 shrink-0", tone)} />
        <span className="min-w-0 flex-1">
          <span className="block break-words text-[13px]">{l.message}</span>
          <span className="text-[11px] text-faint">{[l.logger, older.length ? `${older.length + 1} times, last on ${new Date(l.time).toLocaleString()}` : l.time ? new Date(l.time).toLocaleString() : ""].filter(Boolean).join(" · ")}</span>
        </span>
        {more && <ChevronRight className={cn("mt-0.5 size-3.5 shrink-0 text-faint transition-transform", open && "rotate-90")} />}
      </button>
      {open && l.exception && <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-bg-subtle p-3 text-[11px] leading-relaxed text-muted scrollbar-thin">{l.exception}</pre>}
      {open && older.length > 0 && (
        <ul className="ms-[22px] mt-2 space-y-1 text-xs text-muted" aria-label="Earlier">
          {older.map((o, i) => <li key={i} className="break-words"><span className="text-faint">{new Date(o.time).toLocaleString()}</span>{o.message !== l.message && ` · ${o.message}`}</li>)}
        </ul>
      )}
    </li>
  );
}

const major = (v: string | null | undefined) => (v ? v.split(".")[0] : null);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const FAILED = new Set(["failed", "aborted", "cancelled", "orphaned"]);

/** Start the app's built-in updater, then follow it: the app downloads the update, shuts down and comes back on the
 *  new version. Resolves with the version it came back on. */
async function installAndFollow(app: Integration, target: string | null): Promise<string | null> {
  const t = toast.loading(`Updating ${app.name}${target ? ` to v${target}` : ""}…`, { description: "Downloading the update." });
  try {
    const res = await api<InstallResult>(`/api/apps/${app.id}/update/install`, { method: "POST" });
    const end = Date.now() + 10 * 60_000;
    let wentDown = false;
    let doneAt = 0;
    let doneMsg: string | null = null;
    while (Date.now() < end) {
      await sleep(4000);
      if (!wentDown) {
        const c = await api<CommandState>(`/api/apps/${app.id}/commands/${res.command.id}`).catch(() => null);
        if (!c) {
          wentDown = true; // the app stopped answering: it is restarting into the new version
          toast.loading(`Updating ${app.name}…`, { id: t, description: "Installing and restarting. This can take a few minutes." });
        } else {
          const st = (c.status || "").toLowerCase();
          if (FAILED.has(st)) throw new Error(c.message || `The update ${st}`);
          if (st === "completed" && !doneAt) { doneAt = Date.now(); doneMsg = c.message; }
        }
      }
      const st = await api<StatusData>(`/api/apps/${app.id}/status`).catch(() => null);
      if (!st) { wentDown = true; continue; }
      const v = st.system.version ? String(st.system.version) : null;
      if (v && v !== res.from_version) {
        toast.success(`${app.name} updated to v${v}`, { id: t });
        return v;
      }
      // The command finished but the app never restarted: the updater declined (its message says why).
      if (doneAt && !wentDown && Date.now() - doneAt > 90_000) {
        toast.message(`${app.name} didn't install the update`, { id: t, description: doneMsg || "Check System → Updates in the app itself." });
        return null;
      }
    }
    toast.message(`${app.name} hasn't come back on the new version yet`, { id: t, description: "Check System → Updates in the app itself." });
    return null;
  } catch (e) {
    toast.error(`Couldn't update ${app.name}`, { id: t, description: e instanceof Error && !(e instanceof ApiError) ? e.message : appErr(e) });
    throw e;
  }
}

export function UpdateBanner({ app, update, current }: { app: Integration; update: UpdateInfo; current: string | null }) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const install = useMutation({
    mutationFn: () => installAndFollow(app, update.available),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["app", app.id] }); qc.invalidateQueries({ queryKey: ["integrations"] }); },
  });
  const isMajor = !!current && !!update.available && major(current) !== major(update.available);
  const canInstall = !!update.can_install && !isReadOnly(app);
  return (
    <div className="mt-3 rounded-lg border border-sky-500/25 bg-sky-500/10 px-3 py-2 text-xs text-sky-500">
      <div className="flex items-center gap-2">
        <ArrowUpCircle className="size-4 shrink-0" />
        <span className="min-w-0 flex-1">Update available: v{update.available}</span>
        {canInstall && (
          <Button size="sm" variant="primary" className="h-7 px-2.5 text-xs" disabled={install.isPending} onClick={() => setConfirm(true)}>
            {install.isPending ? "Updating…" : "Install"}
          </Button>
        )}
      </div>
      {!update.can_install && update.blocked_reason && <p className="mt-1.5 text-[11px] text-muted">{update.blocked_reason}</p>}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title={`Update ${app.name} to v${update.available}?`} confirmLabel="Install update"
        busy={install.isPending} onConfirm={() => { setConfirm(false); install.mutate(); }}
        description={<>
          <p>{app.name} downloads the update with its built-in updater, then restarts. It is unavailable for a minute or two while it installs.</p>
          {isMajor && <p className="mt-2 text-warn">This is a major version upgrade (v{current} → v{update.available}) and may migrate the database. Take a backup first (System → Backup in {app.name}) and check the release notes.</p>}
        </>} />
    </div>
  );
}

export function ArrStatusTab({ app }: { app: Integration }) {
  const q = useApp<StatusData>(app.id, "status", { refetchMs: 30_000 });
  if (q.isLoading) return <div className="grid gap-4 lg:grid-cols-3"><Skeleton className="h-60 rounded-2xl lg:col-span-2" /><Skeleton className="h-60 rounded-2xl" /></div>;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't load status" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const d = q.data;
  const sys = d.system;
  const health = d.health ?? [];
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Card className="p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Health</h2>
            {health.length === 0 ? <Pill tone="ok">All checks passing</Pill> : <Pill tone="warn">{health.length} issue{health.length === 1 ? "" : "s"}</Pill>}
          </div>
          {health.length > 0 && (
            <ul className="mt-3 divide-y divide-border">
              {health.map((h, i) => (
                <li key={i} className="flex items-start gap-3 py-2.5">
                  {h.type === "error" ? <AlertOctagon className="mt-0.5 size-4 shrink-0 text-err" /> : h.type === "warning" ? <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" /> : <Info className="mt-0.5 size-4 shrink-0 text-faint" />}
                  <div className="min-w-0 flex-1"><p className="text-sm">{h.message}</p><p className="text-xs text-faint">{h.source}</p></div>
                  {h.wiki_url && <a href={h.wiki_url} target="_blank" rel="noreferrer" className="flex shrink-0 items-center gap-1 text-xs text-muted hover:text-fg">Wiki <ExternalLink className="size-3" /></a>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold">Recent warnings & errors</h2>
          {d.logs.length ? <ul className="mt-2 divide-y divide-border">{groupLogs(d.logs).slice(0, 12).map(([l, ...older], i) => <LogLine key={i} l={l} older={older} />)}</ul>
            : <p className="mt-3 text-sm text-muted">No recent warnings or errors in the log.</p>}
        </Card>
      </div>
      <div className="space-y-4">
        <Card className="p-5">
          <h2 className="text-sm font-semibold">System</h2>
          {d.update.available && <UpdateBanner app={app} update={d.update} current={sys.version ? String(sys.version) : d.update.installed} />}
          <dl className="mt-3 space-y-2 text-sm">
            {([["Version", sys.version], ["Branch", sys.branch], ["OS", [sys.osName, sys.osVersion].filter(Boolean).join(" ")], ["Runtime", sys.runtimeVersion],
              ["Database", sys.databaseType], ["Docker", sys.isDocker == null ? null : sys.isDocker ? "Yes" : "No"], ["App data", sys.appData], ["URL base", sys.urlBase || "/"],
              ["Started", sys.startTime ? timeAgo(String(sys.startTime)) : null]] as [string, unknown][]).filter(([, v]) => v).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3"><dt className="text-faint">{k}</dt><dd className="truncate text-end font-medium">{String(v)}</dd></div>
            ))}
          </dl>
        </Card>
        {d.disks && d.disks.length > 0 && <Card className="p-5">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><HardDrive className="size-4 text-faint" /> Disk space</h2>
          <ul className="mt-3 space-y-3">
            {(d.disks ?? []).filter((x) => x.total).map((x) => {
              const used = 100 * (1 - x.free / x.total);
              const isRoot = d.root_folders.some((r) => r.path.startsWith(x.path) && x.path !== "/");
              return (
                <li key={x.path}>
                  <div className="mb-1 flex justify-between gap-2 text-xs"><span className="truncate font-medium">{x.path}{isRoot && <span className="ms-1.5 text-faint">media</span>}</span><span className="shrink-0 text-muted tabular">{formatBytes(x.free)} free</span></div>
                  <Bar value={used} auto label={`${x.path} usage`} />
                </li>
              );
            })}
          </ul>
        </Card>}
      </div>
    </div>
  );
}

export function ArrLogsTab({ app }: { app: Integration }) {
  const q = useApp<Log[]>(app.id, "logs", { refetchMs: 30_000 });
  const [level, setLevel] = useState<"all" | "warn" | "error">("all");
  const [search, setSearch] = useState("");
  if (q.isLoading) return <Skeleton className="h-96 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load logs" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const rows = (q.data ?? []).filter((l) => (level === "all" || (level === "warn" ? ["warn", "error", "fatal"] : ["error", "fatal"]).includes(l.level))
    && (!search || `${l.message} ${l.logger}`.toLowerCase().includes(search.toLowerCase())));
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label="Log level" className="flex rounded-xl border border-border p-0.5">
          {(["all", "warn", "error"] as const).map((l) => (
            <button key={l} role="radio" aria-checked={level === l} onClick={() => setLevel(l)} className={cn("rounded-lg px-3 py-1 text-sm capitalize", level === l ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>{l === "warn" ? "Warnings+" : l === "error" ? "Errors" : "All"}</button>
          ))}
        </div>
        <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter messages" aria-label="Filter log messages"
          className="h-8 min-w-48 flex-1 rounded-xl border border-border bg-bg-subtle px-3 text-sm outline-none focus:border-ring" />
        <span className="text-xs text-faint">{rows.length} entries (latest 200)</span>
      </div>
      <ul className="mt-3 divide-y divide-border">{rows.map((l, i) => <LogLine key={i} l={l} />)}</ul>
    </Card>
  );
}
